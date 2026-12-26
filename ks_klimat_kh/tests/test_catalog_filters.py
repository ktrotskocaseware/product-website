from django.test import TestCase
from django.urls import reverse

from ks_klimat_kh.tests.factories import create_product


class CatalogFilterTests(TestCase):
    def names(self, **params):
        response = self.client.get(reverse("catalog"), params)
        self.assertEqual(response.status_code, 200)
        return [product.name for product in response.context["conditioners"]]

    def test_malformed_numbers_are_ignored(self):
        create_product("Unit")
        for value in ("²", "٣", "9" * 5000, "-1", "1e3"):
            for name in ("area_min", "area_max", "warranty_min"):
                with self.subTest(name=name, value=value[:5]):
                    self.assertEqual(self.names(**{name: value}), ["Unit"])
            for name in ("area_min", "area_max", "page"):
                with self.subTest(api=name, value=value[:5]):
                    self.assertEqual(self.client.get(reverse("api_product_list"), {name: value}).status_code, 200)

    def test_search_matches_words_and_brand_in_any_order(self):
        create_product("Bora 12 inverter", brand="GREE")
        create_product("Bora 09 inverter", brand="GREE")
        create_product("Classic 12", brand="Osaka")
        self.assertEqual(self.names(query="12 gree"), ["Bora 12 inverter"])
        self.assertEqual(self.names(query="gree\x00 09"), ["Bora 09 inverter"])

    def test_price_sort_places_products_without_price_last(self):
        create_product("Cheap", prices=[("retail", "UAH", 100)])
        create_product("Dear", prices=[("retail", "UAH", 900)])
        create_product("Ask", prices=[("dealer", "UAH", 1)])
        self.assertEqual(self.names(sort="price_asc"), ["Cheap", "Dear", "Ask"])
        self.assertEqual(self.names(sort="price_desc"), ["Dear", "Cheap", "Ask"])

    def test_rating_sort_places_unrated_products_last(self):
        create_product("Unrated")
        create_product("Good", rating_avg="4.5", rating_count=2)
        create_product("Best", rating_avg="5.0", rating_count=1)
        self.assertEqual(self.names(sort="rating"), ["Best", "Good", "Unrated"])
