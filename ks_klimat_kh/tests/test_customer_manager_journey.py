from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from catalog.models import CatalogProduct, CatalogProductPrice, Color, Company, ConditionerOrder
from ks_klimat_kh.models import NotificationOutbox, OrderStatusEvent


@override_settings(
    RATE_LIMITS={"conditioner_order": {"limit": 100, "window": 60}},
    SITE_URL="https://shop.example",
)
class CustomerManagerJourneyTests(TestCase):
    """Protect the lead-based sales journey from the product page to closure."""

    @classmethod
    def setUpTestData(cls):
        cls.manager = get_user_model().objects.create_superuser(
            username="journey-manager",
            email="journey-manager@example.com",
            password="test-password",
        )
        company = Company.objects.create(name="Journey Climate")
        cls.product = CatalogProduct.objects.create(
            brand=company,
            name="Journey Air 12",
            model="JOURNEY-12",
            slug="journey-air-12",
            source_key="journey-air-12",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_AIR_CONDITIONER,
            description="Test product",
            recommended_area_m2=35,
            warranty_months=36,
        )
        cls.color = Color.objects.create(name="White", hash="#FFFFFF")
        cls.product.colors.add(cls.color)
        CatalogProductPrice.objects.create(
            product=cls.product,
            price_type=CatalogProductPrice.TYPE_RETAIL,
            currency=CatalogProductPrice.CURRENCY_UAH,
            amount="24999.00",
            source_sheet="journey",
            source_row=1,
        )

    def test_customer_order_is_delivered_to_manager_and_closed_with_audit_history(self):
        product_url = reverse("conditioner_detail", kwargs={"slug": self.product.slug})

        product_page = self.client.get(product_url)
        self.assertEqual(product_page.status_code, 200)
        self.assertContains(product_page, "Journey Air 12")
        self.assertContains(product_page, "24\u00a0999\u00a0грн")
        self.assertContains(product_page, 'name="color"')

        customer_response = self.client.post(
            product_url,
            {
                "name": "Test Customer",
                "phone": "+380501234567",
                "address": "Kharkiv Test Street 1",
                "color": self.color.pk,
            },
            follow=True,
        )
        self.assertEqual(customer_response.status_code, 200)
        order = ConditionerOrder.objects.get()
        self.assertContains(customer_response, f"Заявку №{order.id} отримано.")
        self.assertEqual(order.conditioner, self.product)
        self.assertEqual(order.color, self.color)
        self.assertEqual(order.status, "new")
        self.assertEqual(order.source_page, product_url)

        notification = NotificationOutbox.objects.get(event_type="conditioner_order_created")
        self.assertEqual(notification.status, NotificationOutbox.STATUS_PENDING)
        self.assertIn("Journey Air 12", notification.payload["text"])
        self.assertIn(f"https://shop.example{product_url}", notification.payload["text"])

        with patch("ks_klimat_kh.management.commands.process_notification_outbox.send_message") as send_message:
            call_command("process_notification_outbox")
        notification.refresh_from_db()
        self.assertEqual(notification.status, NotificationOutbox.STATUS_SENT)
        send_message.assert_called_once()

        self.assertTrue(self.client.login(username="journey-manager", password="test-password"))
        changelist = self.client.get(reverse("admin:catalog_conditionerorder_changelist"))
        self.assertEqual(changelist.status_code, 200)
        self.assertContains(changelist, "Test Customer")
        self.assertContains(changelist, "Journey Air 12")

        detail = self.client.get(reverse("admin:catalog_conditionerorder_change", args=[order.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "+380501234567")
        self.assertContains(detail, "Kharkiv Test Street 1")
        self.assertContains(detail, 'id="id_admin_comment"')

        assign_response = self.client.post(
            reverse("admin:catalog_conditionerorder_changelist"),
            {"action": "assign_to_me", "_selected_action": str(order.pk), "index": "0"},
        )
        self.assertEqual(assign_response.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.status, "in_progress")
        self.assertEqual(order.manager, self.manager)

        done_response = self.client.post(
            reverse("admin:catalog_conditionerorder_changelist"),
            {"action": "mark_done", "_selected_action": str(order.pk), "index": "0"},
        )
        self.assertEqual(done_response.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.status, "done")
        self.assertIsNotNone(order.completed_at)
        self.assertEqual(
            list(
                OrderStatusEvent.objects.filter(order_type="catalog.conditionerorder", order_id=order.pk)
                .order_by("created_at")
                .values_list("previous_status", "new_status", "actor")
            ),
            [("new", "in_progress", self.manager.pk), ("in_progress", "done", self.manager.pk)],
        )
