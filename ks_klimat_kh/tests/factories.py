from catalog.models import CatalogProduct, CatalogProductPrice, Company


def create_product(name="Test AC", *, brand="Test Brand", prices=(), **overrides):
    """Create a public catalog product. `prices` is an iterable of
    (price_type, currency, amount) tuples."""
    company, _ = Company.objects.get_or_create(name=brand)
    slug = name.lower().replace(" ", "-")
    fields = {
        "brand": company,
        "name": name,
        "model": name,
        "slug": slug,
        "source_key": f"test-{slug}",
        "product_type": CatalogProduct.TYPE_AIR_CONDITIONER,
        **overrides,
    }
    product = CatalogProduct.objects.create(**fields)
    for price_type, currency, amount in prices:
        CatalogProductPrice.objects.create(product=product, price_type=price_type, currency=currency, amount=amount)
    return CatalogProduct.objects.get(pk=product.pk)


def unsaved_product(name, brand="GREE", **fields):
    return CatalogProduct(brand=Company(name=brand), name=name, **fields)
