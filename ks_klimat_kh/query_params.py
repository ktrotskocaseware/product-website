"""Defensive parsing of values taken from a public query string."""

MAX_INT_DIGITS = 9
MAX_TEXT_LENGTH = 200


def parse_positive_int(value):
    """Return the value as an int, or None when it is not a plain ASCII number
    of a sane size. str.isdigit() alone accepts characters such as "²" that
    int() rejects, and an over-long number overflows the database column."""
    if not value or not value.isascii() or not value.isdigit() or len(value) > MAX_INT_DIGITS:
        return None
    return int(value)


def clean_text(value):
    """Trim a text parameter. PostgreSQL rejects NUL bytes with an error."""
    return (value or "").replace("\x00", "").strip()[:MAX_TEXT_LENGTH]
