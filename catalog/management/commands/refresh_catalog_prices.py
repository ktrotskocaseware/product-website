from django.core.management.base import BaseCommand

from catalog.pricing import refresh_price_uah


class Command(BaseCommand):
    help = "Recalculate the stored UAH price of every catalog product, e.g. after a bulk price import."

    def handle(self, *args, **options):
        changed = refresh_price_uah()
        self.stdout.write(self.style.SUCCESS(f"Catalog prices refreshed: {changed} changed"))
