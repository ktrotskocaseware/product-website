from datetime import timedelta

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from ks_klimat_kh.models import NotificationOutbox, TelegramUpdate


class Command(BaseCommand):
    help = "Delete finished notifications (they contain names, phones and addresses), old update ids and sessions."

    def handle(self, *args, **options):
        threshold = timezone.now() - timedelta(days=settings.NOTIFICATION_RETENTION_DAYS)
        notifications, _ = NotificationOutbox.objects.filter(
            status__in=(NotificationOutbox.STATUS_SENT, NotificationOutbox.STATUS_FAILED), updated_at__lt=threshold
        ).delete()
        updates, _ = TelegramUpdate.objects.filter(created_at__lt=threshold).delete()
        call_command("clearsessions")
        self.stdout.write(self.style.SUCCESS(f"Deleted: notifications={notifications}, telegram updates={updates}"))
