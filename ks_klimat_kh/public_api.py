from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from catalog.models import CatalogProduct

MAX_PAGE_SIZE = 24
PUBLIC_PRODUCT_TYPES = set(CatalogProduct.PUBLIC_TYPES)


def _parse_positive_int(value):
    if not value or not value.isdigit():
        return None
    return int(value)


def _product_payload(product):
    path = f"/catalog/{product.slug}/"
    base_url = getattr(settings, "SITE_URL", "").rstrip("/")
    return {
        "id": product.id,
        "name": product.name,
        "slug": product.slug,
        "brand": product.brand.name,
        "product_type": product.product_type,
        "recommended_area_m2": product.recommended_area_m2,
        "is_in_stock": product.is_in_stock,
        "price": str(product.primary_price) if product.primary_price is not None else None,
        "currency": product.primary_currency or None,
        "price_uah": str(product.primary_price_uah) if product.primary_price_uah is not None else None,
        "url": f"{base_url}{path}" if base_url else path,
    }


@require_GET
def product_list(request):
    """Public, read-only catalogue contract for a separately deployed frontend."""
    products = CatalogProduct.objects.public().select_related("brand").prefetch_related("prices")
    product_type = request.GET.get("type", "")
    if product_type in PUBLIC_PRODUCT_TYPES:
        products = products.filter(product_type=product_type)

    stock = request.GET.get("stock", "")
    if stock == "in_stock":
        products = products.filter(is_in_stock=True)
    elif stock == "out_of_stock":
        products = products.filter(is_in_stock=False)

    area_min = _parse_positive_int(request.GET.get("area_min"))
    area_max = _parse_positive_int(request.GET.get("area_max"))
    if area_min is not None:
        products = products.filter(recommended_area_m2__gte=area_min)
    if area_max is not None:
        products = products.filter(recommended_area_m2__lte=area_max)

    page = _parse_positive_int(request.GET.get("page")) or 1
    page = min(page, 10_000)
    offset = (page - 1) * MAX_PAGE_SIZE
    total = products.count()
    rows = list(products.order_by("name")[offset : offset + MAX_PAGE_SIZE])
    return JsonResponse(
        {
            "data": [_product_payload(product) for product in rows],
            "meta": {
                "page": page,
                "page_size": MAX_PAGE_SIZE,
                "total": total,
                "has_next": offset + len(rows) < total,
            },
        }
    )


@require_GET
def product_detail(request, slug):
    product = (
        CatalogProduct.objects.public()
        .select_related("brand")
        .prefetch_related("prices", "colors")
        .filter(slug=slug)
        .first()
    )
    if product is None:
        return JsonResponse({"detail": "Not found."}, status=404)
    payload = _product_payload(product)
    payload.update(
        {
            "short_description": product.short_description,
            "description": product.description,
            "warranty_months": product.warranty_months,
            "country": product.country,
            "energy_class": product.energy_class,
            "colors": [color.name for color in product.colors.all()],
        }
    )
    return JsonResponse({"data": payload})
