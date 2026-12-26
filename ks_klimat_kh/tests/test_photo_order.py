from django.test import TestCase
from django.urls import reverse

from catalog.models import CatalogProductImage
from ks_klimat_kh.tests.factories import create_product


class PhotoOrderTests(TestCase):
    def test_products_with_photos_come_first(self):
        create_product("A without photo")
        create_product("B main photo", main_image="b.png")
        gallery = create_product("C gallery photo")
        CatalogProductImage.objects.create(product=gallery, image="c.png")
        response = self.client.get(reverse("catalog"))
        names = [product.name for product in response.context["conditioners"]]
        self.assertEqual(names, ["B main photo", "C gallery photo", "A without photo"])
