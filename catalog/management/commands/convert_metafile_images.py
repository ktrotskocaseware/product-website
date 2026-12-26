from io import BytesIO
from pathlib import PurePosixPath

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from PIL import Image

from catalog.models import UNSUPPORTED_IMAGE_EXTENSIONS, CatalogProduct, CatalogProductImage

MIN_WIDTH = 600
MAX_DPI = 600


def convert_to_webp(source):
    """Render a Windows metafile. It is a vector format, so a small nominal
    size can be rendered at a higher resolution."""
    image = Image.open(source)
    base_dpi = image.info.get("dpi", 72)
    base_dpi = max(base_dpi) if isinstance(base_dpi, tuple) else base_dpi
    dpi = min(MAX_DPI, round(base_dpi * max(1, MIN_WIDTH / image.width)))
    image.load(dpi=dpi)
    buffer = BytesIO()
    image.convert("RGB").save(buffer, "WEBP", quality=85)
    return buffer.getvalue()


class Command(BaseCommand):
    help = "Convert EMF/WMF product photos, which browsers cannot show, to WebP. Works on Windows only."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        converted = {}
        for model, field_name in ((CatalogProduct, "main_image"), (CatalogProductImage, "image")):
            condition = Q()
            for extension in UNSUPPORTED_IMAGE_EXTENSIONS:
                condition |= Q(**{f"{field_name}__iendswith": extension})
            for instance in model.objects.filter(condition):
                field = getattr(instance, field_name)
                old_name = field.name
                if options["dry_run"]:
                    self.stdout.write(old_name)
                    continue
                if old_name not in converted:
                    try:
                        with field.open("rb") as source:
                            content = convert_to_webp(source)
                    except OSError as exc:
                        raise CommandError(f"Cannot convert {old_name}: {exc}") from exc
                    new_name = str(PurePosixPath(old_name).with_suffix(".webp"))
                    converted[old_name] = field.storage.save(new_name, ContentFile(content))
                # The original file is kept; only the reference changes.
                model.objects.filter(pk=instance.pk).update(**{field_name: converted[old_name]})
        self.stdout.write(self.style.SUCCESS(f"Converted files: {len(converted)}"))
