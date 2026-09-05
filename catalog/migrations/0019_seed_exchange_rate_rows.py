from django.db import migrations


def seed_exchange_rate_rows(apps, schema_editor):
    """Create placeholder USD/EUR rows so an admin sees exactly where to enter
    the real rate, instead of having to know to add rows manually. The rate
    itself is left null (never a guessed number) until an admin sets it."""
    ExchangeRate = apps.get_model("catalog", "ExchangeRate")
    for currency in ("USD", "EUR"):
        ExchangeRate.objects.get_or_create(currency=currency)


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0018_exchangerate"),
    ]

    operations = [
        migrations.RunPython(seed_exchange_rate_rows, noop_reverse),
    ]
