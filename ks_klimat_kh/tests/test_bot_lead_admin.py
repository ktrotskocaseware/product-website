from django.contrib import admin
from django.test import TestCase

from service.admin import BotLeadAdmin
from service.models import BotLead


class BotLeadAdminTelegramLinkTests(TestCase):
    def setUp(self):
        self.model_admin = BotLeadAdmin(BotLead, admin.site)

    def test_shows_dialog_link_when_username_is_known(self):
        lead = BotLead.objects.create(
            telegram_user_id=555,
            telegram_username="lead_user",
            intent=BotLead.INTENT_CONSULT,
            message="Хочу консультацію",
        )

        link = self.model_admin.telegram_dialog_link(lead)

        self.assertIn("https://t.me/lead_user", link)
        self.assertIn("@lead_user", link)

    def test_shows_placeholder_when_username_is_missing(self):
        lead = BotLead.objects.create(
            telegram_user_id=556,
            telegram_username="",
            intent=BotLead.INTENT_CONSULT,
            message="Хочу консультацію",
        )

        self.assertEqual(self.model_admin.telegram_dialog_link(lead), "-")
