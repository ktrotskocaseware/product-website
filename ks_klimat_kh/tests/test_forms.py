from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from catalog.forms import ConditionerOrderForm, ReviewForm
from catalog.models import CatalogProduct, CatalogProductPrice, Color, Company
from service.forms import OrderForm, ServiceOrderForm
from service.models import AirConditioningService, ServiceOrder, ServiceOrderItem


def create_catalog_product(company, name, price):
    product = CatalogProduct.objects.create(
        brand=company,
        name=name,
        model=name,
        slug=name.lower().replace(" ", "-"),
        source_key=f"test-{name.lower().replace(' ', '-')}",
        category="air_conditioners",
        product_type=CatalogProduct.TYPE_AIR_CONDITIONER,
        main_image="catalog/air_conditioner_photos/test.png",
        description="Test description",
    )
    CatalogProductPrice.objects.create(
        product=product,
        price_type=CatalogProductPrice.TYPE_RETAIL,
        currency=CatalogProductPrice.CURRENCY_UAH,
        amount=price,
        source_sheet="test",
        source_row=product.id,
    )
    return product


class ReviewFormTests(TestCase):
    def setUp(self):
        company = Company.objects.create(name="Test Company")
        self.conditioner = create_catalog_product(company, "Test AC", "1000.00")
        self.user = get_user_model().objects.create_user(
            username="reviewer",
            email="reviewer@example.com",
            password="pass1234",
        )

    def test_review_form_accepts_short_text(self):
        form = ReviewForm(data={"text": "short", "rating": 5})
        self.assertTrue(form.is_valid())

    def test_review_form_rejects_invalid_rating(self):
        form = ReviewForm(data={"text": "This is a long enough review text.", "rating": 6})
        self.assertFalse(form.is_valid())
        self.assertIn("rating", form.errors)

    def test_review_form_accepts_valid_payload(self):
        form = ReviewForm(data={"text": "This is a long enough review text.", "rating": 5})
        self.assertTrue(form.is_valid())


class ConditionerOrderFormTests(TestCase):
    def setUp(self):
        company = Company.objects.create(name="Order Company")
        self.conditioner = create_catalog_product(company, "Order AC", "1500.00")
        self.allowed_color = Color.objects.create(name="White", hash="#ffffff")
        self.disallowed_color = Color.objects.create(name="Black", hash="#000000")
        self.conditioner.colors.add(self.allowed_color)

    def test_order_form_rejects_color_not_available_for_conditioner(self):
        form = ConditionerOrderForm(
            data={
                "name": "Ivan",
                "phone": "+380501112233",
                "address": "Test street 1",
                "color": self.disallowed_color.id,
            },
            conditioner=self.conditioner,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("color", form.errors)

    def test_order_form_accepts_available_color(self):
        form = ConditionerOrderForm(
            data={
                "name": "Ivan",
                "phone": "+380501112233",
                "address": "Test street 1",
                "color": self.allowed_color.id,
            },
            conditioner=self.conditioner,
        )
        self.assertTrue(form.is_valid())


class ServiceFormsTests(TestCase):
    def setUp(self):
        self.service = AirConditioningService.objects.create(service_name="Cleaning", service_price="1000 UAH")

    def test_order_form_rejects_invalid_phone(self):
        form = OrderForm(data={"name": "User", "phone": "abc", "option": "Office"})
        self.assertFalse(form.is_valid())
        self.assertIn("phone", form.errors)

    def test_service_order_form_requires_service_selection(self):
        form = ServiceOrderForm(
            data={
                "name": "User",
                "phone": "+380501112233",
                "address": "Street 1",
            },
            services_queryset=AirConditioningService.objects.all(),
        )
        self.assertFalse(form.is_valid())
        self.assertIn("services", form.errors)

    def test_service_order_form_accepts_valid_payload(self):
        form = ServiceOrderForm(
            data={
                "name": "User",
                "phone": "+380501112233",
                "address": "Street 1",
                "services": [self.service.id],
            },
            services_queryset=AirConditioningService.objects.all(),
        )
        self.assertTrue(form.is_valid())

    def test_service_order_stores_structured_items_and_snapshot(self):
        response = self.client.post(
            reverse("service"),
            {
                "name": "User",
                "phone": "+380501112233",
                "address": "Street 1",
                "services": [self.service.id],
            },
        )

        self.assertEqual(response.status_code, 302)
        order = ServiceOrder.objects.get()
        item = ServiceOrderItem.objects.get(order=order)
        self.assertEqual(item.service, self.service)
        self.assertEqual(item.name_snapshot, "Cleaning")
        self.assertEqual(item.price_snapshot, "1000 UAH")
        self.assertEqual(order.service_summary, "Cleaning")
