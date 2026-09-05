import json
import os
import tempfile
from io import BytesIO
from unittest.mock import patch

from django.test import SimpleTestCase

from telegram_service.wsgi import application


def _fake_response(body):
    from unittest.mock import MagicMock

    response = MagicMock()
    response.__enter__.return_value.read.return_value = body
    return response


class TelegramGatewayTests(SimpleTestCase):
    def setUp(self):
        ledger_fd, self.ledger_path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(ledger_fd)
        os.remove(self.ledger_path)
        self._ledger_patch = patch.dict("os.environ", {"TELEGRAM_LEDGER_PATH": self.ledger_path}, clear=False)
        self._ledger_patch.start()
        self.addCleanup(self._ledger_patch.stop)
        self.addCleanup(lambda: os.path.exists(self.ledger_path) and os.remove(self.ledger_path))

    def _call(self, *, path, header_secret="", service_token="", body=b"{}", content_length=None):
        captured = {}

        def start_response(status, headers):
            captured["status"] = status
            captured["headers"] = headers

        environ = {
            "REQUEST_METHOD": "POST",
            "PATH_INFO": path,
            "CONTENT_LENGTH": str(len(body)) if content_length is None else content_length,
            "wsgi.input": BytesIO(body),
            "HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": header_secret,
            "HTTP_X_TELEGRAM_SERVICE_TOKEN": service_token,
        }
        response = application(environ, start_response)
        return captured, b"".join(response)

    @patch.dict(
        "os.environ",
        {
            "TELEGRAM_WEBHOOK_SECRET": "webhook-secret",
            "INTERNAL_SERVICE_TOKEN": "internal-token",
            "BACKEND_INTERNAL_URL": "http://backend:8000",
        },
        clear=False,
    )
    def test_gateway_requires_path_and_header_secrets(self):
        captured, _ = self._call(path="/telegram/webhook/webhook-secret/", header_secret="wrong")
        self.assertEqual(captured["status"], "403 Forbidden")

        captured, _ = self._call(path="/telegram/webhook/wrong/", header_secret="webhook-secret")
        self.assertEqual(captured["status"], "403 Forbidden")

    @patch.dict(
        "os.environ",
        {
            "TELEGRAM_WEBHOOK_SECRET": "webhook-secret",
            "INTERNAL_SERVICE_TOKEN": "internal-token",
            "BACKEND_INTERNAL_URL": "http://backend:8000",
        },
        clear=False,
    )
    @patch("telegram_service.wsgi.request.urlopen")
    def test_gateway_forwards_only_verified_update_with_internal_token(self, mock_urlopen):
        mock_urlopen.return_value.__enter__.return_value.read.return_value = b'{"ok":true}'

        captured, body = self._call(path="/telegram/webhook/webhook-secret/", header_secret="webhook-secret")

        self.assertEqual(captured["status"], "200 OK")
        self.assertEqual(body, b'{"ok":true}')
        forwarded = mock_urlopen.call_args.args[0]
        self.assertEqual(forwarded.full_url, "http://backend:8000/internal/telegram/updates/")
        self.assertEqual(forwarded.headers["X-internal-service-token"], "internal-token")

    @patch.dict(
        "os.environ",
        {
            "TELEGRAM_BOT_TOKEN": "bot-token",
            "TELEGRAM_SERVICE_TOKEN": "telegram-service-token",
            "INTERNAL_SERVICE_TOKEN": "internal-token",
            "BACKEND_INTERNAL_URL": "http://backend:8000",
        },
        clear=False,
    )
    @patch("telegram_service.wsgi.request.urlopen")
    def test_gateway_executes_backend_command_and_reports_delivery(self, mock_urlopen):
        mock_urlopen.return_value.__enter__.return_value.read.return_value = b'{"ok":true}'
        command = {
            "notification_id": 25,
            "lease_token": "a4e63ab8-e39a-4d5d-9f46-0f8c27b2ee24",
            "chat_ids": [777],
            "text": "Order created",
        }

        captured, body = self._call(
            path="/internal/commands/telegram/",
            service_token="telegram-service-token",
            body=json.dumps(command).encode("utf-8"),
        )

        self.assertEqual(captured["status"], "202 Accepted")
        self.assertEqual(body, b'{"accepted": true}')
        telegram_request, report_request = [call.args[0] for call in mock_urlopen.call_args_list]
        self.assertEqual(telegram_request.full_url, "https://api.telegram.org/botbot-token/sendMessage")
        self.assertEqual(json.loads(telegram_request.data.decode("utf-8"))["chat_id"], 777)
        self.assertEqual(report_request.full_url, "http://backend:8000/internal/service-reports/telegram/")
        self.assertEqual(json.loads(report_request.data.decode("utf-8"))["status"], "sent")

    @patch.dict(
        "os.environ",
        {
            "TELEGRAM_BOT_TOKEN": "bot-token",
            "TELEGRAM_SERVICE_TOKEN": "telegram-service-token",
            "INTERNAL_SERVICE_TOKEN": "internal-token",
            "BACKEND_INTERNAL_URL": "http://backend:8000",
        },
        clear=False,
    )
    @patch("telegram_service.wsgi.request.urlopen")
    def test_gateway_does_not_resend_after_backend_report_fails(self, mock_urlopen):
        """Telegram accepts the message but the service-report callback to the
        backend times out; a retry with a fresh lease_token must skip the real
        Telegram API call and only retry the report."""
        command = {
            "notification_id": 25,
            "lease_token": "a4e63ab8-e39a-4d5d-9f46-0f8c27b2ee24",
            "chat_ids": [777],
            "text": "Order created",
        }
        mock_urlopen.side_effect = [
            _fake_response(b'{"ok":true}'),  # Telegram send succeeds.
            TimeoutError,  # Service report to backend times out.
        ]
        captured, _ = self._call(
            path="/internal/commands/telegram/",
            service_token="telegram-service-token",
            body=json.dumps(command).encode("utf-8"),
        )
        self.assertEqual(captured["status"], "502 Bad Gateway")
        self.assertEqual(mock_urlopen.call_count, 2)

        retry_command = {**command, "lease_token": "b5f74bc9-f4ab-5e6e-a057-1f9d38c3ff35"}
        mock_urlopen.reset_mock()
        mock_urlopen.side_effect = [_fake_response(b'{"ok":true}')]
        captured, _ = self._call(
            path="/internal/commands/telegram/",
            service_token="telegram-service-token",
            body=json.dumps(retry_command).encode("utf-8"),
        )
        self.assertEqual(captured["status"], "202 Accepted")
        self.assertEqual(mock_urlopen.call_count, 1)
        report_request = mock_urlopen.call_args.args[0]
        self.assertEqual(json.loads(report_request.data.decode("utf-8"))["lease_token"], retry_command["lease_token"])

    @patch.dict("os.environ", {"TELEGRAM_SERVICE_TOKEN": "telegram-service-token"}, clear=False)
    def test_command_rejects_malformed_content_length(self):
        captured, _ = self._call(
            path="/internal/commands/telegram/",
            service_token="telegram-service-token",
            body=b"{}",
            content_length="not-a-number",
        )
        self.assertEqual(captured["status"], "400 Bad Request")

    @patch.dict("os.environ", {"TELEGRAM_SERVICE_TOKEN": "telegram-service-token"}, clear=False)
    def test_command_rejects_invalid_chat_ids(self):
        command = {
            "notification_id": 25,
            "lease_token": "a4e63ab8-e39a-4d5d-9f46-0f8c27b2ee24",
            "chat_ids": ["not-a-chat-id"],
            "text": "Order created",
        }
        captured, _ = self._call(
            path="/internal/commands/telegram/",
            service_token="telegram-service-token",
            body=json.dumps(command).encode("utf-8"),
        )
        self.assertEqual(captured["status"], "400 Bad Request")

    @patch.dict("os.environ", {"TELEGRAM_SERVICE_TOKEN": "telegram-service-token"}, clear=False)
    def test_command_rejects_malformed_json_body(self):
        captured, _ = self._call(
            path="/internal/commands/telegram/",
            service_token="telegram-service-token",
            body=b"not-json",
        )
        self.assertEqual(captured["status"], "400 Bad Request")

    @patch.dict("os.environ", {"TELEGRAM_WEBHOOK_SECRET": "webhook-secret"}, clear=False)
    def test_webhook_rejects_malformed_content_length(self):
        captured, _ = self._call(
            path="/telegram/webhook/webhook-secret/",
            header_secret="webhook-secret",
            body=b"{}",
            content_length="-5",
        )
        self.assertEqual(captured["status"], "400 Bad Request")
