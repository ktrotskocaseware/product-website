from decimal import Decimal

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from catalog.models import CatalogProduct, CatalogProductPrice, ExchangeRate
from ks_klimat_kh.tests.factories import create_product


class PublicPriceTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_internal_price_types_are_never_published(self):
        product = create_product(prices=[("dealer", "USD", 500), ("gross", "USD", 600), ("wholesale", "USD", 550)])

        self.assertIsNone(product.primary_offer)
        page = self.client.get(reverse("conditioner_detail", args=[product.slug])).content.decode()
        self.assertIn("Ціну уточнюйте", page)
        for amount in ("500", "600", "550"):
            self.assertNotIn(f"{amount}.00", page)
            self.assertNotIn(f"{amount},00", page)
        payload = self.client.get(reverse("api_product_detail", args=[product.slug])).json()["data"]
        self.assertIsNone(payload["price"])

    def test_retail_euro_price_wins_over_dealer_price(self):
        product = create_product(prices=[("dealer", "USD", 500), ("retail", "EUR", 700)])
        self.assertEqual(product.primary_price, Decimal("700"))
        self.assertEqual(product.primary_currency, "EUR")

    def test_outdated_and_zero_prices_are_not_offers(self):
        product = create_product(prices=[("retail", "UAH", 0)])
        CatalogProductPrice.objects.create(
            product=product, price_type="set", currency="UAH", amount=900, is_current=False
        )
        self.assertIsNone(CatalogProduct.objects.get(pk=product.pk).primary_offer)

    def test_stored_uah_price_follows_prices_and_rates(self):
        product = create_product(prices=[("retail", "USD", 100)])
        self.assertIsNone(product.price_uah)

        rate = ExchangeRate.objects.get(currency="USD")
        rate.rate_to_uah = Decimal("40")
        rate.save()
        product.refresh_from_db()
        self.assertEqual(product.price_uah, Decimal("4000.00"))

        uah_price = CatalogProductPrice.objects.create(
            product=product, price_type="retail", currency="UAH", amount=3900
        )
        product.refresh_from_db()
        self.assertEqual(product.price_uah, Decimal("3900.00"))

        uah_price.delete()
        product.refresh_from_db()
        self.assertEqual(product.price_uah, Decimal("4000.00"))

    def test_refresh_command_repairs_prices_changed_in_bulk(self):
        product = create_product(prices=[("retail", "UAH", 100)])
        updated_at = product.updated_at
        product.prices.update(amount=250)
        call_command("refresh_catalog_prices", verbosity=0)
        product.refresh_from_db()
        self.assertEqual(product.price_uah, Decimal("250.00"))
        self.assertEqual(product.updated_at, updated_at)
