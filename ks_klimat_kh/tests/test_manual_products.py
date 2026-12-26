from django.test import TestCase

from catalog.models import CatalogProduct, Company


class ManualProductTests(TestCase):
    def test_products_get_their_own_keys(self):
        brand = Company.objects.create(name="GREE")
        first, second = (CatalogProduct.objects.create(brand=brand, name="Настінний GWH09") for _ in range(2))
        self.assertNotEqual(first.source_key, second.source_key)
        self.assertNotEqual(first.slug, second.slug)
        self.assertRegex(first.slug, r"^gree-gwh09-[0-9a-f]{10}$")
        self.assertEqual(first.model, "Настінний GWH09")
