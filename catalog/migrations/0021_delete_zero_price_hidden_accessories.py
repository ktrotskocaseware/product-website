"""Delete a batch of hidden (is_indexable=False) Mitsubishi "accessory"
records whose price in the original Excel is literally 0 (not missing —
present and zero) and which are not referenced by any
CatalogProductComponent, so nothing else in the catalog links to them.
Verified individually before this migration was written; matched by
source_key so it stays meaningful if this data is re-imported elsewhere."""

from django.db import migrations

ZERO_PRICE_ACCESSORY_SOURCE_KEYS = [
    "mitsubishi:cmy-er200vbk:accessory:9338071974627299",
    "mitsubishi:cmy-q100vbk:accessory:6985053d96de0ab1",
    "mitsubishi:cmy-r200xlvbk:accessory:f7b708a5733ca869",
    "mitsubishi:cmy-y102l-g2:accessory:cf9c6847b3b339cb",
    "mitsubishi:cmy-y102s-g2:accessory:b1a388c52695e4df",
    "mitsubishi:cmy-y202-g2:accessory:d157212f9331e310",
    "mitsubishi:cmy-y302-g2:accessory:d7154d86ed973492",
    "mitsubishi:mac-001mf-e:accessory:9997b08023c7c33b",
    "mitsubishi:mac-061ra-e:accessory:d2aa831fbc57d16f",
    "mitsubishi:mac-062ra-e:accessory:512b7d932f2e467d",
    "mitsubishi:mac-1200rc-e:accessory:a700fe0fafd6e2da",
    "mitsubishi:mac-1300ft:accessory:ac692e7449c10d0d",
    "mitsubishi:mac-3003cf:accessory:240e5761873cafcb",
    "mitsubishi:mac-305ft-e:accessory:cdeb7ab6e09de327",
    "mitsubishi:mac-408ft-e:accessory:ab0eccf622745515",
    "mitsubishi:mac-415ft-e:accessory:f24d4375df9401a7",
    "mitsubishi:mac-417ft-e:accessory:1874a68a64c66874",
    "mitsubishi:p-133due-e:accessory:352c92d81b4d9d9d",
    "mitsubishi:pac-493pi:accessory:6fd850de5a9c512e",
    "mitsubishi:pac-ak52yp-e:accessory:174c37a9fd03a0c8",
    "mitsubishi:pac-drp10dp-e2:accessory:0867cfa14b15cb2b",
    "mitsubishi:pac-se90dm-e:accessory:b5094eee230c1d01",
    "mitsubishi:pac-sg04as-e:accessory:1f88f2565b599fee",
    "mitsubishi:pac-sg86ag-e:accessory:6f902e94d3bcac93",
    "mitsubishi:pac-sh52hr-e:accessory:327c940e9a8a6799",
    "mitsubishi:pac-sh75dm-e:accessory:c0fe054bfdf70fa5",
    "mitsubishi:pac-sk17le-e:accessory:c8a600cca01a6973",
    "mitsubishi:pac-sk22sg-e:accessory:a4fd3dbbf6a0a059",
    "mitsubishi:pac-sv01pw-e:accessory:ca84f8a748159836",
    "mitsubishi:par-sa9fa-e:accessory:5698af0fcfd1a539",
    "mitsubishi:pz-100rf-e:accessory:7f007f1f8c352a44",
    "mitsubishi:pz-100rfh-e:accessory:67dbabe505932ffd",
    "mitsubishi:pz-100rfp3-e:accessory:a1ce2fe0139ff14c",
    "mitsubishi:pz-15rf-e:accessory:b242e0660ce105d2",
    "mitsubishi:pz-15rfh-e:accessory:7213a640cad767ca",
    "mitsubishi:pz-15rfp3-e:accessory:2fdb0da4c8393dc4",
    "mitsubishi:pz-25rf-e:accessory:9698034c66b6db71",
    "mitsubishi:pz-25rfh-e:accessory:afbfe5ea68b7c950",
    "mitsubishi:pz-25rfp3-e:accessory:a1ae931df602e818",
    "mitsubishi:pz-35rf-e:accessory:50042c69380ac618",
    "mitsubishi:pz-35rfh-e:accessory:55d2a24ab1add31c",
    "mitsubishi:pz-35rfp3-e:accessory:ca376ebf7981e347",
    "mitsubishi:pz-50rf-e:accessory:0f0f690d89e540c8",
    "mitsubishi:pz-50rfh-e:accessory:6f0324ee36d2fe47",
    "mitsubishi:pz-50rfp3-e:accessory:95848154b3deeb5d",
    "mitsubishi:pz-65rf-e:accessory:a4e412e8bea13fdd",
    "mitsubishi:pz-65rfh-e:accessory:66f9ddca09d7ec1f",
    "mitsubishi:pz-65rfp3-e:accessory:78ee68f2e43c3f08",
    "mitsubishi:pz-70csd-e:accessory:9bf9e45789be319a",
    "mitsubishi:pz-80rf-e:accessory:d99ca0ad988d4266",
    "mitsubishi:pz-80rfh-e:accessory:4d35ef696b0e5303",
    "mitsubishi:pz-80rfp3-e:accessory:0f045df42ef90d3b",
    "mitsubishi:slp-2alw:accessory:7e207ed069b2f0c1",
]


def delete_zero_price_accessories(apps, schema_editor):
    CatalogProduct = apps.get_model("catalog", "CatalogProduct")
    CatalogProductComponent = apps.get_model("catalog", "CatalogProductComponent")

    candidates = CatalogProduct.objects.filter(source_key__in=ZERO_PRICE_ACCESSORY_SOURCE_KEYS)
    # Safety net: never delete a row that is (by now) referenced by a set,
    # even though none were at the time this migration was written.
    referenced_ids = set(
        CatalogProductComponent.objects.filter(component_product__in=candidates).values_list(
            "component_product_id", flat=True
        )
    )
    candidates.exclude(id__in=referenced_ids).delete()


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0020_reclassify_misclassified_air_conditioners"),
    ]

    operations = [
        migrations.RunPython(delete_zero_price_accessories, noop_reverse),
    ]
