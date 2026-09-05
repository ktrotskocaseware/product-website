from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.urls import reverse

from catalog.models import CatalogProduct, Company, ConditionerOrder
from ks_klimat_kh.admin import OrderStatusEventAdmin
from ks_klimat_kh.models import OrderStatusEvent
from ks_klimat_kh.order_status import ORDER_STATUS_DONE, ORDER_STATUS_IN_PROGRESS, transition_order
from service.admin import OrderAdmin
from service.models import Order, ServiceOrder


class OrderStatusHistoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = get_user_model().objects.create_superuser(
            username="audit-manager",
            email="audit@example.com",
            password="test-password",
        )
        company = Company.objects.create(name="Audit Brand")
        cls.product = CatalogProduct.objects.create(
            brand=company,
            name="Audit AC",
            model="AUDIT-1",
            slug="audit-ac",
            source_key="audit-ac",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_AIR_CONDITIONER,
            description="Audit product",
        )

    def create_orders(self):
        return (
            Order.objects.create(name="Home", phone="+380501111111", place="Home"),
            ServiceOrder.objects.create(
                name="Service",
                phone="+380502222222",
                place="Cleaning",
                address="Kharkiv",
            ),
            ConditionerOrder.objects.create(
                name="Catalog",
                phone="+380503333333",
                address="Kharkiv",
                conditioner=self.product,
            ),
        )

    def test_transition_records_actor_source_and_each_order_type(self):
        orders = self.create_orders()

        for order in orders:
            transition_order(
                order,
                ORDER_STATUS_IN_PROGRESS,
                manager=self.manager,
                actor=self.manager,
                source="admin_action",
            )

        events = list(OrderStatusEvent.objects.order_by("order_type"))
        self.assertEqual(len(events), 3)
        self.assertEqual({event.order_type for event in events}, {order._meta.label_lower for order in orders})
        self.assertTrue(all(event.previous_status == "new" for event in events))
        self.assertTrue(all(event.new_status == ORDER_STATUS_IN_PROGRESS for event in events))
        self.assertTrue(all(event.actor == self.manager for event in events))
        self.assertTrue(all(event.source == "admin_action" for event in events))

    def test_transition_to_same_status_does_not_create_noise(self):
        order = self.create_orders()[0]

        transition_order(order, order.status, source="system")

        self.assertFalse(OrderStatusEvent.objects.exists())

    def test_transition_locks_row_against_stale_instance_overwrite(self):
        """A manager loads an order, then a second transition (e.g. a Telegram
        button handler) runs against a stale in-memory copy of the same row.
        transition_order must lock and re-read the current row so the stale
        transition cannot silently erase the first transition's manager
        assignment, and so its audit event records the real previous status
        instead of the stale one still held in memory."""
        order = self.create_orders()[0]
        stale_copy = Order.objects.get(pk=order.pk)

        transition_order(order, ORDER_STATUS_IN_PROGRESS, manager=self.manager, source="system")
        transition_order(stale_copy, ORDER_STATUS_DONE, source="system")

        order.refresh_from_db()
        self.assertEqual(order.status, ORDER_STATUS_DONE)
        self.assertEqual(order.manager, self.manager)

        events = list(OrderStatusEvent.objects.order_by("id"))
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0].previous_status, "new")
        self.assertEqual(events[0].new_status, ORDER_STATUS_IN_PROGRESS)
        self.assertEqual(events[1].previous_status, ORDER_STATUS_IN_PROGRESS)
        self.assertEqual(events[1].new_status, ORDER_STATUS_DONE)

    def test_direct_admin_save_records_status_change(self):
        order = self.create_orders()[0]
        request = RequestFactory().post("/admin/service/order/1/change/")
        request.user = self.manager
        model_admin = OrderAdmin(Order, admin.site)
        order.status = ORDER_STATUS_DONE

        model_admin.save_model(request, order, form=None, change=True)

        event = OrderStatusEvent.objects.get()
        self.assertEqual(event.order_type, "service.order")
        self.assertEqual(event.order_id, order.pk)
        self.assertEqual(event.previous_status, "new")
        self.assertEqual(event.new_status, ORDER_STATUS_DONE)
        self.assertEqual(event.actor, self.manager)
        self.assertEqual(event.source, "admin_edit")

    def test_bulk_admin_action_records_each_changed_order(self):
        first = self.create_orders()[0]
        second = Order.objects.create(name="Second", phone="+380504444444", place="Office")
        request = RequestFactory().post("/admin/service/order/")
        request.user = self.manager
        model_admin = OrderAdmin(Order, admin.site)
        model_admin.message_user = lambda *args, **kwargs: None

        model_admin.mark_in_progress(request, Order.objects.filter(pk__in=(first.pk, second.pk)))

        self.assertEqual(OrderStatusEvent.objects.filter(source="admin_action").count(), 2)
        self.assertEqual(
            set(OrderStatusEvent.objects.values_list("order_id", flat=True)),
            {first.pk, second.pk},
        )

    def test_list_editable_post_is_audited(self):
        order = self.create_orders()[0]
        self.client.force_login(self.manager)

        response = self.client.post(
            reverse("admin:service_order_changelist"),
            {
                "form-TOTAL_FORMS": "1",
                "form-INITIAL_FORMS": "1",
                "form-MIN_NUM_FORMS": "0",
                "form-MAX_NUM_FORMS": "1000",
                "form-0-id": str(order.pk),
                "form-0-status": ORDER_STATUS_IN_PROGRESS,
                "form-0-manager": str(self.manager.pk),
                "_save": "Save",
            },
        )

        self.assertEqual(response.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.status, ORDER_STATUS_IN_PROGRESS)
        self.assertTrue(
            OrderStatusEvent.objects.filter(
                order_type="service.order",
                order_id=order.pk,
                previous_status="new",
                new_status=ORDER_STATUS_IN_PROGRESS,
                actor=self.manager,
                source="admin_edit",
            ).exists()
        )

    def test_audit_admin_is_read_only(self):
        model_admin = OrderStatusEventAdmin(OrderStatusEvent, admin.site)
        request = RequestFactory().get("/admin/ks_klimat_kh/orderstatusevent/")
        request.user = self.manager

        self.assertFalse(model_admin.has_add_permission(request))
        self.assertFalse(model_admin.has_change_permission(request))
        self.assertFalse(model_admin.has_delete_permission(request))
