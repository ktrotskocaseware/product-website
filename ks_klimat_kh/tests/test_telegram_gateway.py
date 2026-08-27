from io import BytesIO
from unittest.mock import patch

from django.test import SimpleTestCase

from telegram_service.wsgi import application


class TelegramGatewayTests(SimpleTestCase):
    def _call(self, *, path, header_secret="", body=b"{}"):
        captured = {}

        def start_response(status, headers):
            captured["status"] = status
            captured["headers"] = headers

        response = application(
            {
                "REQUEST_METHOD": "POST",
                "PATH_INFO": path,
                "CONTENT_LENGTH": str(len(body)),
                "wsgi.input": BytesIO(body),
                "HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": header_secret,
            },
            start_response,
        )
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
