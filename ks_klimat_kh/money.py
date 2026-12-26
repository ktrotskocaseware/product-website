from decimal import ROUND_HALF_UP, Decimal

NO_BREAK_SPACE = "\u00a0"


def format_uah(amount):
    """12345.60 -> "12 346 грн", with spaces that never wrap."""
    hryvnias = Decimal(amount).quantize(Decimal(1), ROUND_HALF_UP)
    return f"{hryvnias:,}".replace(",", NO_BREAK_SPACE) + f"{NO_BREAK_SPACE}грн"
