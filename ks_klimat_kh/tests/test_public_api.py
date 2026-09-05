from django.test import TestCase, override_settings
from django.urls import reverse

from catalog.models import CatalogProduct, CatalogProductPrice, Company


@override_settings(SITE_URL="https://shop.example")
class PublicCatalogApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        company = Company.objects.create(name="API brand")
        cls.public_product = CatalogProduct.objects.create(
            brand=company,
            name="Public API Air",
            model="API-25",
            slug="public-api-air",
            source_key="public-api-air",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_AIR_CONDITIONER,
            recommended_area_m2=25,
            is_in_stock=True,
            description="Safe public description",
        )
        CatalogProductPrice.objects.create(
            product=cls.public_product,
            price_type=CatalogProductPrice.TYPE_RETAIL,
            currency=CatalogProductPrice.CURRENCY_UAH,
            amount="21000.00",
            source_sheet="tests",
            source_row=1,
        )
        CatalogProduct.objects.create(
            brand=company,
            name="Hidden API Air",
            model="API-HIDDEN",
            slug="hidden-api-air",
            source_key="hidden-api-air",
            category="air_conditioners",
            product_type=CatalogProduct.TYPE_AIR_CONDITIONER,
            is_active=False,
        )

    def test_list_exposes_only_public_product_fields(self):
        response = self.client.get(reverse("api_product_list"), {"stock": "in_stock", "area_max": 25})

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["meta"]["total"], 1)
        self.assertEqual(body["data"][0]["name"], "Public API Air")
        self.assertEqual(body["data"][0]["url"], "https://shop.example/catalog/public-api-air/")
        self.assertNotIn("description", body["data"][0])

    def test_detail_is_read_only_and_hides_non_public_products(self):
        response = self.client.get(reverse("api_product_detail", kwargs={"slug": self.public_product.slug}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["description"], "Safe public description")

        self.assertEqual(
            self.client.get(reverse("api_product_detail", kwargs={"slug": "hidden-api-air"})).status_code, 404
        )
        self.assertEqual(self.client.post(reverse("api_product_list")).status_code, 405)
