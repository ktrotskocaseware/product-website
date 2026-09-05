"""Fix a batch of catalog products mis-tagged as product_type="air_conditioner"
during the original Excel import, found by cross-referencing each product's
own raw import row (CatalogProductImportSource.raw_row_json) rather than by
guessing:

1. Products the importer itself already tagged specs["source_product_type"]
   == "vrf" are Mitsubishi City Multi commercial VRF components (indoor
   units, outdoor condensing units, branch boxes). They are real HVAC
   equipment, but a single "recommended area" does not apply to one
   component the way it does to a residential split system — VRF systems are
   sized per project from multiple components. Reclassifying them to
   "semi_industrial" (an existing public catalog type) removes the false
   "missing recommended area" audit error without inventing a number.

2. A small, individually verified list of rows are not air conditioners at
   all — their own specs/name say so directly (a limit switch, a wired
   controller, spare cosmetic inserts, a dehumidifier and drain
   accessories). These move to product_type="accessory", which is not part
   of CatalogProduct.PUBLIC_TYPES, so they stop appearing in the public
   catalog and its filters.

3. A handful of real split units have genuine cooling-capacity data (kW)
   already present in specs["capacity_cooling"] from the source spreadsheet,
   just never converted into recommended_area_m2. Backfilled here using the
   common HVAC sizing rule of ~10 m^2 of recommended area per 1 kW of
   nominal cooling capacity, applied only when recommended_area_m2 is still
   unset, and only to the specific rows verified to have a real numeric kW
   value (not a placeholder string).

Matched by source_key (stable across environments) rather than numeric id.
"""

from django.db import migrations

NON_AC_ACCESSORY_SOURCE_KEYS = [
    "ch:mk03:air_conditioner:c3abfeb2bce5d692",
    "ch:xk76:air_conditioner:d0f69268986773d8",
    "ch:rx4xp4xp7xp9xp10:air_conditioner:2de43e8783829e07",
    "ch:rx4xp4xp7xp9xp10:air_conditioner:95c4d2523fa89024",
    "sinclair:cfo-40p:air_conditioner:4b124cc161d24220",
    "sinclair:sp-45a:air_conditioner:6dc11f213a829291",
    "sinclair:sp-75uv:air_conditioner:761cb71676d4158f",
    "sinclair:spf-45n:air_conditioner:84691ee335027eca",
]

# source_key -> the capacity_cooling string already present in specs, kept
# here for review; the value itself is re-read from specs at migration time.
AREA_BACKFILL_SOURCE_KEYS = [
    "midea:midea-msop-09fn8-imsop-09fn8-o:air_conditioner:1f0e74719994bb48",
    "midea:midea-ag-07n8c2f-iag-07n8c2f-o:air_conditioner:e24d019ec8731edd",
    "osaka:osaka-stv-07hh:air_conditioner:ce33050b506882b9",
    "osaka:osaka-stv-07hh3:air_conditioner:8aa35e901547ce13",
    "osaka:osaka-stv-09hh:air_conditioner:f015f1a30f6ecdba",
    "osaka:osaka-stv-09hh3:air_conditioner:c465427ca4e2a2dc",
]

AREA_M2_PER_KW = 10


def _max_kw(raw_value):
    """Parse the highest number out of a cooling-capacity string like
    "0.95-3,0" or "0.91-2.51/0.08-1.0" (only the first "/"-segment is used;
    the source spreadsheet does not document what the second segment means).
    Returns None if nothing numeric can be parsed."""
    text = str(raw_value).split("/")[0].replace(",", ".")
    values = []
    for part in text.split("-"):
        part = part.strip()
        try:
            values.append(float(part))
        except ValueError:
            continue
    return max(values) if values else None


def reclassify(apps, schema_editor):
    CatalogProduct = apps.get_model("catalog", "CatalogProduct")

    vrf_components = CatalogProduct.objects.filter(product_type="air_conditioner")
    for product in vrf_components.iterator():
        if product.specs.get("source_product_type") == "vrf":
            product.product_type = "semi_industrial"
            product.save(update_fields=["product_type"])

    CatalogProduct.objects.filter(
        source_key__in=NON_AC_ACCESSORY_SOURCE_KEYS,
        product_type="air_conditioner",
    ).update(product_type="accessory")

    for product in CatalogProduct.objects.filter(
        source_key__in=AREA_BACKFILL_SOURCE_KEYS,
        recommended_area_m2__isnull=True,
    ):
        max_kw = _max_kw(product.specs.get("capacity_cooling", ""))
        if max_kw is None:
            continue
        product.recommended_area_m2 = round(max_kw * AREA_M2_PER_KW)
        product.save(update_fields=["recommended_area_m2"])


def noop_reverse(apps, schema_editor):
    # Not reversible: the original (wrong) product_type/recommended_area_m2
    # values are not recorded anywhere, so reversing would have to guess.
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0019_seed_exchange_rate_rows"),
    ]

    operations = [
        migrations.RunPython(reclassify, noop_reverse),
    ]
