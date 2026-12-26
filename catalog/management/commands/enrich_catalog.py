from django.core.management.base import BaseCommand

from catalog.models import CatalogProduct
from catalog.product_specs import field_updates


class Command(BaseCommand):
    help = (
        "Fill empty product fields from the imported price-list specs and correct "
        "a recommended area that contradicts the power of the unit. Only shows the "
        "changes unless --apply is given. Safe to repeat after every import."
    )

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Save the changes.")

    def handle(self, *args, **options):
        changed = []
        fields = set()
        for product in CatalogProduct.objects.public().select_related("brand"):
            updates = field_updates(product)
            if not updates:
                continue
            for field, value in updates.items():
                if old := getattr(product, field):
                    self.stdout.write(f"{product.name}: {field} {old} -> {value}")
                setattr(product, field, value)
            fields.update(updates)
            changed.append(product)
        if options["apply"] and changed:
            CatalogProduct.objects.bulk_update(changed, sorted(fields), batch_size=200)
        verb = "Updated" if options["apply"] else "Would update"
        self.stdout.write(self.style.SUCCESS(f"{verb} products: {len(changed)}"))
