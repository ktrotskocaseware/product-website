from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from catalog.models import ConditionerOrder, ExchangeRate
from ks_klimat_kh.models import NotificationOutbox
from ks_klimat_kh.submissions import TOKEN_FIELD
from ks_klimat_kh.tests.factories import create_product
from service.models import AirConditioningService, Order, ServiceOrder


class OrderSubmissionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def home_data(self, **extra):
        return {"name": "Client", "phone": "0671234567", "option": "Офіс", **extra}

    def test_same_form_creates_one_order(self):
        data = self.home_data(**{TOKEN_FIELD: str(uuid4())})
        for _ in range(2):
            self.assertRedirects(self.client.post(reverse("home"), data), reverse("home"))
        self.assertEqual(Order.objects.count(), 1)

    def test_corrected_data_from_the_same_form_is_a_new_order(self):
        data = self.home_data(**{TOKEN_FIELD: str(uuid4())})
        self.client.post(reverse("home"), data)
        self.client.post(reverse("home"), data | {"phone": "0509876543"})
        self.assertEqual(Order.objects.filter(phone="+380509876543").count(), 1)

    def test_missing_or_broken_token_never_blocks_an_order(self):
        self.client.post(reverse("home"), self.home_data())
        self.client.post(reverse("home"), self.home_data(**{TOKEN_FIELD: "broken"}))
        self.assertEqual(Order.objects.count(), 2)

    def test_failed_order_can_be_retried_with_the_same_token(self):
        data = self.home_data(**{TOKEN_FIELD: str(uuid4())})
        with patch("service.views.notify_home_order", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.client.post(reverse("home"), data)
        self.assertEqual(Order.objects.count(), 0)
        self.client.post(reverse("home"), data)
        self.assertEqual(Order.objects.count(), 1)

    def test_every_order_form_renders_a_token(self):
        product = create_product()
        for url in (reverse("home"), reverse("service"), reverse("conditioner_detail", args=[product.slug])):
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), f'name="{TOKEN_FIELD}"', count=1)

    def test_long_and_identically_named_services_are_accepted(self):
        services = [
            AirConditioningService.objects.create(service_name="Дуже довга назва послуги " * 3, service_price="100")
            for _ in range(3)
        ]
        self.client.post(
            reverse("service"),
            {"name": "Client", "phone": "0671234567", "address": "Kharkiv", "services": [s.id for s in services]},
        )
        order = ServiceOrder.objects.get()
        self.assertGreater(len(order.place), 100)
        self.assertEqual(order.items.count(), 3)
        order.full_clean()

    def test_product_order_keeps_the_offered_price(self):
        rate = ExchangeRate.objects.get(currency="USD")
        rate.rate_to_uah = Decimal("40")
        rate.save()
        product = create_product(prices=[("retail", "USD", 100)])
        self.client.post(
            reverse("conditioner_detail", args=[product.slug]),
            {"name": "Client", "phone": "0671234567", "address": "Kharkiv"},
        )
        rate.rate_to_uah = Decimal("50")
        rate.save()
        order = ConditionerOrder.objects.get()
        self.assertEqual((order.price_amount, order.price_currency, order.price_uah), (100, "USD", 4000))
        self.assertIn("100.00 USD (≈ 4000.00 UAH)", NotificationOutbox.objects.get().payload["text"])

    def test_rate_limited_customer_sees_an_explanation(self):
        for _ in range(5):
            self.client.post(reverse("home"), {})
        response = self.client.post(reverse("home"), self.home_data())
        self.assertContains(response, "Забагато запитів", status_code=429)
        self.assertTrue(int(response["Retry-After"]) > 0)

    def test_anonymous_review_returns_to_the_product_after_login(self):
        product = create_product()
        response = self.client.post(reverse("add_review", args=[product.id]), {"text": "Ok", "rating": 5})
        self.assertRedirects(response, f"{reverse('account_login')}?next=/catalog/{product.slug}/")
