import json
from io import BytesIO, StringIO
from unittest.mock import patch
from urllib.error import HTTPError

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase, override_settings

URLOPEN = "ks_klimat_kh.management.commands.set_telegram_webhook.request.urlopen"


@override_settings(
    SECURE_SSL_REDIRECT=True,
    SECURE_REDIRECT_EXEMPT=[r"^healthz/$", r"^internal/"],
    SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
)
class HttpsRedirectTests(SimpleTestCase):
    def test_container_health_check_is_not_redirected(self):
        self.assertEqual(self.client.get("/healthz/").status_code, 200)

    def test_plain_http_page_is_redirected(self):
        response = self.client.get("/robots.txt")
        self.assertRedirects(response, "https://testserver/robots.txt", status_code=301, fetch_redirect_response=False)

    def test_https_reported_by_the_proxy_does_not_loop(self):
        self.assertEqual(self.client.get("/robots.txt", HTTP_X_FORWARDED_PROTO="https").status_code, 200)


@override_settings(
    TELEGRAM_BOT_TOKEN="123:token", TELEGRAM_WEBHOOK_SECRET="a-long-enough-secret", SITE_URL="https://shop.example"
)
class SetWebhookTests(SimpleTestCase):
    @patch(URLOPEN)
    def test_registers_the_public_address(self, urlopen):
        urlopen.return_value.__enter__.return_value.read.return_value = b'{"ok": true}'
        call_command("set_telegram_webhook", stdout=StringIO())
        payload = json.loads(urlopen.call_args.args[0].data)
        self.assertEqual(payload["url"], "https://shop.example/telegram/webhook/a-long-enough-secret/")
        self.assertEqual(payload["secret_token"], "a-long-enough-secret")

    @patch(URLOPEN, side_effect=HTTPError("https://api.telegram.org/bot123:token/", 401, "no", {}, BytesIO()))
    def test_error_does_not_reveal_the_token(self, _):
        with self.assertRaises(CommandError) as caught:
            call_command("set_telegram_webhook")
        self.assertNotIn("123:token", str(caught.exception))

    @patch(URLOPEN)
    def test_unsafe_secret_is_rejected(self, urlopen):
        with override_settings(TELEGRAM_WEBHOOK_SECRET="short"), self.assertRaises(CommandError):
            call_command("set_telegram_webhook")
        urlopen.assert_not_called()
