"""Keeps the denormalized CatalogProduct.price_uah in step with its sources."""

from catalog.models import CatalogProduct

BATCH_SIZE = 500


def refresh_price_uah(queryset=None):
    """Recalculate price_uah for the given products (all by default) and return
    how many rows changed. Uses bulk_update, so updated_at, which feeds the
    sitemap's lastmod, does not move on every exchange-rate change."""
    if queryset is None:
        queryset = CatalogProduct.objects.all()
    changed = []
    for product in queryset.prefetch_related("prices"):
        price_uah = product.primary_price_uah
        if product.price_uah != price_uah:
            product.price_uah = price_uah
            changed.append(product)
    CatalogProduct.objects.bulk_update(changed, ["price_uah"], batch_size=BATCH_SIZE)
    return len(changed)
