"""Readable product descriptions for rows whose price list had none."""

import re

from catalog.product_specs import FORMS, cooling_power, heating_power, refrigerant, source_text, unit_form

MIN_READABLE_LENGTH = 80


def is_readable(text):
    """False for import leftovers: "Series: ...", a bare model name, a table
    heading, or the same heading twice."""
    text = " ".join(text.split())
    half = text[: len(text) // 2].strip()
    return len(text) >= MIN_READABLE_LENGTH and "Series:" not in text and text != f"{half} {half}"


def _kind(product):
    text = source_text(product)
    inverter = bool(re.search(r"інвертор|инвертор|inverter", text)) and not re.search(r"on/off", text)
    form = FORMS[unit_form(product)][1] if unit_form(product) else ""
    if product.specs.get("source_product_type") == "vrf":
        return "обладнання для VRF-системи кондиціонування"
    if product.product_type == product.TYPE_HEAT_PUMP:
        return "тепловий насос"
    if product.product_type == product.TYPE_MULTI_SPLIT:
        return "обладнання для мульти-спліт системи"
    words = ["інверторний" if inverter else "", form]
    if product.product_type == product.TYPE_SEMI_INDUSTRIAL:
        words.append("напівпромисловий")
    return " ".join(word for word in [*words, "кондиціонер"] if word)


def product_description(product):
    if is_readable(product.description):
        return product.description
    brand = product.brand.name
    name = product.name if product.name.lower().startswith(brand.lower()) else f"{brand} {product.name}"
    sentences = [f"{name} — {_kind(product)}."]
    cooling, heating = cooling_power(product), heating_power(product)
    if cooling:
        power = f"Потужність охолодження — {cooling}"
        sentences.append(f"{power}, обігріву — {heating}." if heating else f"{power}.")
    if product.recommended_area_m2:
        sentences.append(f"Рекомендована площа приміщення — до {product.recommended_area_m2} м².")
    if refrigerant(product):
        sentences.append(f"Холодоагент — {refrigerant(product)}.")
    return " ".join(sentences)
