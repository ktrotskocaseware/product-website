import re

from django.core.exceptions import ValidationError

PHONE_SEPARATORS_RE = re.compile(r"[\s().\-\u2010-\u2015]")
PHONE_RE = re.compile(r"^\+?[0-9]{9,15}$")
PHONE_ERROR = "Вкажіть номер телефону у форматі +380 XX XXX XX XX."


def validate_phone(value):
    """Accept the usual ways of writing a phone number and return it in the
    international form (+380XXXXXXXXX for Ukrainian numbers)."""
    phone = PHONE_SEPARATORS_RE.sub("", value or "")
    if not PHONE_RE.match(phone):
        raise ValidationError(PHONE_ERROR, code="invalid_phone")
    if phone.startswith("+"):
        digits = phone[1:]
    elif phone.startswith("0") and len(phone) == 10:
        digits = f"38{phone}"
    elif phone.startswith("80") and len(phone) == 11:
        digits = f"3{phone}"
    elif phone.startswith("380"):
        digits = phone
    else:
        raise ValidationError(PHONE_ERROR, code="invalid_phone")
    if digits.startswith("0") or (digits.startswith("380") and len(digits) != 12):
        raise ValidationError(PHONE_ERROR, code="invalid_phone")
    return f"+{digits}"
