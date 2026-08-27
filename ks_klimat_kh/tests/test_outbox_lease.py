from datetime import timedelta
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from ks_klimat_kh.management.commands.process_notification_outbox import Command
from ks_klimat_kh.models import NotificationOutbox


class NotificationOutboxLeaseTests(TestCase):
    def create_notification(self, key="test:lease"):
        return NotificationOutbox.objects.create(
            event_type="test",
            deduplication_key=key,
            payload={"text": "hello"},
        )

    def test_fresh_lease_cannot_be_claimed_by_another_worker(self):
        notification = self.create_notification()

        first_claim = Command()._claim_pending(limit=1, lease_seconds=300)
        second_claim = Command()._claim_pending(limit=1, lease_seconds=300)

        self.assertEqual([item.pk for item in first_claim], [notification.pk])
        self.assertEqual(second_claim, [])
        notification.refresh_from_db()
        self.assertEqual(notification.status, NotificationOutbox.STATUS_PROCESSING)
        self.assertIsNotNone(notification.lease_token)
        self.assertGreater(notification.lease_expires_at, timezone.now())

    @patch("ks_klimat_kh.management.commands.process_notification_outbox.send_message")
    def test_worker_reclaims_and_sends_expired_lease(self, mock_send):
        notification = self.create_notification()
        notification.status = NotificationOutbox.STATUS_PROCESSING
        notification.lease_expires_at = timezone.now() - timedelta(seconds=1)
        notification.save(update_fields=["status", "lease_expires_at", "updated_at"])

        call_command("process_notification_outbox", lease_seconds=300)

        notification.refresh_from_db()
        self.assertEqual(notification.status, NotificationOutbox.STATUS_SENT)
        self.assertIsNone(notification.lease_token)
        self.assertIsNone(notification.lease_expires_at)
        mock_send.assert_called_once_with("hello")

    def test_stale_worker_cannot_overwrite_new_lease(self):
        notification = self.create_notification()
        stale_worker_copy = Command()._claim_pending(limit=1, lease_seconds=300)[0]
        NotificationOutbox.objects.filter(pk=notification.pk).update(
            lease_expires_at=timezone.now() - timedelta(seconds=1)
        )

        current_worker_copy = Command()._claim_pending(limit=1, lease_seconds=300)[0]

        self.assertNotEqual(stale_worker_copy.lease_token, current_worker_copy.lease_token)
        self.assertFalse(stale_worker_copy.mark_failed("late failure"))
        notification.refresh_from_db()
        self.assertEqual(notification.status, NotificationOutbox.STATUS_PROCESSING)
        self.assertEqual(notification.lease_token, current_worker_copy.lease_token)
        self.assertEqual(notification.attempt_count, 0)

        self.assertTrue(current_worker_copy.mark_sent())
        notification.refresh_from_db()
        self.assertEqual(notification.status, NotificationOutbox.STATUS_SENT)

    def test_legacy_processing_row_without_lease_is_recovered(self):
        notification = self.create_notification()
        NotificationOutbox.objects.filter(pk=notification.pk).update(
            status=NotificationOutbox.STATUS_PROCESSING,
            lease_token=None,
            lease_expires_at=None,
        )

        claimed = Command()._claim_pending(limit=1, lease_seconds=300)

        self.assertEqual([item.pk for item in claimed], [notification.pk])
        self.assertIsNotNone(claimed[0].lease_token)

    @patch("ks_klimat_kh.management.commands.process_notification_outbox.send_message")
    def test_worker_sends_bot_reply_to_payload_chat(self, mock_send):
        notification = NotificationOutbox.objects.create(
            event_type="telegram_bot_reply",
            deduplication_key="telegram-reply:77",
            payload={"text": "reply", "chat_id": 777},
        )

        call_command("process_notification_outbox", lease_seconds=300)

        notification.refresh_from_db()
        self.assertEqual(notification.status, NotificationOutbox.STATUS_SENT)
        mock_send.assert_called_once_with("reply", chat_id=777)

    @patch("ks_klimat_kh.management.commands.process_notification_outbox.send_message")
    def test_worker_forwards_reply_markup_for_bot_reply(self, mock_send):
        reply_markup = {"keyboard": [[{"text": "Підібрати модель"}]], "resize_keyboard": True}
        notification = NotificationOutbox.objects.create(
            event_type="telegram_bot_reply",
            deduplication_key="telegram-reply:78",
            payload={"text": "reply", "chat_id": 777, "reply_markup": reply_markup},
        )

        call_command("process_notification_outbox", lease_seconds=300)

        notification.refresh_from_db()
        self.assertEqual(notification.status, NotificationOutbox.STATUS_SENT)
        mock_send.assert_called_once_with("reply", chat_id=777, reply_markup=reply_markup)
