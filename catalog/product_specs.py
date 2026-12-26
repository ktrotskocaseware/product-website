"""Customer-facing facts taken from the raw specs of the imported price lists.

Every supplier writes values differently and some rows are shifted by a column,
so a value is used only when it is unambiguous and physically plausible.
Everything else is left out: a missing fact is better than a wrong one."""

import re
from dataclasses import dataclass
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal

BTU_PER_KW = Decimal("3412.14")
M2_PER_KW = 10
# One room is never served by a larger unit, so no area is suggested above it.
MAX_KW_FOR_AREA = Decimal("20")

NUMBER = r"\d+(?:[.,]\d+)?"
NOMINAL_RE = re.compile(rf"^({NUMBER})(?:\s*\(.*\))?$")
RANGE_RE = re.compile(rf"^({NUMBER})\s*-\s*({NUMBER})$")
MIN_NOMINAL_MAX_RE = re.compile(rf"^({NUMBER})\s*-\s*({NUMBER})\s*-\s*({NUMBER})$")
DIMENSIONS_RE = re.compile(r"^(\d{3,4})\s*[xх×*]\s*(\d{3,4})\s*[xх×*]\s*(\d{3,4})(?!\d)", re.IGNORECASE)
REFRIGERANT_RE = re.compile(r"^R-?(32|290|410)A?$", re.IGNORECASE)
CONNECTIONS_RE = re.compile(r"^(\d) to (\d)$")
HYDRO_RE = re.compile(r"hydro|cylinder|atw|гідромодул")
ENERGY_CLASS_RE = re.compile(r"\(([AА]\+{0,3})\)")

# Nominal sizes that are written in the model names in thousands of BTU.
KBTU_SIZES = (7, 96)
# What the number in a model name means, for brands that use only one notation.
NAME_SIZE_UNITS = {"Midea": "kbtu", "Mitsubishi": "kw", "Mitsubishi Heavy": "kw"}

COUNTRY_NAMES = {
    "china": "Китай",
    "great britain": "Велика Британія",
    "japan": "Японія",
    "thailand": "Таїланд",
    "turkey": "Туреччина",
}

FORMS = {
    "cassette": (r"касет|кассет", "касетний"),
    "duct": (r"канальн", "канальний"),
    "floor_ceiling": (r"підлогово-стел|підвісн", "підлогово-стельовий"),
    "column": (r"колонн", "колонний"),
    "wall": (r"настінн", "настінний"),
    "mobile": (r"мобильн|мобільн", "мобільний"),
}


@dataclass(frozen=True)
class Power:
    """Kilowatts: a nominal value, a working range, or both."""

    nominal: Decimal | None = None
    low: Decimal | None = None
    high: Decimal | None = None

    def __str__(self):
        if self.nominal is not None:
            return f"{format_number(self.nominal)} кВт"
        return f"{format_number(self.low)}–{format_number(self.high)} кВт"


def format_number(value):
    return f"{value.quantize(Decimal('0.01'), ROUND_HALF_UP).normalize():f}".replace(".", ",")


def _decimal(text):
    return Decimal(text.replace(",", "."))


def parse_power(raw, minimum, maximum):
    # "7,1 / 7,8" is cooling / heating, "1.3-3.8/0.3-1.4" is power / consumption:
    # the part before the slash is always the value the column is named after.
    text = str(raw or "").split("/")[0].replace("кВт", "").strip()
    if match := NOMINAL_RE.match(text):
        power = Power(nominal=_decimal(match[1]))
    elif match := MIN_NOMINAL_MAX_RE.match(text):
        power = Power(*(_decimal(match[index]) for index in (2, 1, 3)))
    elif match := RANGE_RE.match(text):
        power = Power(low=_decimal(match[1]), high=_decimal(match[2]))
    else:
        return None
    values = [value for value in (power.low, power.nominal, power.high) if value is not None]
    if min(values) >= 500:  # Written in watts.
        power = Power(*(value and value / 1000 for value in (power.nominal, power.low, power.high)))
        values = [value / 1000 for value in values]
    if values != sorted(values) or not minimum <= values[-1] <= maximum:
        return None
    return power


def _name_sizes(product):
    """Every capacity in kW that the numbers in the model name can stand for:
    "24" is 24 thousand BTU, "71" is 7.1 kW and "50" can be either."""
    sizes = {}
    for text in re.findall(r"(?<!\d)\d{2,3}(?!\d)", re.sub(r"\(.*?\)", "", product.name)):
        number = int(text)
        if KBTU_SIZES[0] <= number <= KBTU_SIZES[1]:
            sizes[number * 1000 / BTU_PER_KW] = number * 1000
        if number >= 20:
            sizes[Decimal(number) / 10] = None
    return sizes


def _matching_size(product, power):
    """The size from the model name that agrees with the stated power."""
    # A range ends above the nominal power, but never far above it.
    value, low, high = (
        (power.nominal, Decimal("0.75"), Decimal("1.35"))
        if power.nominal
        else (power.high, Decimal("0.97"), Decimal("1.75"))
    )
    matching = {size for size in _name_sizes(product) if low <= value / size <= high}
    return min(matching, key=lambda size: abs(value - size)) if matching else None


def cooling_power(product):
    power = parse_power(product.specs.get("capacity_cooling"), Decimal("1"), Decimal("200"))
    # Heat pumps are named after their heating power.
    if power and product.product_type != product.TYPE_HEAT_PUMP and _name_sizes(product):
        return power if _matching_size(product, power) else None
    return power


def nominal_cooling_kw(product):
    """The nominal power, or the size from the name when only a range is known."""
    power = cooling_power(product)
    if power:
        return power.nominal or _matching_size(product, power)
    unit = NAME_SIZE_UNITS.get(product.brand.name)
    # VRF and water-heating units serve a whole building, not one room.
    if not unit or product.specs.get("source_product_type") == "vrf" or HYDRO_RE.search(source_text(product)):
        return None
    sizes = [size for size, btu in _name_sizes(product).items() if bool(btu) == (unit == "kbtu")]
    return sizes[0] if len(sizes) == 1 else None


def heating_power(product):
    cooling = cooling_power(product)
    heating = parse_power(product.specs.get("capacity_heating"), Decimal("1"), Decimal("250"))
    if not cooling or not heating:
        return None
    ratio = (heating.nominal or heating.high) / (cooling.nominal or cooling.high)
    return heating if Decimal("0.6") <= ratio <= 2 else None


def power_consumption(product):
    cooling = cooling_power(product)
    consumption = parse_power(product.specs.get("power_consumption_cooling"), Decimal("0.1"), Decimal("80"))
    if not cooling or not cooling.nominal or not consumption or not consumption.nominal:
        return None
    # Real units deliver 2 to 8 kW of cooling per consumed kW.
    return consumption if 2 <= cooling.nominal / consumption.nominal <= 8 else None


def refrigerant(product):
    match = REFRIGERANT_RE.match(str(product.specs.get("refrigerant", "")).strip())
    if not match:
        return ""
    return f"R{match[1]}A" if match[1] == "410" else f"R{match[1]}"


def dimensions(product, key):
    match = DIMENSIONS_RE.match(str(product.specs.get(key, "")).strip())
    return f"{match[1]}×{match[2]}×{match[3]} мм" if match else ""


def country(product):
    return COUNTRY_NAMES.get(str(product.specs.get("country", "")).strip().lower(), "")


def energy_class(product):
    """The cooling class, which "7,0(А++)/4.0(А+)" lists first. The price
    lists mix the Latin and the Cyrillic letter A."""
    match = ENERGY_CLASS_RE.search(str(product.specs.get("seer_scop", "")).split("/")[0])
    return match[1].replace("А", "A") if match else ""


def indoor_unit_count(product):
    match = CONNECTIONS_RE.match(str(product.specs.get("connection_count", "")).strip())
    return f"{match[1]}–{match[2]}" if match else ""


def source_text(product):
    return " ".join((product.series, product.short_description, product.description)).lower()


def unit_form(product):
    """The kind of indoor unit, only when the price list names exactly one."""
    text = source_text(product)
    found = [form for form, (pattern, _) in FORMS.items() if re.search(pattern, text)]
    return found[0] if len(found) == 1 else ""


def product_specs(product):
    """Known technical facts as (label, value) pairs."""
    rows = (
        ("Потужність охолодження", cooling_power(product)),
        ("Потужність обігріву", heating_power(product)),
        ("Споживання на охолодження", power_consumption(product)),
        ("Холодоагент", refrigerant(product)),
        ("Кількість внутрішніх блоків", indoor_unit_count(product)),
        ("Розміри внутрішнього блока", dimensions(product, "dimensions_inner")),
        ("Розміри зовнішнього блока", dimensions(product, "dimensions_outer")),
    )
    return [(label, str(value)) for label, value in rows if value]


def _round_area(kw):
    # Rounded down: "up to N m²" must not promise more than the unit can cool.
    return int((kw * M2_PER_KW / 5).quantize(Decimal(1), ROUND_FLOOR) * 5)


def field_updates(product):
    """Values for the empty model fields, and a corrected area when the stored
    one contradicts the power of the unit."""
    values = {}
    kw = nominal_cooling_kw(product)
    if kw and cooling_power(product) and not product.power_btu:
        size = _matching_size(product, Power(nominal=kw))
        class_btu = _name_sizes(product).get(size)
        values["power_btu"] = int(class_btu or (kw * BTU_PER_KW / 100).quantize(Decimal(1), ROUND_HALF_UP) * 100)
    if kw and kw <= MAX_KW_FOR_AREA and product.product_type != product.TYPE_HEAT_PUMP:
        area = product.recommended_area_m2
        if not area or not Decimal("0.6") <= kw * M2_PER_KW / area <= Decimal("1.6"):
            values["recommended_area_m2"] = _round_area(kw)
    if not product.energy_class and energy_class(product):
        values["energy_class"] = energy_class(product)
    if not product.country and country(product):
        values["country"] = country(product)
    return values
