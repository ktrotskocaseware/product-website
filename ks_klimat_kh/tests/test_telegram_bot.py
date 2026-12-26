import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from catalog.models import CatalogProduct, CatalogProductPrice, Company, ConditionerOrder
from ks_klimat_kh.models import NotificationOutbox, OrderStatusEvent, TelegramManager
from ks_klimat_kh.telegram_notify import notify_conditioner_order
from service.models import BotLead, Order


@override_settings(
    TELEGRAM_NOTIFICATIONS_ENABLED=True,
    TELEGRAM_BOT_TOKEN="token",
    TELEGRAM_ADMIN_CHAT_IDS=["1001"],
    TELEGRAM_WEBHOOK_SECRET="secret123",
)
class TelegramBotWebhookTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = Company.objects.create(name="Bot catalogue brand")
        cls.available_product = CatalogProduct.objects.create(
            brand=company,
            name="Bot Air 25",
            model="BOT-25",
            slug="bot-air-25",
            source_key="bot-air-25",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_AIR_CONDITIONER,
            recommended_area_m2=25,
            is_in_stock=True,
        )
        CatalogProductPrice.objects.create(
            product=cls.available_product,
            price_type=CatalogProductPrice.TYPE_RETAIL,
            currency=CatalogProductPrice.CURRENCY_UAH,
            amount="19999.00",
            source_sheet="tests",
            source_row=1,
        )
        CatalogProduct.objects.create(
            brand=company,
            name="Unavailable Bot Air",
            model="BOT-OUT",
            slug="unavailable-bot-air",
            source_key="unavailable-bot-air",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_AIR_CONDITIONER,
            recommended_area_m2=20,
            is_in_stock=False,
        )

    def _post(self, payload):
        payload.setdefault("update_id", 1)
        return self.client.post(
            reverse("telegram_webhook", kwargs={"secret": "secret123"}),
            data=payload,
            content_type="application/json",
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN="secret123",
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

    @patch("ks_klimat_kh.telegram_notify.request.urlopen")
    def test_lead_intent_queues_a_manager_alert_with_admin_deep_link(self, mock_urlopen):
        payload = {
            "message": {
                "chat": {"id": 777},
                "from": {"id": 777, "username": "lead_user", "first_name": "Lead"},
                "text": "хочу консультацію",
            }
        }
        self._post(payload)

        lead = BotLead.objects.get()
        alert = NotificationOutbox.objects.get(event_type="bot_lead_created")
        self.assertEqual(alert.deduplication_key, f"bot-lead-created:{lead.id}")
        self.assertIn(f"№{lead.id}", alert.payload["text"])
        self.assertIn("Lead", alert.payload["text"])
        self.assertIn("@lead_user", alert.payload["text"])
        self.assertIn("хочу консультацію", alert.payload["text"])
        self.assertIn(reverse("admin:service_botlead_change", args=[lead.id]), alert.payload["text"])
        # No chat_id set: worker fan-out uses get_telegram_manager_chat_ids(), never a direct API call here.
        self.assertNotIn("chat_id", alert.payload)
        mock_urlopen.assert_not_called()

    @patch("ks_klimat_kh.telegram_notify.request.urlopen")
    def test_repeated_lead_update_does_not_duplicate_manager_alert(self, mock_urlopen):
        payload = {
            "update_id": 77,
            "message": {
                "chat": {"id": 777},
                "from": {"id": 777, "username": "lead_user", "first_name": "Lead"},
                "text": "хочу консультацію",
            },
        }

        self._post(dict(payload))
        self._post(dict(payload))

        self.assertEqual(BotLead.objects.count(), 1)
        self.assertEqual(NotificationOutbox.objects.filter(event_type="bot_lead_created").count(), 1)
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

    def test_new_orders_list_shows_details_and_per_order_action_buttons(self):
        order = Order.objects.create(name="Оксана", phone="+380500000002", place="Прибирання офісу")

        payload = {
            "message": {
                "chat": {"id": 1001},
                "from": {"id": 1001, "username": "admin"},
                "text": "/new",
            }
        }
        response = self._post(payload)

        self.assertEqual(response.status_code, 200)
        notification = NotificationOutbox.objects.get(event_type="telegram_bot_reply")
        text = notification.payload["text"]
        self.assertIn(f"Головна №{order.id}", text)
        self.assertIn("Оксана", text)
        self.assertIn("+380500000002", text)
        self.assertIn("Прибирання офісу", text)

        keyboard = notification.payload["reply_markup"]["inline_keyboard"]
        self.assertEqual(len(keyboard), 1)
        buttons = keyboard[0]
        self.assertEqual(len(buttons), 2)
        self.assertIn(reverse("admin:service_order_change", args=[order.id]), buttons[0]["url"])
        self.assertIn(
            reverse("manager_take_order", kwargs={"order_type": "home", "order_id": order.id}),
            buttons[1]["url"],
        )

    def test_manager_take_order_view_requires_staff_login(self):
        order = Order.objects.create(name="Guest", phone="+380500000003", place="Office")

        response = self.client.get(reverse("manager_take_order", kwargs={"order_type": "home", "order_id": order.id}))

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.url)
        order.refresh_from_db()
        self.assertEqual(order.status, "new")

    def test_manager_take_order_view_assigns_staff_user_and_redirects_to_admin(self):
        manager = get_user_model().objects.create_user(
            username="manager2",
            email="m2@example.com",
            password="pass1234",
            is_staff=True,
        )
        order = Order.objects.create(name="Guest", phone="+380500000004", place="Office")
        manager.user_permissions.add(Permission.objects.get(codename="change_order", content_type__app_label="service"))
        self.client.force_login(manager)

        response = self.client.post(reverse("manager_take_order", kwargs={"order_type": "home", "order_id": order.id}))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:service_order_change", args=[order.id]), response.url)
        order.refresh_from_db()
        self.assertEqual(order.status, "in_progress")
        self.assertEqual(order.manager_id, manager.id)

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
        self.assertEqual(
            notification.payload["text"],
            "Заявок за цим статусом немає. Оберіть іншу дію в меню нижче.",
        )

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
        self.assertEqual(button_texts, ["Хочу консультацію", "Підібрати модель", "Каталог товарів", "Послуги"])
        self.assertTrue(notification.payload["reply_markup"]["is_persistent"])

    def test_help_with_bot_username_shows_only_manager_menu_for_admin(self):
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
        self.assertNotIn("Команди менеджера", notification.payload["text"])
        button_texts = [button["text"] for row in notification.payload["reply_markup"]["keyboard"] for button in row]
        self.assertEqual(button_texts, ["Нові заявки", "Заявки в роботі", "Завершені заявки"])
        self.assertNotIn("Каталог товарів", button_texts)
        self.assertNotIn("Підібрати модель", button_texts)

    def test_manager_cannot_open_customer_catalogue_flow(self):
        response = self._post(
            {
                "update_id": 15,
                "message": {
                    "chat": {"id": 1001},
                    "from": {"id": 1001, "username": "admin"},
                    "text": "Підібрати модель",
                },
            }
        )

        self.assertEqual(response.status_code, 200)
        notification = NotificationOutbox.objects.get(deduplication_key="telegram-reply:15")
        self.assertEqual(notification.payload["text"], "Оберіть дію з робочого меню.")
        self.assertNotIn("До 25 м²", str(notification.payload["reply_markup"]))

    def test_database_managers_override_environment_manager_ids(self):
        TelegramManager.objects.create(label="Primary manager", chat_id=777)

        response = self._post(
            {
                "update_id": 13,
                "message": {
                    "chat": {"id": 777},
                    "from": {"id": 777},
                    "text": "/new",
                },
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            NotificationOutbox.objects.get(deduplication_key="telegram-reply:13").payload["text"],
            "Заявок за цим статусом немає. Оберіть іншу дію в меню нижче.",
        )

        response = self._post(
            {
                "update_id": 14,
                "message": {
                    "chat": {"id": 1001},
                    "from": {"id": 1001},
                    "text": "/new",
                },
            }
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            NotificationOutbox.objects.get(deduplication_key="telegram-reply:14").payload["text"],
            "Команди доступні лише адміну.",
        )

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

    @override_settings(SITE_URL="https://shop.example")
    def test_product_picker_uses_live_in_stock_catalogue_data(self):
        response = self._post(
            {
                "update_id": 20,
                "message": {"chat": {"id": 555}, "from": {"id": 555}, "text": "Підібрати модель"},
            }
        )
        self.assertEqual(response.status_code, 200)
        picker_reply = NotificationOutbox.objects.get(deduplication_key="telegram-reply:20")
        button_texts = [button["text"] for row in picker_reply.payload["reply_markup"]["keyboard"] for button in row]
        self.assertIn("До 25 м²", button_texts)

        response = self._post(
            {
                "update_id": 21,
                "message": {"chat": {"id": 555}, "from": {"id": 555}, "text": "До 25 м²"},
            }
        )
        self.assertEqual(response.status_code, 200)
        selection_reply = NotificationOutbox.objects.get(deduplication_key="telegram-reply:21")
        self.assertIn("Bot Air 25", selection_reply.payload["text"])
        self.assertNotIn("Unavailable Bot Air", selection_reply.payload["text"])
        self.assertIn("https://shop.example/catalog/bot-air-25/", selection_reply.payload["text"])
        self.assertEqual(
            selection_reply.payload["reply_markup"]["inline_keyboard"][0][0]["url"],
            "https://shop.example/catalog/?area_max=25&stock=in_stock",
        )

    @override_settings(SITE_URL="https://shop.example")
    def test_catalog_button_returns_public_catalogue_link(self):
        response = self._post(
            {
                "update_id": 22,
                "message": {"chat": {"id": 555}, "from": {"id": 555}, "text": "Каталог товарів"},
            }
        )
        self.assertEqual(response.status_code, 200)
        notification = NotificationOutbox.objects.get(deduplication_key="telegram-reply:22")
        self.assertEqual(
            notification.payload["reply_markup"]["inline_keyboard"][0][0]["url"],
            "https://shop.example/catalog/",
        )

    @override_settings(SITE_URL="https://shop.example")
    @patch("ks_klimat_kh.management.commands.process_notification_outbox.send_message")
    def test_customer_picker_journey_is_delivered_from_webhook_through_outbox(self, send_message):
        self.assertEqual(
            self._post(
                {
                    "update_id": 30,
                    "message": {"chat": {"id": 555}, "from": {"id": 555}, "text": "/start"},
                }
            ).status_code,
            200,
        )
        call_command("process_notification_outbox")
        start_reply = NotificationOutbox.objects.get(deduplication_key="telegram-reply:30")
        self.assertEqual(start_reply.status, NotificationOutbox.STATUS_SENT)
        self.assertEqual(send_message.call_args.kwargs["chat_id"], 555)
        start_button_texts = [
            button["text"] for row in send_message.call_args.kwargs["reply_markup"]["keyboard"] for button in row
        ]
        self.assertIn("Підібрати модель", start_button_texts)

        send_message.reset_mock()
        self._post(
            {
                "update_id": 31,
                "message": {"chat": {"id": 555}, "from": {"id": 555}, "text": "Підібрати модель"},
            }
        )
        call_command("process_notification_outbox")
        picker_reply = NotificationOutbox.objects.get(deduplication_key="telegram-reply:31")
        self.assertEqual(picker_reply.status, NotificationOutbox.STATUS_SENT)
        self.assertIn("До 25 м²", str(send_message.call_args.kwargs["reply_markup"]))

        send_message.reset_mock()
        self._post(
            {
                "update_id": 32,
                "message": {"chat": {"id": 555}, "from": {"id": 555}, "text": "До 25 м²"},
            }
        )
        call_command("process_notification_outbox")
        selection_reply = NotificationOutbox.objects.get(deduplication_key="telegram-reply:32")
        self.assertEqual(selection_reply.status, NotificationOutbox.STATUS_SENT)
        self.assertIn("Bot Air 25", send_message.call_args.args[0])
        self.assertIn("https://shop.example/catalog/bot-air-25/", send_message.call_args.args[0])

    @override_settings(SITE_URL="https://shop.example")
    @patch("ks_klimat_kh.telegram_notify.request.urlopen")
    def test_manager_order_notification_is_delivered_to_database_managed_chat(self, mock_urlopen):
        mock_urlopen.return_value.__enter__.return_value.read.return_value = b"{}"
        TelegramManager.objects.create(label="Sales manager", chat_id=777)
        order = ConditionerOrder.objects.create(
            conditioner=self.available_product,
            name="E2E customer",
            phone="+380501234567",
            address="Test Street 1",
            source_page="/catalog/bot-air-25/",
        )
        notification = notify_conditioner_order(order, "https://shop.example/catalog/bot-air-25/")

        call_command("process_notification_outbox")

        notification.refresh_from_db()
        self.assertEqual(notification.status, NotificationOutbox.STATUS_SENT)
        request_payload = mock_urlopen.call_args.args[0]
        payload = json.loads(request_payload.data.decode("utf-8"))
        self.assertEqual(payload["chat_id"], 777)
        self.assertIn("E2E customer", payload["text"])
        self.assertIn("https://shop.example/catalog/bot-air-25/", payload["text"])
