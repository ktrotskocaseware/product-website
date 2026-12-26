from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from catalog.descriptions import is_readable, product_description
from ks_klimat_kh.tests.factories import create_product, unsaved_product


class DescriptionTests(SimpleTestCase):
    def test_import_leftovers_are_replaced(self):
        for text in ("C&H CH-S18FTXD2-WP. Series: " + "DAYTONA " * 10, "SIH-24BITС (шампань)"):
            self.assertFalse(is_readable(text))
        self.assertFalse(is_readable("Підлогово-стельові інверторні спліт-системи, R32 " * 2))

    def test_text_uses_only_known_facts(self):
        product = unsaved_product(
            "MCD-24",
            brand="Midea",
            product_type="semi_industrial",
            series="Касетного типу",
            recommended_area_m2=70,
            specs={"capacity_cooling": "7.0", "capacity_heating": "7.7", "refrigerant": "R410a"},
        )
        self.assertEqual(
            product_description(product),
            "Midea MCD-24 — касетний напівпромисловий кондиціонер. Потужність охолодження — 7 кВт, "
            "обігріву — 7,7 кВт. Рекомендована площа приміщення — до 70 м². Холодоагент — R410A.",
        )
        self.assertEqual(product_description(unsaved_product("X")), "GREE X — кондиціонер.")

    def test_written_description_is_kept(self):
        text = "Антибактеріальне покриття вентилятора, мінімальний рівень шуму та функція самоочищення блока."
        self.assertEqual(product_description(unsaved_product("X", description=text)), text)


class ProductPageTests(TestCase):
    def test_product_page_shows_known_specs_and_no_dashes(self):
        product = create_product("GWH09", specs={"capacity_cooling": "2.7", "refrigerant": "R32"})
        response = self.client.get(reverse("conditioner_detail", args=[product.slug]))
        self.assertContains(response, "<dt>Потужність охолодження</dt><dd>2,7 кВт</dd>")
        self.assertNotContains(response, "<dd>-</dd>")
