"""End-to-end coverage for the split delivery chain:
worker (process_notification_outbox) -> telegram_bot (telegram_service.wsgi)
-> backend service report (ks_klimat_kh.internal_api) -> NotificationOutbox.

Real HTTP sockets are never opened: urllib.request.urlopen is patched once at
the process boundary and routed to whichever component the URL identifies, so
each hop still runs its real code (request building, validation, the SQLite
delivery ledger, the backend's select_for_update report handling).
"""

import json
import os
import tempfile
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone

from ks_klimat_kh.internal_api import internal_telegram_report
from ks_klimat_kh.management.commands.process_notification_outbox import Command
from ks_klimat_kh.models import NotificationOutbox
from telegram_service.wsgi import application as telegram_gateway_app

COMMAND_URL = "http://telegram-bot.internal/internal/commands/telegram/"
BACKEND_BASE_URL = "http://backend.internal"
REPORT_URL = f"{BACKEND_BASE_URL}/internal/service-reports/telegram/"
SERVICE_TOKEN = "shared-telegram-service-token"
INTERNAL_TOKEN = "shared-internal-service-token"


class _FakeResponse:
    def __init__(self, body):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def read(self):
        return self._body


@override_settings(
    SERVICE_COMMANDS_ENABLED=True,
    TELEGRAM_SERVICE_COMMAND_URL=COMMAND_URL,
    TELEGRAM_SERVICE_TOKEN=SERVICE_TOKEN,
    INTERNAL_SERVICE_TOKEN=INTERNAL_TOKEN,
    TELEGRAM_ADMIN_CHAT_IDS=["999"],
)
class SplitDeliveryIntegrationTests(TestCase):
    def setUp(self):
        ledger_fd, self.ledger_path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(ledger_fd)
        os.remove(self.ledger_path)
        env_patch = patch.dict(
            os.environ,
            {
                "TELEGRAM_SERVICE_TOKEN": SERVICE_TOKEN,
                "INTERNAL_SERVICE_TOKEN": INTERNAL_TOKEN,
                "TELEGRAM_BOT_TOKEN": "bot-token",
                "BACKEND_INTERNAL_URL": BACKEND_BASE_URL,
                "TELEGRAM_LEDGER_PATH": self.ledger_path,
            },
            clear=False,
        )
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.addCleanup(lambda: os.path.exists(self.ledger_path) and os.remove(self.ledger_path))
        self.telegram_api_should_fail = False

    def _route_urlopen(self, req, timeout=None):
        if req.full_url == COMMAND_URL:
            return self._invoke_telegram_gateway(req)
        if req.full_url.startswith("https://api.telegram.org"):
            if self.telegram_api_should_fail:
                from urllib import error

                raise error.URLError("Telegram API unreachable.")
            return _FakeResponse(b'{"ok":true}')
        if req.full_url == REPORT_URL:
            return self._invoke_backend_report(req)
        raise AssertionError(f"Unexpected outbound URL in test: {req.full_url}")

    def _invoke_telegram_gateway(self, req):
        captured = {}

        def start_response(status, headers):
            captured["status"] = status

        environ = {
            "REQUEST_METHOD": "POST",
            "PATH_INFO": "/internal/commands/telegram/",
            "CONTENT_LENGTH": str(len(req.data)),
            "wsgi.input": BytesIO(req.data),
            "HTTP_X_TELEGRAM_SERVICE_TOKEN": req.headers.get("X-telegram-service-token", ""),
        }
        body = b"".join(telegram_gateway_app(environ, start_response))
        if not captured["status"].startswith("202"):
            from urllib import error

            raise error.HTTPError(COMMAND_URL, int(captured["status"][:3]), captured["status"], {}, None)
        return _FakeResponse(body)

    def _invoke_backend_report(self, req):
        django_request = RequestFactory().post(
            "/internal/service-reports/telegram/",
            data=req.data,
            content_type="application/json",
            HTTP_X_INTERNAL_SERVICE_TOKEN=req.headers.get("X-internal-service-token", ""),
        )
        response = internal_telegram_report(django_request)
        if response.status_code >= 400:
            from urllib import error

            raise error.HTTPError(REPORT_URL, response.status_code, "error", {}, None)
        return _FakeResponse(response.content)

    def _create_notification(self, key="order-1"):
        return NotificationOutbox.objects.create(
            event_type="order_created",
            deduplication_key=key,
            payload={"text": "New order"},
        )

    def test_full_chain_marks_notification_sent_with_matching_lease_token(self):
        self._create_notification()

        with patch("urllib.request.urlopen", side_effect=self._route_urlopen):
            Command().handle(limit=50, lease_seconds=300)

        notification = NotificationOutbox.objects.get(deduplication_key="order-1")
        self.assertEqual(notification.status, NotificationOutbox.STATUS_SENT)
        self.assertIsNone(notification.lease_token)

    def test_mismatched_lease_token_report_is_rejected_and_does_not_overwrite_new_owner(self):
        notification = self._create_notification()
        stale_lease_token = uuid4()
        current_lease_token = uuid4()
        NotificationOutbox.objects.filter(id=notification.id).update(
            status=NotificationOutbox.STATUS_PROCESSING,
            lease_token=current_lease_token,
        )

        django_request = RequestFactory().post(
            "/internal/service-reports/telegram/",
            data=json.dumps(
                {
                    "notification_id": notification.id,
                    "lease_token": str(stale_lease_token),
                    "status": "sent",
                }
            ).encode("utf-8"),
            content_type="application/json",
            HTTP_X_INTERNAL_SERVICE_TOKEN=INTERNAL_TOKEN,
        )
        response = internal_telegram_report(django_request)

        self.assertEqual(response.status_code, 409)
        notification.refresh_from_db()
        self.assertEqual(notification.status, NotificationOutbox.STATUS_PROCESSING)
        self.assertEqual(notification.lease_token, current_lease_token)

    def test_timeout_after_successful_telegram_send_retries_without_duplicate_message(self):
        self._create_notification()
        telegram_calls = []
        original_route = self._route_urlopen

        def counting_route(req, timeout=None):
            if req.full_url.startswith("https://api.telegram.org"):
                telegram_calls.append(req)
            if req.full_url == REPORT_URL:
                raise TimeoutError("backend service-report callback timed out")
            return original_route(req, timeout=timeout)

        with patch("urllib.request.urlopen", side_effect=counting_route):
            Command().handle(limit=50, lease_seconds=300)

        notification = NotificationOutbox.objects.get(deduplication_key="order-1")
        self.assertEqual(notification.status, NotificationOutbox.STATUS_PENDING)
        self.assertEqual(notification.attempt_count, 1)
        self.assertEqual(len(telegram_calls), 1)

        # The real backoff delay does not matter for this test; only that a
        # later retry attempt cannot re-send the already-delivered message.
        NotificationOutbox.objects.filter(id=notification.id).update(next_attempt_at=timezone.now())

        with patch("urllib.request.urlopen", side_effect=self._route_urlopen):
            Command().handle(limit=50, lease_seconds=300)

        notification.refresh_from_db()
        self.assertEqual(notification.status, NotificationOutbox.STATUS_SENT)
        self.assertEqual(len(telegram_calls), 1, "Telegram API must not be called again once already delivered.")
