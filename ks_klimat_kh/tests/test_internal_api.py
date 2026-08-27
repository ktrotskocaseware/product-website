import json

from django.test import TestCase, override_settings
from django.urls import reverse

from ks_klimat_kh.models import TelegramUpdate


@override_settings(INTERNAL_SERVICE_TOKEN="test-internal-token")
class InternalTelegramApiTests(TestCase):
    def _post(self, payload, token=""):
        return self.client.post(
            reverse("internal_telegram_update"),
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_INTERNAL_SERVICE_TOKEN=token,
        )

    def test_internal_endpoint_rejects_missing_or_invalid_service_token(self):
        payload = {"update_id": 701, "message": {"chat": {"id": 1}, "from": {"id": 1}, "text": "/start"}}

        self.assertEqual(self._post(payload).status_code, 403)
        self.assertEqual(self._post(payload, token="wrong").status_code, 403)
        self.assertFalse(TelegramUpdate.objects.filter(update_id=701).exists())

    def test_internal_endpoint_accepts_verified_bot_update(self):
        payload = {"update_id": 702, "message": {"chat": {"id": 1}, "from": {"id": 1}, "text": "/start"}}

        response = self._post(payload, token="test-internal-token")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(TelegramUpdate.objects.filter(update_id=702).exists())
