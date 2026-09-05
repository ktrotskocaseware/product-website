"""Enrich the technical specs of a product we already sell
(CH-IDH100PRK2/CH-IU100RM2, source_key below) using the manufacturer's own
spec sheet as published by an authorized Cooper&Hunter dealer for this exact
SKU. Only fields that were empty in our own Excel import are filled in
(power_btu, energy_class, and extra dimensions/weight/noise/piping specs);
name, model, price, and every field our own source already had a value for
are left untouched. This does not add any new product."""

from django.db import migrations

SOURCE_KEY = "ch:ch-idh100prk2ch-iu100rm2:air_conditioner:79563c558508aa5e"

EXTRA_SPECS = {
    "seer": "3.5",
    "scop": "6.4",
    "power_supply": "380~415/3/50",
    "compressor_type": "інверторний",
    "dimensions_indoor_mm": "1340x260x697",
    "weight_indoor_kg": "43",
    "noise_indoor_db": "46/44/42/40",
    "dimensions_outdoor_mm": "1020x820x427",
    "weight_outdoor_kg": "75",
    "noise_outdoor_db": "57",
    "pipe_diameter_liquid": '9.53 mm (3/8")',
    "pipe_diameter_gas": '15.88 mm (5/8")',
    "max_pipe_length_m": "75",
    "max_height_difference_m": "30",
}


def enrich(apps, schema_editor):
    CatalogProduct = apps.get_model("catalog", "CatalogProduct")
    product = CatalogProduct.objects.filter(source_key=SOURCE_KEY).first()
    if product is None:
        return

    if not product.power_btu:
        product.power_btu = 36000
    if not product.energy_class:
        product.energy_class = "A++"

    specs = dict(product.specs or {})
    for key, value in EXTRA_SPECS.items():
        specs.setdefault(key, value)
    product.specs = specs

    product.save(update_fields=["power_btu", "energy_class", "specs"])


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0023_alter_catalogproductcomponent_role"),
    ]

    operations = [
        migrations.RunPython(enrich, noop_reverse),
    ]
