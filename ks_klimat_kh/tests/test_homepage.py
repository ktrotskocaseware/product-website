from django.test import TestCase
from django.urls import reverse


class HomepageCatalogCtaTests(TestCase):
    def test_homepage_offers_a_second_cta_to_the_catalog(self):
        response = self.client.get(reverse("home"))

        self.assertContains(response, "Підібрати кондиціонер")
        self.assertContains(response, reverse("catalog"))
        # The original cleaning CTA must still be present and unchanged.
        self.assertContains(response, "Замовити послугу")
