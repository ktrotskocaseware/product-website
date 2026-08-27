from datetime import timedelta
from uuid import uuid4

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from ks_klimat_kh.models import NotificationOutbox
from ks_klimat_kh.telegram_notify import TelegramDeliveryError, send_message


class Command(BaseCommand):
    help = "Send pending notification outbox rows."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50)
        parser.add_argument(
            "--lease-seconds",
            type=int,
            default=getattr(settings, "NOTIFICATION_OUTBOX_LEASE_SECONDS", 300),
        )

    def handle(self, *args, **options):
        sent = 0
        failed = 0
        for notification in self._claim_pending(options["limit"], options["lease_seconds"]):
            try:
                chat_id = notification.payload.get("chat_id")
                reply_markup = notification.payload.get("reply_markup")
                if reply_markup is None:
                    if chat_id is None:
                        send_message(notification.payload["text"])
                    else:
                        send_message(notification.payload["text"], chat_id=chat_id)
                else:
                    send_message(
                        notification.payload["text"],
                        chat_id=chat_id,
                        reply_markup=reply_markup,
                    )
            except (KeyError, TelegramDeliveryError) as exc:
                if notification.mark_failed(exc):
                    failed += 1
            else:
                with transaction.atomic():
                    if notification.mark_sent():
                        self._mark_related_reminder(notification)
                        sent += 1
        self.stdout.write(self.style.SUCCESS(f"Outbox processed: sent={sent}, failed={failed}"))

    def _claim_pending(self, limit, lease_seconds=None):
        if limit <= 0:
            return []
        if lease_seconds is None:
            lease_seconds = getattr(settings, "NOTIFICATION_OUTBOX_LEASE_SECONDS", 300)
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be greater than zero")

        now = timezone.now()
        lease_token = uuid4()
        lease_expires_at = now + timedelta(seconds=lease_seconds)
        claimable = (
            Q(
                status=NotificationOutbox.STATUS_PENDING,
                next_attempt_at__lte=now,
            )
            | Q(
                status=NotificationOutbox.STATUS_PROCESSING,
                lease_expires_at__lte=now,
            )
            | Q(
                status=NotificationOutbox.STATUS_PROCESSING,
                lease_expires_at__isnull=True,
            )
        )
        with transaction.atomic():
            queryset = NotificationOutbox.objects.filter(claimable).order_by("created_at")
            if connection.features.has_select_for_update:
                queryset = queryset.select_for_update(skip_locked=connection.features.has_select_for_update_skip_locked)
            ids = list(queryset.values_list("id", flat=True)[:limit])
            if ids:
                NotificationOutbox.objects.filter(id__in=ids).filter(claimable).update(
                    status=NotificationOutbox.STATUS_PROCESSING,
                    lease_token=lease_token,
                    lease_expires_at=lease_expires_at,
                    updated_at=now,
                )
            return list(NotificationOutbox.objects.filter(lease_token=lease_token).order_by("created_at"))

    def _mark_related_reminder(self, notification):
        model_label = notification.payload.get("model_label")
        object_id = notification.payload.get("object_id")
        reminder_field = notification.payload.get("reminder_field")
        if not (model_label and object_id and reminder_field):
            return
        try:
            app_label, model_name = model_label.split(".", 1)
            model = apps.get_model(app_label, model_name)
        except (LookupError, ValueError):
            return
        if not hasattr(model, reminder_field):
            return
        model.objects.filter(id=object_id, **{f"{reminder_field}__isnull": True}).update(
            **{
                reminder_field: timezone.now(),
                "updated_at": timezone.now(),
            }
        )
