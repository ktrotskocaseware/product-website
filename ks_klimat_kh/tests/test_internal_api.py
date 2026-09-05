import json
from uuid import uuid4

from django.test import TestCase, override_settings
from django.urls import reverse

from ks_klimat_kh.models import NotificationOutbox, TelegramUpdate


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

    def test_service_report_changes_only_matching_leased_notification(self):
        lease_token = uuid4()
        notification = NotificationOutbox.objects.create(
            event_type="test",
            deduplication_key="service-report-success",
            payload={"text": "Test"},
            status=NotificationOutbox.STATUS_PROCESSING,
            lease_token=lease_token,
        )
        response = self.client.post(
            reverse("internal_telegram_report"),
            data=json.dumps({"notification_id": notification.id, "lease_token": str(lease_token), "status": "sent"}),
            content_type="application/json",
            HTTP_X_INTERNAL_SERVICE_TOKEN="test-internal-token",
        )

        self.assertEqual(response.status_code, 200)
        notification.refresh_from_db()
        self.assertEqual(notification.status, NotificationOutbox.STATUS_SENT)
        self.assertIsNone(notification.lease_token)

        duplicate_response = self.client.post(
            reverse("internal_telegram_report"),
            data=json.dumps({"notification_id": notification.id, "lease_token": str(lease_token), "status": "sent"}),
            content_type="application/json",
            HTTP_X_INTERNAL_SERVICE_TOKEN="test-internal-token",
        )
        self.assertEqual(duplicate_response.status_code, 409)
