from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.sites.models import Site
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Copy SITE_URL and SITE_NAME to the Site record, which account emails show to customers."

    def handle(self, *args, **options):
        domain = urlsplit(settings.SITE_URL).netloc
        if not domain:
            raise CommandError("SITE_URL is not configured.")
        Site.objects.update_or_create(pk=settings.SITE_ID, defaults={"domain": domain, "name": settings.SITE_NAME[:50]})
        self.stdout.write(self.style.SUCCESS(f"Site: {domain}"))
