from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from service.admin import AirConditioningServiceAdmin
from service.models import AirConditioningService


class ServicePriceAdminEditableTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = get_user_model().objects.create_superuser(
            username="prices-manager",
            email="prices-manager@example.com",
            password="test-password",
        )
        cls.service = AirConditioningService.objects.create(
            service_name="Чистка спліт-системи",
            service_price="від 800 грн",
            price_from="800.00",
            currency=AirConditioningService.CURRENCY_UAH,
        )

    def test_price_fields_are_listed_as_editable_in_admin(self):
        self.assertIn("service_price", AirConditioningServiceAdmin.list_editable)
        self.assertIn("price_from", AirConditioningServiceAdmin.list_editable)
        self.assertIn("currency", AirConditioningServiceAdmin.list_editable)

    def test_manager_can_change_the_displayed_price_from_the_changelist(self):
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse("admin:service_airconditioningservice_changelist"),
            {
                "form-TOTAL_FORMS": "1",
                "form-INITIAL_FORMS": "1",
                "form-MIN_NUM_FORMS": "0",
                "form-MAX_NUM_FORMS": "1000",
                "form-0-id": str(self.service.pk),
                "form-0-service_price": "від 950 грн",
                "form-0-price_from": "950.00",
                "form-0-currency": AirConditioningService.CURRENCY_UAH,
                "_save": "Save",
            },
        )

        self.assertEqual(response.status_code, 302)
        self.service.refresh_from_db()
        self.assertEqual(self.service.service_price, "від 950 грн")

    def test_updated_price_is_shown_on_the_public_services_page(self):
        self.service.service_price = "від 950 грн"
        self.service.save()

        response = self.client.get(reverse("service"))

        self.assertContains(response, "від 950 грн")
