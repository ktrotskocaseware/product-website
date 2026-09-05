"""A follow-up to migration 0020: while sourcing real product photos for
products still missing one, a web search on "CE50-24/E" (C&H) revealed it is
a central controller for up to 16 air conditioners, not an air conditioner
itself — and the original Excel row already says so directly in its
"capacity_cooling" column. A systematic scan of every product_type=
"air_conditioner" row for a long Cyrillic sentence in a spec field that
should hold a short numeric/code value found two more of the same kind.
All three are reclassified to "accessory" so they stop being treated as
air conditioners that are missing photos/specs they were never going to have."""

from django.db import migrations

CONTROLLER_SOURCE_KEYS = [
    "ch:ce50-24e:air_conditioner:638c2db58c949c7d",
    "ch:ce52-24fc:air_conditioner:2a8c2c9e1337fceb",
    "ch:me50-00egm:air_conditioner:d0a17e01a2edb043",
]


def reclassify(apps, schema_editor):
    CatalogProduct = apps.get_model("catalog", "CatalogProduct")
    CatalogProduct.objects.filter(
        source_key__in=CONTROLLER_SOURCE_KEYS,
        product_type="air_conditioner",
    ).update(product_type="accessory")


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0021_delete_zero_price_hidden_accessories"),
    ]

    operations = [
        migrations.RunPython(reclassify, noop_reverse),
    ]
