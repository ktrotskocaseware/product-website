import json
from decimal import Decimal
from io import StringIO
from unittest.mock import patch
from urllib import error

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from django.forms import modelform_factory
from django.test import TestCase
from django.urls import reverse

from .data_quality import audit_product
from .models import CatalogProduct, CatalogProductPrice, Color, Company, ExchangeRate


class ColorValidationTests(TestCase):
    def test_accepts_strict_six_digit_hex_color(self):
        color = Color(name="Білий", hash="#FfFfFf")

        color.full_clean()

    def test_model_validation_rejects_css_injection(self):
        color = Color(name="Небезпечний", hash="red;display:none")

        with self.assertRaises(ValidationError) as context:
            color.full_clean()

        self.assertIn("hash", context.exception.message_dict)

    def test_model_form_rejects_non_hex_color(self):
        color_form = modelform_factory(Color, fields=("name", "hash"))

        form = color_form(data={"name": "Некоректний", "hash": "#fff"})

        self.assertFalse(form.is_valid())
        self.assertIn("hash", form.errors)

    def test_color_may_be_unspecified(self):
        color = Color(name="Без кольору", hash=None)

        color.full_clean()


def _make_product(name, *, price=None, rating_avg=None, rating_count=0, area=None):
    company = Company.objects.create(name=f"{name} Brand")
    product = CatalogProduct.objects.create(
        brand=company,
        name=name,
        model=name,
        slug=name.lower().replace(" ", "-"),
        source_key=f"sort-test-{name.lower().replace(' ', '-')}",
        category="air_conditioners",
        product_type=CatalogProduct.TYPE_AIR_CONDITIONER,
        description="Test",
        is_active=True,
        is_indexable=True,
        rating_avg=rating_avg,
        rating_count=rating_count,
        recommended_area_m2=area,
    )
    if price is not None:
        CatalogProductPrice.objects.create(
            product=product,
            price_type=CatalogProductPrice.TYPE_RETAIL,
            currency=CatalogProductPrice.CURRENCY_UAH,
            amount=price,
            source_sheet="test",
            source_row=product.id,
        )
    return product


class CatalogSortTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.cheap = _make_product("Cheap AC", price="10000.00", rating_avg="3.00", rating_count=1, area=20)
        cls.mid = _make_product("Mid AC", price="20000.00", rating_avg="4.50", rating_count=10, area=35)
        cls.pricey = _make_product("Pricey AC", price="30000.00", rating_avg="4.00", rating_count=3, area=50)
        cls.no_price = _make_product("No Price AC", price=None, rating_avg=None, rating_count=0, area=15)

    def _names(self, response):
        return [item.name for item in response.context["conditioners"]]

    def test_price_asc_orders_priced_items_first_then_unpriced(self):
        response = self.client.get(reverse("catalog"), {"sort": "price_asc"})

        self.assertEqual(
            self._names(response),
            ["Cheap AC", "Mid AC", "Pricey AC", "No Price AC"],
        )

    def test_price_desc_orders_priced_items_first_then_unpriced(self):
        response = self.client.get(reverse("catalog"), {"sort": "price_desc"})

        self.assertEqual(
            self._names(response),
            ["Pricey AC", "Mid AC", "Cheap AC", "No Price AC"],
        )

    def test_popularity_orders_by_rating_count(self):
        response = self.client.get(reverse("catalog"), {"sort": "popularity"})

        self.assertEqual(
            self._names(response),
            ["Mid AC", "Pricey AC", "Cheap AC", "No Price AC"],
        )

    def test_rating_orders_by_rating_avg(self):
        response = self.client.get(reverse("catalog"), {"sort": "rating"})

        self.assertEqual(self._names(response)[:3], ["Mid AC", "Pricey AC", "Cheap AC"])

    def test_area_orders_ascending(self):
        response = self.client.get(reverse("catalog"), {"sort": "area"})

        self.assertEqual(
            self._names(response),
            ["No Price AC", "Cheap AC", "Mid AC", "Pricey AC"],
        )

    def test_unknown_sort_value_falls_back_to_default_without_error(self):
        response = self.client.get(reverse("catalog"), {"sort": "'; DROP TABLE catalog_catalogproduct; --"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(CatalogProduct.objects.count(), 4)

    def test_sort_choice_is_preserved_across_pagination(self):
        response = self.client.get(reverse("catalog"), {"sort": "price_desc"})

        self.assertIn("sort=price_desc", response.context["pagination_query"])


class ProductAvailabilityCtaTests(TestCase):
    def test_in_stock_product_shows_call_back_cta(self):
        product = _make_product("Available AC", price="15000.00")
        product.is_in_stock = True
        product.save()

        response = self.client.get(reverse("conditioner_detail", kwargs={"slug": product.slug}))

        self.assertContains(response, "Залишити заявку — передзвонимо за 15 хв")
        self.assertContains(response, "Надіслати заявку")
        self.assertNotContains(response, "Уточнити строк постачання")

    def test_out_of_stock_product_shows_supply_lead_time_cta(self):
        product = _make_product("Backorder AC", price="15000.00")
        product.is_in_stock = False
        product.save()

        response = self.client.get(reverse("conditioner_detail", kwargs={"slug": product.slug}))

        self.assertContains(response, "Уточнити строк постачання")
        self.assertContains(response, "Надіслати запит на постачання")
        self.assertContains(response, "менеджер уточнить строк постачання")
        self.assertNotContains(response, "Залишити заявку — передзвонимо за 15 хв")


class ExchangeRateConversionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_uah_price_converts_to_itself(self):
        product = _make_product("UAH Priced AC", price="15000.00")

        self.assertEqual(product.primary_price_uah, Decimal("15000.00"))
        self.assertFalse(product.primary_price_is_foreign)

    def test_foreign_price_converts_using_configured_rate(self):
        ExchangeRate.objects.filter(currency="USD").update(rate_to_uah=Decimal("40.0000"))
        company = Company.objects.create(name="USD Brand")
        product = CatalogProduct.objects.create(
            brand=company,
            name="USD Priced AC",
            model="USD-1",
            slug="usd-priced-ac",
            source_key="usd-priced-ac",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_AIR_CONDITIONER,
        )
        CatalogProductPrice.objects.create(
            product=product,
            price_type=CatalogProductPrice.TYPE_RETAIL,
            currency=CatalogProductPrice.CURRENCY_USD,
            amount="500.00",
            source_sheet="test",
            source_row=1,
        )

        self.assertEqual(product.primary_price_uah, Decimal("20000.00"))
        self.assertTrue(product.primary_price_is_foreign)
        self.assertEqual(product.primary_price, Decimal("500.00"))
        self.assertEqual(product.primary_currency, CatalogProductPrice.CURRENCY_USD)

    def test_foreign_price_without_configured_rate_does_not_guess(self):
        ExchangeRate.objects.filter(currency="EUR").update(rate_to_uah=None)
        company = Company.objects.create(name="EUR Brand")
        product = CatalogProduct.objects.create(
            brand=company,
            name="EUR Priced AC",
            model="EUR-1",
            slug="eur-priced-ac",
            source_key="eur-priced-ac",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_AIR_CONDITIONER,
        )
        CatalogProductPrice.objects.create(
            product=product,
            price_type=CatalogProductPrice.TYPE_RETAIL,
            currency=CatalogProductPrice.CURRENCY_EUR,
            amount="450.00",
            source_sheet="test",
            source_row=1,
        )

        self.assertIsNone(product.primary_price_uah)
        self.assertEqual(product.primary_price, Decimal("450.00"))

    def test_editing_rate_invalidates_cache_immediately(self):
        rate = ExchangeRate.objects.get(currency="USD")
        rate.rate_to_uah = Decimal("38.0000")
        rate.save()
        self.assertEqual(ExchangeRate.get_rates()["USD"], Decimal("38.0000"))

        rate.rate_to_uah = Decimal("41.0000")
        rate.save()

        self.assertEqual(ExchangeRate.get_rates()["USD"], Decimal("41.0000"))


class CatalogPriceSortMixedCurrencyTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        ExchangeRate.objects.filter(currency="USD").update(rate_to_uah=Decimal("40.0000"))

    def _product_with_price(self, name, currency, amount):
        company = Company.objects.create(name=f"{name} Brand")
        product = CatalogProduct.objects.create(
            brand=company,
            name=name,
            model=name,
            slug=name.lower().replace(" ", "-"),
            source_key=f"mixed-{name.lower().replace(' ', '-')}",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_AIR_CONDITIONER,
            is_active=True,
            is_indexable=True,
        )
        CatalogProductPrice.objects.create(
            product=product,
            price_type=CatalogProductPrice.TYPE_RETAIL,
            currency=currency,
            amount=amount,
            source_sheet="test",
            source_row=product.id,
        )
        return product

    def test_price_asc_compares_uah_equivalent_not_raw_numbers(self):
        # 300 USD -> 12 000 UAH, which is cheaper than a 15 000 UAH item even
        # though "300" looks smaller than "15000" as a raw number.
        cheap_usd = self._product_with_price("Cheap USD AC", CatalogProductPrice.CURRENCY_USD, "300.00")
        pricier_uah = self._product_with_price("Pricier UAH AC", CatalogProductPrice.CURRENCY_UAH, "15000.00")

        response = self.client.get(reverse("catalog"), {"sort": "price_asc"})

        names = [item.name for item in response.context["conditioners"]]
        self.assertEqual(names, [cheap_usd.name, pricier_uah.name])


class ExchangeRateAdminTests(TestCase):
    def test_rows_are_seeded_and_cannot_be_added_or_deleted(self):
        from django.contrib import admin as admin_site

        from .admin import ExchangeRateAdmin

        self.assertEqual(set(ExchangeRate.objects.values_list("currency", flat=True)), {"USD", "EUR"})

        model_admin = ExchangeRateAdmin(ExchangeRate, admin_site.site)
        self.assertFalse(model_admin.has_add_permission(request=None))
        self.assertFalse(model_admin.has_delete_permission(request=None))


def _complete_product(**overrides):
    """A product that should pass every audit_product check cleanly."""
    company = Company.objects.create(name=overrides.pop("brand_name", "Complete Brand"))
    defaults = {
        "brand": company,
        "name": "Complete AC",
        "model": "COMPLETE-1",
        "slug": "complete-ac",
        "source_key": "complete-ac",
        "category": "air_conditioners",
        "product_type": CatalogProduct.TYPE_AIR_CONDITIONER,
        "short_description": "Коротко про товар",
        "specs": {"power": "2.5 kW"},
        "warranty_months": 24,
        "recommended_area_m2": 25,
        "is_in_stock": True,
        "main_image": "catalog/products/complete.jpg",
    }
    defaults.update(overrides)
    product = CatalogProduct.objects.create(**defaults)
    CatalogProductPrice.objects.create(
        product=product,
        price_type=CatalogProductPrice.TYPE_RETAIL,
        currency=CatalogProductPrice.CURRENCY_UAH,
        amount="20000.00",
        source_sheet="test",
        source_row=product.id,
    )
    return product


class CatalogDataQualityAuditTests(TestCase):
    def _codes(self, product, severity=None):
        issues = audit_product(product)
        if severity is not None:
            issues = [i for i in issues if i[0] == severity]
        return {code for _, code, _ in issues}

    def test_complete_product_has_no_issues(self):
        product = _complete_product()

        self.assertEqual(audit_product(product), [])

    def test_missing_name_slug_and_source_key_are_reported(self):
        product = _complete_product()
        product.name = product.slug = product.source_key = ""

        codes = self._codes(product, "error")
        self.assertIn("missing_name", codes)
        self.assertIn("missing_slug", codes)
        self.assertIn("missing_source_key", codes)

    def test_missing_photo_is_an_error(self):
        product = _complete_product(main_image="")

        self.assertIn("missing_photo", self._codes(product, "error"))

    def test_no_current_price_is_an_error(self):
        product = _complete_product()
        product.prices.update(is_current=False)

        self.assertIn("missing_price", self._codes(product, "error"))

    def test_price_without_currency_or_non_positive_amount_is_an_error(self):
        product = _complete_product()
        product.prices.update(currency="", amount="-5.00")

        codes = self._codes(product, "error")
        self.assertIn("price_missing_currency", codes)
        self.assertIn("price_not_positive", codes)

    def test_in_stock_without_price_is_an_error(self):
        product = _complete_product(is_in_stock=True)
        product.prices.all().delete()

        self.assertIn("in_stock_without_price", self._codes(product, "error"))

    def test_missing_area_for_conditioner_type_is_an_error(self):
        product = _complete_product(recommended_area_m2=None)

        self.assertIn("missing_area", self._codes(product, "error"))

    def test_missing_area_for_accessory_type_is_not_an_error(self):
        product = _complete_product(product_type=CatalogProduct.TYPE_ACCESSORY, recommended_area_m2=None)

        self.assertNotIn("missing_area", self._codes(product, "error"))

    def test_missing_area_for_vrf_component_is_not_an_error(self):
        product = _complete_product(
            product_type=CatalogProduct.TYPE_SEMI_INDUSTRIAL,
            recommended_area_m2=None,
            specs={"source_product_type": "vrf"},
        )

        self.assertNotIn("missing_area", self._codes(product, "error"))

    def test_foreign_price_without_exchange_rate_is_a_warning_not_an_error(self):
        product = _complete_product()
        product.prices.update(currency=CatalogProductPrice.CURRENCY_USD, amount="500.00")
        ExchangeRate.objects.filter(currency="USD").update(rate_to_uah=None)

        self.assertIn("price_missing_exchange_rate", self._codes(product, "warning"))
        self.assertEqual(self._codes(product, "error"), set())

    def test_missing_description_warranty_and_specs_are_warnings_only(self):
        product = _complete_product(short_description="", warranty_months=0, specs={})

        codes = self._codes(product, "warning")
        self.assertEqual(codes, {"missing_short_description", "missing_warranty", "missing_specs"})
        self.assertEqual(self._codes(product, "error"), set())


class AuditCatalogDataCommandTests(TestCase):
    def test_reports_errors_and_exits_zero_by_default(self):
        _complete_product()
        broken = _complete_product(
            brand_name="Broken Brand", name="Broken AC", slug="broken-ac", source_key="broken-ac"
        )
        broken.prices.all().delete()

        out = StringIO()
        call_command("audit_catalog_data", stdout=out)

        output = out.getvalue()
        self.assertIn("Broken AC", output)
        self.assertIn("Немає жодної актуальної ціни", output)
        self.assertNotIn("Complete AC", output)

    def test_strict_flag_raises_command_error_when_errors_exist(self):
        broken = _complete_product()
        broken.prices.all().delete()

        with self.assertRaises(CommandError):
            call_command("audit_catalog_data", "--strict", stdout=StringIO())

    def test_json_output_is_well_formed(self):
        broken = _complete_product()
        broken.prices.all().delete()

        out = StringIO()
        call_command("audit_catalog_data", "--json", stdout=out)

        payload = json.loads(out.getvalue())
        self.assertEqual(len(payload["products"]), 1)
        codes = {issue["code"] for issue in payload["products"][0]["errors"]}
        self.assertEqual(codes, {"missing_price", "in_stock_without_price"})
        self.assertEqual(payload["total_errors"], len(codes))

    def test_warnings_flag_includes_warning_level_issues(self):
        _complete_product(short_description="")

        out = StringIO()
        call_command("audit_catalog_data", "--warnings", stdout=out)

        self.assertIn("Відсутній короткий опис", out.getvalue())


PRIVATBANK_SAMPLE_RESPONSE = json.dumps(
    [
        {"ccy": "EUR", "base_ccy": "UAH", "buy": "43.00000", "sale": "44.50000"},
        {"ccy": "USD", "base_ccy": "UAH", "buy": "41.20000", "sale": "42.10000"},
        {"ccy": "RUB", "base_ccy": "UAH", "buy": "0.40000", "sale": "0.45000"},
    ]
).encode("utf-8")


class _FakeUrlResponse:
    def __init__(self, body):
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def read(self):
        return self._body


class UpdateExchangeRatesCommandTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    @patch("catalog.management.commands.update_exchange_rates.request.urlopen")
    def test_updates_usd_and_eur_from_sale_rate_by_default(self, mock_urlopen):
        mock_urlopen.return_value = _FakeUrlResponse(PRIVATBANK_SAMPLE_RESPONSE)

        call_command("update_exchange_rates", stdout=StringIO())

        self.assertEqual(ExchangeRate.objects.get(currency="USD").rate_to_uah, Decimal("42.10000"))
        self.assertEqual(ExchangeRate.objects.get(currency="EUR").rate_to_uah, Decimal("44.50000"))

    @patch("catalog.management.commands.update_exchange_rates.request.urlopen")
    def test_buy_field_option_uses_buy_rate(self, mock_urlopen):
        mock_urlopen.return_value = _FakeUrlResponse(PRIVATBANK_SAMPLE_RESPONSE)

        call_command("update_exchange_rates", "--field", "buy", stdout=StringIO())

        self.assertEqual(ExchangeRate.objects.get(currency="USD").rate_to_uah, Decimal("41.20000"))
        self.assertEqual(ExchangeRate.objects.get(currency="EUR").rate_to_uah, Decimal("43.00000"))

    @patch("catalog.management.commands.update_exchange_rates.request.urlopen")
    def test_unsupported_currency_in_response_is_ignored(self, mock_urlopen):
        mock_urlopen.return_value = _FakeUrlResponse(PRIVATBANK_SAMPLE_RESPONSE)

        call_command("update_exchange_rates", stdout=StringIO())

        self.assertFalse(ExchangeRate.objects.filter(currency="RUB").exists())

    @patch("catalog.management.commands.update_exchange_rates.request.urlopen")
    def test_network_failure_leaves_existing_rate_untouched_and_raises(self, mock_urlopen):
        ExchangeRate.objects.filter(currency="USD").update(rate_to_uah=Decimal("40.0000"))
        mock_urlopen.side_effect = error.URLError("boom")

        with self.assertRaises(CommandError):
            call_command("update_exchange_rates", stdout=StringIO())

        self.assertEqual(ExchangeRate.objects.get(currency="USD").rate_to_uah, Decimal("40.0000"))

    @patch("catalog.management.commands.update_exchange_rates.request.urlopen")
    def test_malformed_json_raises_command_error(self, mock_urlopen):
        mock_urlopen.return_value = _FakeUrlResponse(b"not-json")

        with self.assertRaises(CommandError):
            call_command("update_exchange_rates", stdout=StringIO())

    @patch("catalog.management.commands.update_exchange_rates.request.urlopen")
    def test_updated_rate_is_immediately_visible_through_the_cache(self, mock_urlopen):
        mock_urlopen.return_value = _FakeUrlResponse(PRIVATBANK_SAMPLE_RESPONSE)

        call_command("update_exchange_rates", stdout=StringIO())

        self.assertEqual(ExchangeRate.get_rates()["USD"], Decimal("42.10000"))


class PackageContentsDisplayTests(TestCase):
    def test_set_product_shows_its_components_to_the_customer(self):
        from catalog.models import CatalogProductComponent

        parent = _complete_product(name="Split Set", product_type=CatalogProduct.TYPE_AIR_CONDITIONER_SET)
        indoor_company = Company.objects.create(name="Indoor Brand")
        indoor = CatalogProduct.objects.create(
            brand=indoor_company,
            name="MSY-INDOOR",
            model="MSY-INDOOR",
            slug="msy-indoor",
            source_key="msy-indoor",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_INDOOR_UNIT,
            is_active=True,
            is_indexable=False,
        )
        outdoor = CatalogProduct.objects.create(
            brand=indoor_company,
            name="MUY-OUTDOOR",
            model="MUY-OUTDOOR",
            slug="muy-outdoor",
            source_key="muy-outdoor",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_OUTDOOR_UNIT,
            is_active=True,
            is_indexable=False,
        )
        CatalogProductComponent.objects.create(parent_product=parent, component_product=indoor, role="indoor")
        CatalogProductComponent.objects.create(parent_product=parent, component_product=outdoor, role="outdoor")

        response = self.client.get(reverse("conditioner_detail", kwargs={"slug": parent.slug}))

        self.assertContains(response, "Склад комплекту")
        self.assertContains(response, "Внутрішній блок")
        self.assertContains(response, "MSY-INDOOR")
        self.assertContains(response, "Зовнішній блок")
        self.assertContains(response, "MUY-OUTDOOR")

    def test_product_without_components_hides_the_section(self):
        product = _complete_product()

        response = self.client.get(reverse("conditioner_detail", kwargs={"slug": product.slug}))

        self.assertNotContains(response, "Склад комплекту")

    def test_compatible_accessory_is_shown_separately_from_package_contents(self):
        from catalog.models import CatalogProductComponent

        product = _complete_product(name="Multi Split")
        controller = CatalogProduct.objects.create(
            brand=product.brand,
            name="Центральний контролер CE50-24/E",
            model="CE50-24/E",
            slug="ce50-24-e",
            source_key="ce50-24-e",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_ACCESSORY,
            is_active=True,
            is_indexable=False,
        )
        CatalogProductComponent.objects.create(
            parent_product=product,
            component_product=controller,
            role=CatalogProductComponent.ROLE_COMPATIBLE_ACCESSORY,
        )

        response = self.client.get(reverse("conditioner_detail", kwargs={"slug": product.slug}))

        self.assertContains(response, "Сумісні аксесуари")
        self.assertContains(response, "Центральний контролер CE50-24/E")
        # A compatible accessory is not part of what ships in the box.
        self.assertNotContains(response, "Склад комплекту")

    def test_compatible_accessory_role_is_excluded_from_package_contents(self):
        from catalog.models import CatalogProductComponent

        product = _complete_product(name="Multi Split 2")
        indoor = CatalogProduct.objects.create(
            brand=product.brand,
            name="MSY-INDOOR-2",
            model="MSY-INDOOR-2",
            slug="msy-indoor-2",
            source_key="msy-indoor-2",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_INDOOR_UNIT,
            is_active=True,
            is_indexable=False,
        )
        controller = CatalogProduct.objects.create(
            brand=product.brand,
            name="Controller X",
            model="Controller X",
            slug="controller-x",
            source_key="controller-x",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_ACCESSORY,
            is_active=True,
            is_indexable=False,
        )
        CatalogProductComponent.objects.create(parent_product=product, component_product=indoor, role="indoor")
        CatalogProductComponent.objects.create(
            parent_product=product,
            component_product=controller,
            role=CatalogProductComponent.ROLE_COMPATIBLE_ACCESSORY,
        )

        response = self.client.get(reverse("conditioner_detail", kwargs={"slug": product.slug}))

        package_contents = response.context["package_contents"]
        self.assertEqual([item["name"] for item in package_contents], ["MSY-INDOOR-2"])
        compatible_accessories = response.context["compatible_accessories"]
        self.assertEqual([item.name for item in compatible_accessories], ["Controller X"])


class InternalComponentAuditExemptionTests(TestCase):
    def test_hidden_component_referenced_by_a_set_is_not_flagged_for_missing_price(self):
        from catalog.models import CatalogProductComponent

        parent = _complete_product(name="Parent Set")
        component = CatalogProduct.objects.create(
            brand=parent.brand,
            name="MSY-COMPONENT",
            model="MSY-COMPONENT",
            slug="msy-component",
            source_key="msy-component",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_INDOOR_UNIT,
            is_active=True,
            is_indexable=False,
            is_in_stock=True,
        )
        CatalogProductComponent.objects.create(parent_product=parent, component_product=component, role="indoor")

        codes = {code for _, code, _ in audit_product(component)}

        self.assertNotIn("missing_price", codes)
        self.assertNotIn("in_stock_without_price", codes)

    def test_hidden_product_not_used_in_any_set_is_still_flagged(self):
        orphan = _complete_product(name="Orphan", is_in_stock=True)
        orphan.is_indexable = False
        orphan.save()
        orphan.prices.all().delete()

        codes = {code for _, code, _ in audit_product(orphan)}

        self.assertIn("missing_price", codes)
        self.assertIn("in_stock_without_price", codes)
