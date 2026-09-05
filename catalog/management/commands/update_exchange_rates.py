import json
from decimal import Decimal, InvalidOperation
from urllib import error, request

from django.core.management.base import BaseCommand, CommandError

from catalog.models import CatalogProductPrice, ExchangeRate

# Public, no-auth PrivatBank endpoint for cash exchange rates. No API key is
# required or stored. See https://api.privatbank.ua/#p24/exchange for the
# (unofficial but widely used) contract.
PRIVATBANK_CASH_RATES_URL = "https://api.privatbank.ua/p24api/pubinfo?json&exchange&coursid=5"

SUPPORTED_CURRENCIES = {CatalogProductPrice.CURRENCY_USD, CatalogProductPrice.CURRENCY_EUR}


class Command(BaseCommand):
    help = (
        "Fetch USD/EUR-to-UAH cash exchange rates from the public PrivatBank API "
        "and update the admin-managed ExchangeRate rows. Never invents a rate: "
        "on any network or parsing failure, existing rates are left untouched "
        "and the command exits with an error."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--field",
            choices=["buy", "sale"],
            default="sale",
            help=(
                "Which PrivatBank quote to store: 'sale' (the bank's selling rate, i.e. "
                "what it costs to buy the currency for UAH; default, the conservative "
                "customer-facing choice) or 'buy'."
            ),
        )
        parser.add_argument("--timeout", type=int, default=8, help="HTTP timeout in seconds.")

    def handle(self, *args, **options):
        try:
            rows = self._fetch(options["timeout"])
        except (error.URLError, TimeoutError) as exc:
            raise CommandError(f"Не вдалося звʼязатися з API ПриватБанку: {exc}") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise CommandError(f"ПриватБанк повернув некоректну відповідь: {exc}") from exc
        if not isinstance(rows, list):
            raise CommandError("ПриватБанк повернув відповідь у неочікуваному форматі.")

        field = options["field"]
        updated = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            currency = row.get("ccy")
            if currency not in SUPPORTED_CURRENCIES:
                continue
            try:
                rate = Decimal(str(row[field]))
            except (KeyError, InvalidOperation, TypeError):
                continue
            if rate <= 0:
                continue

            exchange_rate = ExchangeRate.objects.filter(currency=currency).first()
            if exchange_rate is None:
                continue
            exchange_rate.rate_to_uah = rate
            exchange_rate.save(update_fields=["rate_to_uah", "updated_at"])
            updated.append((currency, rate))

        if not updated:
            raise CommandError("Курс жодної підтримуваної валюти (USD/EUR) не знайдено у відповіді ПриватБанку.")

        for currency, rate in updated:
            self.stdout.write(self.style.SUCCESS(f"{currency}: {rate} UAH ({field})"))

    def _fetch(self, timeout):
        req = request.Request(PRIVATBANK_CASH_RATES_URL, headers={"Accept": "application/json"})
        with request.urlopen(req, timeout=timeout) as response:  # nosec B310
            body = response.read().decode("utf-8")
        return json.loads(body)
