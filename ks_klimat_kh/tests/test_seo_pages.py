from io import StringIO
from unittest.mock import patch

from django.contrib.sites.models import Site
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from catalog.models import CatalogProductImage
from company_info.models import CompanyInfo
from ks_klimat_kh.tests.factories import create_product
from ks_klimat_kh.views import server_error

NOINDEX = '<meta name="robots" content="noindex,follow">'


@override_settings(SITE_URL="https://shop.example")
class CatalogIndexingTests(TestCase):
    def setUp(self):
        self.product = create_product()
        self.brand = self.product.brand.name

    def assert_page(self, query, canonical, indexed=True):
        response = self.client.get(f"/catalog/{query}")
        self.assertContains(response, f'<link rel="canonical" href="https://shop.example/catalog/{canonical}">')
        (self.assertNotContains if indexed else self.assertContains)(response, NOINDEX)
        return response

    def test_advertising_tags_do_not_hide_the_catalog(self):
        self.assert_page("?utm_source=google&gclid=1", "")

    def test_brand_is_a_landing_page(self):
        response = self.assert_page(f"?company={self.brand}", "?company=Test+Brand")
        self.assertContains(response, f"<h1>Кондиціонери {self.brand} у Харкові</h1>")

    def test_filters_and_unknown_brands_are_not_indexed(self):
        self.assert_page("?sort=price_asc", "", indexed=False)
        self.assert_page("?company=Unknown", "", indexed=False)

    def test_pages_have_their_own_address(self):
        for index in range(15):
            create_product(brand=self.brand, name=f"Extra {index}")
        self.assert_page("?page=2", "?page=2")

    def test_sitemap_uses_the_configured_address(self):
        response = self.client.get("/sitemap.xml")
        self.assertContains(response, "<loc>https://shop.example/catalog/?company=Test+Brand</loc>")
        self.assertContains(response, f"<loc>https://shop.example/catalog/{self.product.slug}/</loc>")
        self.assertNotContains(response, "example.com")

    def test_unknown_facts_are_not_mentioned(self):
        self.product.recommended_area_m2 = None
        self.product.save()
        response = self.client.get(reverse("conditioner_detail", args=[self.product.slug]))
        self.assertNotContains(response, "None")
        self.assertNotContains(response, "ціна -")

    def test_metafiles_are_never_shown(self):
        self.product.main_image = "a.emf"
        self.product.save()
        self.assertIsNone(self.product.photo)
        CatalogProductImage.objects.create(product=self.product, image="b.jpg")
        product = type(self.product).objects.get(pk=self.product.pk)
        self.assertEqual([image.name for image in product.photos], ["b.jpg"])


class SharedPageTests(TestCase):
    def test_root_redirect_is_permanent(self):
        self.assertRedirects(self.client.get("/"), "/service/home/", status_code=301)

    def test_footer_without_contacts_has_no_placeholders(self):
        response = self.client.get(reverse("policy"))
        self.assertNotContains(response, "Default")
        self.assertNotContains(response, 'href=""')

    def test_footer_shows_contacts_on_every_page(self):
        CompanyInfo.objects.create(address="Харків", email="shop@example.com", phone="+380671234567")
        self.assertContains(self.client.get(reverse("account_login")), "mailto:shop@example.com")

    def test_account_pages_are_not_indexed(self):
        self.assertContains(self.client.get(reverse("account_login")), NOINDEX)

    def test_error_page_does_not_need_the_database(self):
        with patch("django.db.backends.utils.CursorWrapper.execute", side_effect=RuntimeError):
            response = server_error(None)
        self.assertEqual(response.status_code, 500)

    @override_settings(SITE_URL="https://shop.example", SITE_NAME="Shop")
    def test_site_record_follows_settings(self):
        call_command("configure_site", stdout=StringIO())
        site = Site.objects.get()
        self.assertEqual((site.domain, site.name), ("shop.example", "Shop"))
