import threading
from datetime import timedelta
from http.client import RemoteDisconnected
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ks_klimat_kh.management.commands import process_notification_outbox, run_scheduler
from ks_klimat_kh.models import NotificationOutbox, TelegramUpdate
from ks_klimat_kh.telegram_notify import TelegramDeliveryError, send_message

SEND = "ks_klimat_kh.management.commands.process_notification_outbox.send_message"


@override_settings(TELEGRAM_ADMIN_CHAT_IDS=["1", "2"], TELEGRAM_SERVICE_COMMAND_URL="", SERVICE_COMMANDS_ENABLED=False)
class OutboxDeliveryTests(TestCase):
    def create(self, key="order-1", **kwargs):
        return NotificationOutbox.objects.create(
            event_type="order_created", deduplication_key=key, payload={"text": key}, **kwargs
        )

    def process(self):
        call_command("process_notification_outbox", stdout=StringIO())

    def test_unreachable_manager_does_not_cause_duplicates_for_others(self):
        self.create()
        delivered = []

        def deliver(text, chat_id, **kwargs):
            if chat_id == 1:
                raise TelegramDeliveryError("blocked")
            delivered.append(chat_id)

        with patch(SEND, side_effect=deliver):
            self.process()
            NotificationOutbox.objects.update(next_attempt_at=timezone.now())
            self.process()
        self.assertEqual(delivered, [2])
        statuses = {row.payload["chat_id"]: row.status for row in NotificationOutbox.objects.all()}
        self.assertEqual(statuses, {1: "pending", 2: "sent"})

    @override_settings(TELEGRAM_ADMIN_CHAT_IDS=["1"])
    def test_shutdown_returns_unsent_rows_to_the_queue(self):
        self.create("first")
        self.create("second")
        stop = threading.Event()
        with patch(SEND, side_effect=lambda *args, **kwargs: stop.set()):
            process_notification_outbox.Command(stdout=StringIO()).process(50, 300, stop=stop)
        rows = NotificationOutbox.objects.order_by("id").values_list("status", "lease_token")
        self.assertEqual(rows[0][0], "sent")
        self.assertEqual(rows[1], ("pending", None))

    def test_unexpected_error_does_not_stop_the_batch(self):
        with override_settings(TELEGRAM_ADMIN_CHAT_IDS=["1"]):
            broken, good = self.create("broken"), self.create("good")

            def deliver(text, **kwargs):
                if text == "broken":
                    raise RuntimeError("boom")

            with patch(SEND, side_effect=deliver), self.assertLogs(level="ERROR"):
                self.process()
        broken.refresh_from_db()
        good.refresh_from_db()
        self.assertEqual((broken.status, broken.attempt_count), ("pending", 1))
        self.assertEqual(good.status, "sent")

    @override_settings(TELEGRAM_NOTIFICATIONS_ENABLED=True, TELEGRAM_BOT_TOKEN="token")
    @patch("ks_klimat_kh.telegram_notify.request.urlopen", side_effect=RemoteDisconnected("closed"))
    def test_dropped_connection_is_a_delivery_error(self, _):
        with self.assertRaises(TelegramDeliveryError):
            send_message("Hi", chat_id=1)

    def test_failed_notification_can_be_retried_from_admin(self):
        failed = self.create(status="failed", attempt_count=24)
        self.client.force_login(get_user_model().objects.create_superuser("root", "root@example.com", "pass"))
        self.client.post(
            reverse("admin:ks_klimat_kh_notificationoutbox_changelist"),
            {"action": "retry_failed", "_selected_action": [failed.pk]},
        )
        failed.refresh_from_db()
        self.assertEqual((failed.status, failed.attempt_count), ("pending", 0))

    def test_cleanup_keeps_recent_and_pending_rows(self):
        old = timezone.now() - timedelta(days=100)
        for key, status in (("old-sent", "sent"), ("old-pending", "pending"), ("new-sent", "sent")):
            row = self.create(key, status=status)
            if key.startswith("old"):
                NotificationOutbox.objects.filter(pk=row.pk).update(updated_at=old)
        for update_id in (1, 2):
            TelegramUpdate.objects.create(update_id=update_id)
        TelegramUpdate.objects.filter(update_id=1).update(created_at=old)
        call_command("cleanup_personal_data", stdout=StringIO())
        self.assertCountEqual(
            NotificationOutbox.objects.values_list("deduplication_key", flat=True), ["old-pending", "new-sent"]
        )
        self.assertEqual(list(TelegramUpdate.objects.values_list("update_id", flat=True)), [2])


class SchedulerTests(SimpleTestCase):
    @patch.object(run_scheduler, "close_old_connections")
    def test_failure_is_retried_sooner_and_does_not_stop_other_commands(self, _):
        calls = []

        def run(name, **kwargs):
            calls.append(name)
            if name == "update_exchange_rates":
                raise RuntimeError("bank is down")

        next_run = dict.fromkeys(run_scheduler.SCHEDULE, 0.0)
        command = run_scheduler.Command()
        with patch.object(run_scheduler, "call_command", side_effect=run), self.assertLogs(level="ERROR"):
            command.run_due(next_run, 100.0)
            self.assertEqual(calls, list(run_scheduler.SCHEDULE))
            calls.clear()
            command.run_due(next_run, 100.0 + run_scheduler.RETRY_SECONDS)
        self.assertEqual(calls, ["send_order_reminders", "update_exchange_rates"])
