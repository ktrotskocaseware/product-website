"""Fill the new price_uah column for existing products. Mirrors
CatalogProduct.primary_offer as of this migration: only current retail/set/block
prices, UAH before USD before EUR, converted with the stored exchange rate."""

from decimal import Decimal

from django.db import migrations

CURRENCIES = ("UAH", "USD", "EUR")
PUBLIC_TYPES = ("retail", "set", "block")


def fill_price_uah(apps, schema_editor):
    CatalogProduct = apps.get_model("catalog", "CatalogProduct")
    CatalogProductPrice = apps.get_model("catalog", "CatalogProductPrice")
    ExchangeRate = apps.get_model("catalog", "ExchangeRate")

    rates = dict(ExchangeRate.objects.exclude(rate_to_uah=None).values_list("currency", "rate_to_uah"))
    rates["UAH"] = Decimal("1")
    best = {}
    prices = CatalogProductPrice.objects.filter(
        is_current=True, amount__gt=0, price_type__in=PUBLIC_TYPES, currency__in=CURRENCIES
    )
    for product_id, currency, price_type, amount in prices.values_list("product_id", "currency", "price_type", "amount"):
        rank = (CURRENCIES.index(currency), PUBLIC_TYPES.index(price_type))
        if product_id not in best or rank < best[product_id][0]:
            best[product_id] = (rank, currency, amount)

    products = [
        CatalogProduct(id=product_id, price_uah=(amount * rates[currency]).quantize(Decimal("0.01")))
        for product_id, (_, currency, amount) in best.items()
        if currency in rates
    ]
    CatalogProduct.objects.bulk_update(products, ["price_uah"], batch_size=500)


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0025_catalogproduct_price_uah"),
    ]

    operations = [
        migrations.RunPython(fill_price_uah, migrations.RunPython.noop),
    ]
