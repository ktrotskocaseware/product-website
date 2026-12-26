from datetime import datetime, timedelta
from datetime import timezone as datetime_timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from catalog.models import CatalogProduct, Company
from ks_klimat_kh.models import NotificationOutbox, OrderStatusEvent
from ks_klimat_kh.telegram_bot import (
    _build_order_list_reply,
    _format_order_block,
    _list_by_status,
    _notify_managers_of_new_lead,
    process_telegram_update,
)
from service.models import BotLead, Order, ServiceOrder


@override_settings(
    TELEGRAM_NOTIFICATIONS_ENABLED=True,
    TELEGRAM_BOT_TOKEN="token",
    TELEGRAM_ADMIN_CHAT_IDS=["1001"],
    TELEGRAM_WEBHOOK_SECRET="secret123",
    SITE_URL="https://shop.example",
)
class TelegramBotFlowTests(TestCase):
    def send(self, text=None, *, update_id=1, manager=False, chat_type=None, contact=None):
        user_id = 1001 if manager else 777
        chat = {"id": user_id}
        if chat_type is not None:
            chat["type"] = chat_type
        message = {"chat": chat, "from": {"id": user_id, "username": "client", "first_name": "<Олена>"}}
        if text is not None:
            message["text"] = text
        if contact is not None:
            message["contact"] = contact
        process_telegram_update({"update_id": update_id, "message": message})
        return NotificationOutbox.objects.get(deduplication_key=f"telegram-reply:{update_id}").payload

    @patch("ks_klimat_kh.telegram_notify.request.urlopen")
    def test_free_text_appends_to_open_lead_and_notifies_once_per_update(self, urlopen):
        reply = self.send("<Потрібна допомога>")
        lead = BotLead.objects.get()
        self.assertIn("Дякуємо", reply["text"])
        self.assertEqual(lead.message, "<Потрібна допомога>")
        self.send("Ще питання", update_id=2)
        self.send("Ще питання", update_id=2)
        lead.refresh_from_db()
        self.assertEqual(lead.message, "<Потрібна допомога>\nЩе питання")
        alert = NotificationOutbox.objects.get(deduplication_key=f"bot-lead-updated:{lead.pk}:2")
        self.assertIn("&lt;Потрібна допомога&gt;", alert.payload["text"])
        self.assertIn("&lt;Олена&gt;", alert.payload["text"])
        self.assertEqual(BotLead.objects.count(), 1)
        urlopen.assert_not_called()

    def test_stored_message_is_capped_and_closed_lead_is_not_reused(self):
        closed = BotLead.objects.create(telegram_user_id=777, intent=BotLead.INTENT_CONSULT, status="done")
        self.send("а" * 1990)
        self.send("б" * 30, update_id=2)
        lead = BotLead.objects.exclude(pk=closed.pk).get()
        self.assertEqual(lead.message, "а" * 1969 + "\n" + "б" * 30)
        closed.refresh_from_db()
        self.assertEqual(closed.message, "")

    def test_repeated_consultation_reuses_lead_and_requests_contact(self):
        for update_id in (1, 2):
            reply = self.send("Хочу консультацію", update_id=update_id)
            keyboard = reply["reply_markup"]["keyboard"]
            self.assertEqual(keyboard[0][0], {"text": "Поділитися номером", "request_contact": True})
            self.assertEqual(keyboard[1][0]["text"], "До головного меню")
        self.assertEqual(BotLead.objects.count(), 1)
        self.assertEqual(NotificationOutbox.objects.filter(event_type="bot_lead_created").count(), 1)
        self.assertFalse(NotificationOutbox.objects.filter(event_type="bot_lead_updated").exists())

    def test_own_contact_without_text_creates_or_updates_open_lead(self):
        self.send(contact={"user_id": 777, "phone_number": "+380501234567"})
        lead = BotLead.objects.get()
        self.assertEqual(lead.phone, "+380501234567")
        reply = self.send(contact={"user_id": 777, "phone_number": "+380509876543"}, update_id=2)
        lead.refresh_from_db()
        self.assertEqual(lead.phone, "+380509876543")
        self.assertEqual(BotLead.objects.count(), 1)
        alert = NotificationOutbox.objects.get(deduplication_key=f"bot-lead-updated:{lead.pk}:2")
        self.assertIn(lead.phone, alert.payload["text"])
        self.assertEqual(reply["reply_markup"]["keyboard"][0][0]["text"], "Хочу консультацію")

    def test_foreign_or_unowned_contact_is_rejected(self):
        for update_id, contact in enumerate(
            ({"user_id": 888, "phone_number": "123"}, {"phone_number": "123"}), start=1
        ):
            reply = self.send(contact=contact, update_id=update_id)
            self.assertIn("власним", reply["text"])
        self.assertFalse(BotLead.objects.exists())

    def test_menu_and_commands_do_not_create_leads(self):
        for update_id, text in enumerate(
            ("/start", "/unknown", "До головного меню", "Підібрати модель", "Нові заявки", "Поділитися номером"),
            start=1,
        ):
            self.send(text, update_id=update_id)
        self.assertFalse(BotLead.objects.exists())

    def test_manager_actions_reject_nonprivate_chats(self):
        order = Order.objects.create(name="Secret client", phone="123", place="Office")
        manager = get_user_model().objects.create_user(username="manager", is_staff=True)
        actions = [
            "Нові заявки",
            "Заявки в роботі",
            "Завершені заявки",
            "/NEW@bot",
            "/in_progress",
            "/done",
            f"/assign home {order.pk} @{manager.username}",
        ]
        for update_id, text in enumerate(actions, start=1):
            reply = self.send(text, manager=True, chat_type="supergroup", update_id=update_id)
            self.assertIn("лише в приватному чаті", reply["text"])
            self.assertNotIn("Secret client", reply["text"])
        order.refresh_from_db()
        self.assertEqual(order.status, "new")
        self.assertIsNone(order.manager_id)

    def test_new_lists_include_lead_details_without_take_button(self):
        lead = BotLead.objects.create(
            telegram_user_id=22,
            telegram_username="<client>",
            full_name="<Name>",
            phone="123",
            message="<Question>",
            intent=BotLead.INTENT_CONSULT,
        )
        BotLead.objects.create(telegram_user_id=23, intent=BotLead.INTENT_CONSULT, status="done", message="CLOSED")
        for update_id, text in enumerate(("Нові заявки", "/new"), start=1):
            reply = self.send(text, manager=True, chat_type="private", update_id=update_id)
            for value in ("&lt;Name&gt;", "@&lt;client&gt;", "123", "&lt;Question&gt;"):
                self.assertIn(value, reply["text"])
            self.assertNotIn("CLOSED", reply["text"])
            buttons = reply["reply_markup"]["inline_keyboard"]
            self.assertEqual(len(buttons[0]), 1)
            self.assertIn(reverse("admin:service_botlead_change", args=[lead.pk]), buttons[0][0]["url"])

    def test_order_sorting_is_oldest_for_new_and_newest_for_other_statuses(self):
        for model in (Order, ServiceOrder):
            for status in ("new", "in_progress", "done"):
                old = model.objects.create(name="Old", phone="1", status=status)
                new = model.objects.create(name="New", phone="2", status=status)
                model.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=1))
                rows = [obj.pk for _, obj in _list_by_status(status)[0] if type(obj) is model]
                self.assertEqual(rows, [old.pk, new.pk] if status == "new" else [new.pk, old.pk])

    def test_list_omissions_count_all_rows_and_preserve_whole_blocks(self):
        orders = [Order.objects.create(name=f"Client {i}", phone="123", place="x" * 100) for i in range(40)]
        text, markup = _build_order_list_reply(*_list_by_status("new"))
        shown = len(markup["inline_keyboard"])
        self.assertLess(shown, len(orders))
        self.assertLessEqual(len(text), 4096)
        self.assertIn(f"Показано {shown} із 40", text)
        self.assertIn(_format_order_block("home", orders[shown - 1]), text)
        self.assertNotIn(f"Client {shown} |", text)
        orders[0].place = "&" * 2000
        text, markup = _build_order_list_reply([("home", orders[0])], 1)
        self.assertLessEqual(len(text), 4096)
        self.assertEqual(len(markup["inline_keyboard"]), 1)

    def test_photo_caption_is_a_request_and_other_media_gets_a_reply(self):
        message = {"chat": {"id": 777, "type": "private"}, "from": {"id": 777}}
        process_telegram_update({"update_id": 1, "message": {**message, "photo": [{}], "caption": "Зламався"}})
        self.assertEqual(BotLead.objects.get().message, "Зламався")
        process_telegram_update({"update_id": 2, "message": {**message, "voice": {}}})
        reply = NotificationOutbox.objects.get(deduplication_key="telegram-reply:2")
        self.assertIn("текстом", reply.payload["text"])

    def test_group_conversation_does_not_become_a_lead(self):
        message = {"chat": {"id": -5, "type": "supergroup"}, "from": {"id": 777}, "text": "Привіт усім"}
        process_telegram_update({"update_id": 1, "message": message})
        self.assertFalse(BotLead.objects.exists())
        self.assertFalse(NotificationOutbox.objects.exists())

    def test_long_queue_of_one_type_does_not_hide_the_others(self):
        for index in range(40):
            Order.objects.create(name=f"Client {index}", phone="123", place="x" * 100)
        BotLead.objects.create(telegram_user_id=22, full_name="Лід", intent=BotLead.INTENT_CONSULT)
        text, markup = _build_order_list_reply(*_list_by_status("new"))
        self.assertLess(len(markup["inline_keyboard"]), 41)
        self.assertIn("Лід", text)
        self.assertIn("із 41", text)

    def test_take_button_only_for_new_orders(self):
        for status in ("new", "in_progress", "done"):
            order = Order.objects.create(name="Client", phone="123", status=status)
            _, markup = _build_order_list_reply([("home", order)], 1)
            self.assertEqual(len(markup["inline_keyboard"][0]), 2 if status == "new" else 1)

    def test_order_and_lead_times_are_local_in_winter_and_summer(self):
        order = Order.objects.create(name="Client", phone="123")
        lead = BotLead.objects.create(telegram_user_id=22, intent=BotLead.INTENT_CONSULT)
        for month, hour in ((1, "14:00"), (7, "15:00")):
            instant = datetime(2026, month, 5, 12, tzinfo=datetime_timezone.utc)
            order.created_at = lead.created_at = instant
            with timezone.override(ZoneInfo("UTC")):
                text, _ = _build_order_list_reply([("home", order), ("lead", lead)], 2)
                alert = _notify_managers_of_new_lead(lead, update_id=month)
            self.assertEqual(text.count(hour), 2)
            self.assertIn(hour, alert.payload["text"])

    @override_settings(ROOT_URLCONF="ks_klimat_kh.backend_urls")
    def test_area_ranges_ordering_and_public_links_under_backend_urlconf(self):
        brand = Company.objects.create(name="Brand")
        for area, name in (
            (20, "Twenty"),
            (25, "Twenty-five"),
            (26, "Twenty-six"),
            (30, "Thirty"),
            (35, "Thirty-five"),
            (36, "Thirty-six"),
            (50, "Fifty"),
            (51, "Fifty-one"),
            (60, "Sixty"),
            (35, "A thirty-five"),
        ):
            CatalogProduct.objects.create(
                brand=brand,
                name=name,
                slug=name.lower().replace(" ", "-"),
                source_key=name,
                model=name,
                category="air_conditioners",
                product_type=CatalogProduct.TYPE_AIR_CONDITIONER,
                recommended_area_m2=area,
                is_in_stock=True,
            )
        cases = (
            ("До 25 м²", ["Twenty-five", "Twenty"], "area_max=25"),
            ("26-35 м²", ["A thirty-five", "Thirty-five", "Thirty", "Twenty-six"], "area_min=26&area_max=35"),
            ("36-50 м²", ["Fifty", "Thirty-six"], "area_min=36&area_max=50"),
            ("Понад 50 м²", ["Fifty-one", "Sixty"], "area_min=51"),
        )
        for update_id, (label, names, query) in enumerate(cases, start=1):
            reply = self.send(label, update_id=update_id)
            links = reply["text"].split('href="')[1:]
            self.assertEqual([link.split('">')[1].split("</a>")[0] for link in links], names)
            self.assertEqual(
                reply["reply_markup"]["inline_keyboard"][0][0]["url"],
                f"https://shop.example/catalog/?{query}&stock=in_stock",
            )
        for update_id, (label, path) in enumerate(
            (("Каталог товарів", "/catalog/"), ("Послуги", "/service/")), start=10
        ):
            reply = self.send(label, update_id=update_id)
            self.assertEqual(reply["reply_markup"]["inline_keyboard"][0][0]["url"], f"https://shop.example{path}")

    def test_webhook_requires_both_secrets(self):
        for path_secret, header, expected in (
            ("secret123", "secret123", 200),
            ("wrong", "secret123", 403),
            ("secret123", "wrong", 403),
            ("secret123", "", 403),
            ("wrong", "wrong", 403),
        ):
            response = self.client.post(
                reverse("telegram_webhook", kwargs={"secret": path_secret}),
                {},
                content_type="application/json",
                HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=header,
            )
            self.assertEqual(response.status_code, expected)

    def login_manager(self, permission=True):
        user = get_user_model().objects.create_user(username="manager", is_staff=True)
        if permission:
            user.user_permissions.add(
                Permission.objects.get(codename="change_order", content_type__app_label="service")
            )
        self.client.force_login(user)
        return user

    def take_url(self, order):
        return reverse("manager_take_order", kwargs={"order_type": "home", "order_id": order.pk})

    def test_take_get_confirms_without_mutation_and_has_csrf(self):
        self.login_manager()
        order = Order.objects.create(name="Client", phone="123")
        response = self.client.get(self.take_url(order))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "admin/take_order.html")
        self.assertTemplateUsed(response, "admin/base_site.html")
        self.assertContains(response, 'method="post"')
        self.assertContains(response, "csrfmiddlewaretoken")
        order.refresh_from_db()
        self.assertEqual(order.status, "new")
        self.assertIsNone(order.manager_id)
        self.assertFalse(OrderStatusEvent.objects.exists())

    def test_both_take_methods_require_model_permission(self):
        self.login_manager(permission=False)
        order = Order.objects.create(name="Client", phone="123")
        for method in (self.client.get, self.client.post):
            self.assertEqual(method(self.take_url(order)).status_code, 403)
        order.refresh_from_db()
        self.assertEqual(order.status, "new")

    def test_post_rechecks_locked_status_and_does_not_reassign_existing_order(self):
        user = self.login_manager()
        order = Order.objects.create(name="Client", phone="123")
        original_get = Order.objects.select_for_update
        with patch.object(Order.objects, "select_for_update", wraps=original_get) as locked:
            self.assertEqual(self.client.post(self.take_url(order)).status_code, 302)
        self.assertGreaterEqual(locked.call_count, 1)
        order.refresh_from_db()
        self.assertEqual(order.manager_id, user.pk)
        self.assertEqual(order.status, "in_progress")
        for status in ("in_progress", "done"):
            self.client.get(self.take_url(order))
            Order.objects.filter(pk=order.pk).update(status=status, manager=None)
            response = self.client.post(self.take_url(order))
            self.assertRedirects(
                response,
                "https://shop.example" + reverse("admin:service_order_change", args=[order.pk]),
                fetch_redirect_response=False,
            )
            self.assertIn(
                dict(Order._meta.get_field("status").choices)[status],
                str(list(get_messages(response.wsgi_request))),
            )
            order.refresh_from_db()
            self.assertIsNone(order.manager_id)
            self.assertEqual(order.status, status)
        self.assertEqual(OrderStatusEvent.objects.count(), 1)
