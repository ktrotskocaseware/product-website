"""The price lists mix a few remotes, adapters, modules and dehumidifiers into
the air-conditioner tables, so the importer stored them as air conditioners.
The source rows name them explicitly, e.g. "Пульт подключается к сериям ZSX",
"Випаровувач конденсату", "Осушувачі повітря" or a capacity in litres per hour."""

from django.db import migrations

ACCESSORIES = {
    "C&H": ["CH-DIS23V1-B", "CH-DIS23V1-W"],
    "GREE": ["SXTD200LCJW/A-K"],
    "Mitsubishi Heavy": ["INAWMMHI001/000.", "RC-E5", "RC-EX3A", "RCH-E3", "RCN-TC-5AW-E2", "SC-BIKN2-E"],
    "Sinclair": ["SCMI-01.4", "SWM-03"],
}
DEHUMIDIFIERS = {
    "GREE": ["GDN24BE-K5EBA1A"],
    "Sinclair": ["CFO-16P", "CFO-18P", "CFO-20P"],
}


def reclassify(apps, schema_editor):
    CatalogProduct = apps.get_model("catalog", "CatalogProduct")
    for product_type, models in (("accessory", ACCESSORIES), ("other", DEHUMIDIFIERS)):
        for brand, names in models.items():
            # The area was derived from a number that is not a cooling power.
            CatalogProduct.objects.filter(brand__name=brand, name__in=names).update(
                product_type=product_type, recommended_area_m2=None
            )


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0027_conditionerorder_price_snapshot"),
    ]

    operations = [
        migrations.RunPython(reclassify, migrations.RunPython.noop),
    ]
