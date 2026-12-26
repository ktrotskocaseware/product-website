from decimal import ROUND_HALF_UP, Decimal

NO_BREAK_SPACE = "\u00a0"


def format_uah(amount):
    """12345.60 -> "12 346 грн", with spaces that never wrap."""
    hryvnias = Decimal(amount).quantize(Decimal(1), ROUND_HALF_UP)
    return f"{hryvnias:,}".replace(",", NO_BREAK_SPACE) + f"{NO_BREAK_SPACE}грн"


def format_price(product):
    """The customer price as text: "≈ 18 000 грн (450 USD)"."""
    if product.primary_price is None:
        return "Ціну уточнюйте"
    original = f"{product.primary_price.normalize():f} {product.primary_currency}"
    if product.primary_price_uah is None:
        return original
    uah = format_uah(product.primary_price_uah)
    return f"≈ {uah} ({original})" if product.primary_price_is_foreign else uah
