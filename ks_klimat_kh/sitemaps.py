from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from catalog.models import CatalogProduct, Company


@dataclass
class ConfiguredSite:
    domain: str


class SiteSitemap(Sitemap):
    """Uses SITE_URL, so that the addresses match the canonical ones."""

    def get_urls(self, page=1, site=None, protocol=None):
        site_url = urlsplit(settings.SITE_URL)
        if site_url.netloc:
            site = ConfiguredSite(site_url.netloc)
            protocol = site_url.scheme
        return super().get_urls(page=page, site=site, protocol=protocol)


class StaticViewSitemap(SiteSitemap):
    priority = 0.8
    changefreq = "weekly"

    def items(self):
        return ["home", "service", "catalog"]

    def location(self, item):
        return reverse(item)


class BrandSitemap(SiteSitemap):
    changefreq = "weekly"
    priority = 0.7

    def items(self):
        return Company.objects.with_public_products().order_by("name")

    def location(self, item):
        return f"{reverse('catalog')}?{urlencode({'company': item.name})}"


class CatalogProductSitemap(SiteSitemap):
    changefreq = "weekly"
    priority = 0.7

    def items(self):
        return CatalogProduct.objects.public().select_related("brand").order_by("id")

    def location(self, item):
        return reverse("conditioner_detail", kwargs={"slug": item.slug})

    def lastmod(self, item):
        return item.updated_at


sitemaps = {
    "static": StaticViewSitemap,
    "brands": BrandSitemap,
    "conditioners": CatalogProductSitemap,
}
