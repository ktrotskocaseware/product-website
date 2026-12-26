import json

from django.conf import settings
from django.db.models import Avg, Count
from django.templatetags.static import static

from catalog.descriptions import product_description


def safe_json_ld(data):
    return (
        json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003C")
        .replace(">", "\\u003E")
        .replace("&", "\\u0026")
    )


def absolute_url(request, path):
    if not path:
        return ""
    if path.startswith(("http://", "https://")):
        return path

    site_url = getattr(settings, "SITE_URL", "").rstrip("/")
    if not site_url:
        host = request.get_host()
        # Cloudflare Quick Tunnels terminate TLS before forwarding to Django.
        # Their public address is always HTTPS even though Django receives HTTP.
        scheme = "https" if host.endswith(".trycloudflare.com") else request.scheme
        site_url = f"{scheme}://{host}"
    return f"{site_url}{path}"


def local_business_schema(request, contacts=None):
    same_as = []
    if contacts:
        same_as = [url for url in [contacts.instagram_link, contacts.telegram_link, contacts.viber_link] if url]

    data = {
        "@context": "https://schema.org",
        "@type": "LocalBusiness",
        "name": getattr(settings, "SITE_NAME", "KS KLIMAT KH"),
        "url": absolute_url(request, "/"),
        "image": absolute_url(request, static("img/og.jpg")),
        "areaServed": {
            "@type": "City",
            "name": "Харків",
        },
        "priceRange": "₴₴",
    }

    if contacts:
        if contacts.phone:
            data["telephone"] = contacts.phone
        if contacts.email:
            data["email"] = contacts.email
        if contacts.address:
            data["address"] = {
                "@type": "PostalAddress",
                "streetAddress": contacts.address,
                "addressLocality": "Харків",
                "addressCountry": "UA",
            }
    if same_as:
        data["sameAs"] = same_as

    return safe_json_ld(data)


def product_schema(request, conditioner, reviews):
    photo = conditioner.photo
    # Merchant listings are compared in the currency that customers pay in.
    price, currency = conditioner.primary_price_uah, "UAH"
    if price is None:
        price, currency = conditioner.primary_price, conditioner.primary_currency
    data = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": conditioner.name,
        "url": absolute_url(request, request.path),
        "sku": conditioner.model or conditioner.slug,
        "model": conditioner.model,
        "description": product_description(conditioner),
        "brand": {
            "@type": "Brand",
            "name": conditioner.brand.name,
        },
    }
    if photo:
        data["image"] = absolute_url(request, photo.url)
    if price is not None and currency:
        data["offers"] = {
            "@type": "Offer",
            "url": absolute_url(request, request.path),
            "priceCurrency": currency,
            "price": f"{price:.2f}",
            "availability": (
                "https://schema.org/InStock" if conditioner.is_in_stock else "https://schema.org/OutOfStock"
            ),
        }

    rating = (
        reviews.exclude(rating__isnull=True).filter(is_superseded=False).aggregate(avg=Avg("rating"), count=Count("id"))
    )
    if rating["count"]:
        data["aggregateRating"] = {
            "@type": "AggregateRating",
            "ratingValue": round(float(rating["avg"]), 1),
            "reviewCount": rating["count"],
        }

    return safe_json_ld(data)


def breadcrumb_schema(request, items):
    return safe_json_ld(
        {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": position,
                    "name": name,
                    "item": absolute_url(request, path),
                }
                for position, (name, path) in enumerate(items, start=1)
            ],
        }
    )
