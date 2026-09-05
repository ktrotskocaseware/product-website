"""Pure, testable catalog data-quality checks, used by the
`audit_catalog_data` management command. Kept separate from the command
itself so the rules can be unit-tested without touching stdout/CLI parsing.
"""

from catalog.models import CatalogProduct, CatalogProductPrice

ERROR = "error"
WARNING = "warning"


def audit_product(product):
    """Return a list of (severity, code, message) tuples describing data
    quality problems found on a single CatalogProduct instance. Assumes
    `prices` and `images` are already prefetched by the caller."""
    issues = []

    def error(code, message):
        issues.append((ERROR, code, message))

    def warning(code, message):
        issues.append((WARNING, code, message))

    if not product.name.strip():
        error("missing_name", "Відсутня назва товару.")
    if not product.slug:
        error("missing_slug", "Відсутній slug.")
    if not product.source_key:
        error("missing_source_key", "Відсутній source key.")
    if product.brand_id is None or not product.brand.name.strip():
        error("missing_brand", "Відсутній бренд.")
    if not product.product_type:
        error("missing_product_type", "Відсутній тип товару.")

    has_main_image = bool(product.main_image)
    has_gallery_image = bool(product.images.all())
    if not has_main_image and not has_gallery_image:
        error("missing_photo", "Немає жодного фото (ні основного, ні в галереї).")

    # A product that only exists to describe one part of a set/system (an
    # indoor unit, outdoor unit, or panel referenced by CatalogProductComponent,
    # hidden from the public catalog) is never sold on its own, so it never had
    # its own price row in the source spreadsheet. That is a deliberate catalog
    # structure, not missing data, so these are exempt from the price checks.
    is_internal_component = not product.is_indexable and product.used_in_sets.exists()

    current_prices = [price for price in product.prices.all() if price.is_current]
    if not current_prices:
        if not is_internal_component:
            error("missing_price", "Немає жодної актуальної ціни.")
    else:
        for price in current_prices:
            if not price.currency:
                error(
                    "price_missing_currency",
                    f"Ціна {price.amount} ({price.price_type}) без вказаної валюти.",
                )
            if price.amount is None or price.amount <= 0:
                error(
                    "price_not_positive",
                    f"Ціна <= 0: {price.amount} {price.currency} ({price.price_type}).",
                )
            if price.currency and price.currency != CatalogProductPrice.CURRENCY_UAH and price.amount_in_uah() is None:
                warning(
                    "price_missing_exchange_rate",
                    f"Ціна у {price.currency}, але курс обміну на UAH ще не налаштований в адмінці.",
                )

    if product.is_in_stock and not current_prices and not is_internal_component:
        error("in_stock_without_price", "Товар позначено «в наявності», але ціни немає.")

    # VRF components (Mitsubishi City Multi indoor/outdoor/branch-box units,
    # tagged by the importer itself as specs.source_product_type == "vrf")
    # are building blocks of a custom-engineered commercial system: a single
    # "recommended area" does not apply to one component the way it does to
    # a residential split, so they are exempt from this check rather than
    # given a fabricated number.
    is_vrf_component = product.specs.get("source_product_type") == "vrf"
    if product.product_type in CatalogProduct.PUBLIC_TYPES and not product.recommended_area_m2 and not is_vrf_component:
        error("missing_area", "Відсутня рекомендована площа для цього типу товару.")

    if not product.short_description.strip():
        warning("missing_short_description", "Відсутній короткий опис.")
    if not product.warranty_months:
        warning("missing_warranty", "Відсутня гарантія (0 місяців).")
    if not product.specs:
        warning("missing_specs", "Відсутні ключові характеристики (specs).")

    return issues
