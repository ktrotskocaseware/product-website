import json

from django.core.management.base import BaseCommand, CommandError

from catalog.data_quality import ERROR, WARNING, audit_product
from catalog.models import CatalogProduct


class Command(BaseCommand):
    help = "Audit catalog product data quality: missing or invalid fields per product."

    def add_arguments(self, parser):
        parser.add_argument(
            "--warnings",
            action="store_true",
            help="Also include warning-level issues (missing description, warranty, specs).",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            help="Print a machine-readable JSON report instead of plain text.",
        )
        parser.add_argument(
            "--strict",
            action="store_true",
            help="Exit with a non-zero status when any error-level issue is found (for CI).",
        )

    def handle(self, *args, **options):
        show_warnings = options["warnings"]

        products = CatalogProduct.objects.select_related("brand").prefetch_related("prices", "images").order_by("id")

        report = []
        total_errors = 0
        total_warnings = 0
        for product in products:
            issues = audit_product(product)
            errors = [(code, message) for severity, code, message in issues if severity == ERROR]
            warnings = [(code, message) for severity, code, message in issues if severity == WARNING]
            total_errors += len(errors)
            total_warnings += len(warnings)
            if errors or (show_warnings and warnings):
                report.append(
                    {
                        "id": product.id,
                        "name": product.name or "(без назви)",
                        "slug": product.slug or "",
                        "errors": [{"code": code, "message": message} for code, message in errors],
                        "warnings": (
                            [{"code": code, "message": message} for code, message in warnings] if show_warnings else []
                        ),
                    }
                )

        if options["json"]:
            self.stdout.write(
                json.dumps(
                    {"products": report, "total_errors": total_errors, "total_warnings": total_warnings},
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            self._write_text_report(report, total_errors, total_warnings)

        if options["strict"] and total_errors:
            raise CommandError(f"Знайдено {total_errors} помилок якості даних каталогу.")

    def _write_text_report(self, report, total_errors, total_warnings):
        if not report:
            self.stdout.write(self.style.SUCCESS("Проблем не знайдено."))
        for item in report:
            self.stdout.write(f"#{item['id']} {item['name']} ({item['slug'] or 'без slug'})")
            for issue in item["errors"]:
                self.stdout.write(self.style.ERROR(f"  [ERROR] {issue['message']}"))
            for issue in item["warnings"]:
                self.stdout.write(self.style.WARNING(f"  [WARN] {issue['message']}"))
        self.stdout.write("")
        self.stdout.write(f"Помилок: {total_errors}. Попереджень: {total_warnings}.")
