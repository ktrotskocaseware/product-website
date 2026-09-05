import json
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase, override_settings

from ks_klimat_kh.models import NotificationOutbox
from ks_klimat_kh.service_commands import dispatch_telegram_notification


@override_settings(
    TELEGRAM_SERVICE_COMMAND_URL="http://telegram-service/internal/commands/telegram/",
    TELEGRAM_SERVICE_TOKEN="telegram-service-token",
    TELEGRAM_ADMIN_CHAT_IDS=["777"],
)
class TelegramServiceCommandTests(TestCase):
    @patch("ks_klimat_kh.service_commands.request.urlopen")
    def test_backend_dispatches_concrete_command_with_lease_token(self, mock_urlopen):
        mock_urlopen.return_value.__enter__.return_value.read.return_value = b'{"accepted": true}'
        notification = NotificationOutbox.objects.create(
            event_type="order_created",
            deduplication_key="service-command-1",
            payload={"text": "New order", "reply_markup": {"keyboard": [[{"text": "Open"}]]}},
            status=NotificationOutbox.STATUS_PROCESSING,
            lease_token=uuid4(),
        )

        dispatch_telegram_notification(notification)

        sent_request = mock_urlopen.call_args.args[0]
        self.assertEqual(sent_request.full_url, "http://telegram-service/internal/commands/telegram/")
        self.assertEqual(sent_request.headers["X-telegram-service-token"], "telegram-service-token")
        command = json.loads(sent_request.data.decode("utf-8"))
        self.assertEqual(command["notification_id"], notification.id)
        self.assertEqual(command["chat_ids"], [777])
        self.assertEqual(command["text"], "New order")
        self.assertEqual(command["reply_markup"]["keyboard"][0][0]["text"], "Open")
