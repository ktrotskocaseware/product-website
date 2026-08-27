from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from ks_klimat_kh.models import NotificationOutbox, OrderStatusEvent
from service.models import BotLead, Order


@override_settings(
    TELEGRAM_NOTIFICATIONS_ENABLED=True,
    TELEGRAM_BOT_TOKEN="token",
    TELEGRAM_ADMIN_CHAT_IDS=["1001"],
    TELEGRAM_WEBHOOK_SECRET="secret123",
)
class TelegramBotWebhookTests(TestCase):
    def _post(self, payload):
        payload.setdefault("update_id", 1)
        return self.client.post(
            reverse("telegram_webhook", kwargs={"secret": "secret123"}),
            data=payload,
            content_type="application/json",
        )

    @patch("ks_klimat_kh.telegram_notify.request.urlopen")
    def test_lead_intent_creates_bot_lead_and_queues_reply(self, mock_urlopen):
        payload = {
            "message": {
                "chat": {"id": 777},
                "from": {"id": 777, "username": "lead_user", "first_name": "Lead"},
                "text": "хочу консультацію",
            }
        }
        response = self._post(payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(BotLead.objects.count(), 1)
        self.assertEqual(BotLead.objects.first().intent, BotLead.INTENT_CONSULT)
        notification = NotificationOutbox.objects.get(event_type="telegram_bot_reply")
        self.assertEqual(notification.payload["chat_id"], 777)
        self.assertEqual(notification.deduplication_key, "telegram-reply:1")
        mock_urlopen.assert_not_called()

    def test_assign_command_from_admin_assigns_manager_and_queues_reply(self):
        manager = get_user_model().objects.create_user(
            username="manager1",
            email="m1@example.com",
            password="pass1234",
            is_staff=True,
        )
        order = Order.objects.create(name="Client", phone="+380500000001", place="Office")

        payload = {
            "message": {
                "chat": {"id": 1001},
                "from": {"id": 1001, "username": "admin"},
                "text": f"/assign home {order.id} @manager1",
            }
        }
        response = self._post(payload)
        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.manager_id, manager.id)
        self.assertEqual(order.status, "in_progress")
        event = OrderStatusEvent.objects.get(order_type="service.order", order_id=order.id)
        self.assertEqual(event.source, "telegram")
        self.assertIsNone(event.actor)
        notification = NotificationOutbox.objects.get(event_type="telegram_bot_reply")
        self.assertEqual(notification.payload["chat_id"], 1001)
        self.assertIn("manager1", notification.payload["text"])

    def test_non_admin_cannot_use_commands(self):
        payload = {
            "message": {
                "chat": {"id": 555},
                "from": {"id": 555, "username": "non_admin"},
                "text": "/new",
            }
        }
        response = self._post(payload)
        self.assertEqual(response.status_code, 200)
        notification = NotificationOutbox.objects.get(event_type="telegram_bot_reply")
        self.assertEqual(notification.payload["chat_id"], 555)
        self.assertEqual(notification.payload["text"], "Команди доступні лише адміну.")

    def test_group_command_with_bot_username_is_parsed_exactly(self):
        response = self._post(
            {
                "update_id": 9,
                "message": {
                    "chat": {"id": 1001},
                    "from": {"id": 1001, "username": "admin"},
                    "text": "/new@ks_klimat_bot",
                },
            }
        )

        self.assertEqual(response.status_code, 200)
        notification = NotificationOutbox.objects.get(deduplication_key="telegram-reply:9")
        self.assertEqual(notification.payload["text"], "Заявок не знайдено.")

    def test_start_is_available_to_customer_and_queues_menu(self):
        response = self._post(
            {
                "update_id": 10,
                "message": {
                    "chat": {"id": 555},
                    "from": {"id": 555, "first_name": "Олена"},
                    "text": "/start",
                },
            }
        )

        self.assertEqual(response.status_code, 200)
        notification = NotificationOutbox.objects.get(deduplication_key="telegram-reply:10")
        self.assertIn("Вітаємо", notification.payload["text"])
        self.assertNotIn("Команди менеджера", notification.payload["text"])
        button_texts = [button["text"] for row in notification.payload["reply_markup"]["keyboard"] for button in row]
        self.assertEqual(button_texts, ["Хочу консультацію", "Підібрати модель"])
        self.assertTrue(notification.payload["reply_markup"]["is_persistent"])

    def test_help_with_bot_username_includes_admin_commands_for_admin(self):
        response = self._post(
            {
                "update_id": 11,
                "message": {
                    "chat": {"id": 1001},
                    "from": {"id": 1001, "username": "admin"},
                    "text": "/help@ks_klimat_bot",
                },
            }
        )

        self.assertEqual(response.status_code, 200)
        notification = NotificationOutbox.objects.get(deduplication_key="telegram-reply:11")
        self.assertIn("Команди менеджера", notification.payload["text"])
        self.assertIn("reply_markup", notification.payload)

    def test_repeated_start_update_is_idempotent(self):
        payload = {
            "update_id": 12,
            "message": {
                "chat": {"id": 555},
                "from": {"id": 555},
                "text": "/start",
            },
        }

        self.assertEqual(self._post(payload).status_code, 200)
        self.assertEqual(self._post(payload).status_code, 200)

        self.assertEqual(NotificationOutbox.objects.filter(deduplication_key="telegram-reply:12").count(), 1)
