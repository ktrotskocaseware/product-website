import logging
import signal
import threading
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import Error as DatabaseClientError
from django.db import close_old_connections, connection, transaction
from django.db.models import Q
from django.utils import timezone

from ks_klimat_kh.models import NotificationOutbox, get_telegram_manager_chat_ids
from ks_klimat_kh.notification_lifecycle import mark_related_reminder
from ks_klimat_kh.service_commands import ServiceCommandDeliveryError, dispatch_telegram_notification
from ks_klimat_kh.telegram_notify import TelegramDeliveryError, send_message

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Send pending notification outbox rows."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=50)
        parser.add_argument(
            "--lease-seconds",
            type=int,
            default=getattr(settings, "NOTIFICATION_OUTBOX_LEASE_SECONDS", 300),
        )

        parser.add_argument(
            "--loop",
            type=float,
            metavar="SECONDS",
            help="Keep running and look for new rows every SECONDS until SIGTERM or SIGINT.",
        )

    def handle(self, *args, **options):
        if not options.get("loop"):
            self.process(options["limit"], options["lease_seconds"])
            return
        stop = threading.Event()
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, lambda *_: stop.set())
        while not stop.is_set():
            close_old_connections()
            try:
                self.process(options["limit"], options["lease_seconds"], quiet=True, stop=stop)
            except DatabaseClientError:  # includes InterfaceError, unlike DatabaseError
                logger.exception("Outbox pass failed; retrying in %s s.", options["loop"])
            stop.wait(options["loop"])

    def process(self, limit, lease_seconds, quiet=False, stop=None):
        sent = 0
        failed = 0
        for notification in self._claim_pending(limit, lease_seconds):
            if stop is not None and stop.is_set():
                # Shutting down: return the unsent rest to the queue at once.
                NotificationOutbox.objects.filter(
                    lease_token=notification.lease_token, status=NotificationOutbox.STATUS_PROCESSING
                ).update(status=NotificationOutbox.STATUS_PENDING, lease_token=None, lease_expires_at=None)
                break
            try:
                if settings.SERVICE_COMMANDS_ENABLED:
                    dispatch_telegram_notification(notification)
                else:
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
            except (KeyError, TelegramDeliveryError, ServiceCommandDeliveryError) as exc:
                if notification.mark_failed(exc):
                    failed += 1
            except Exception as exc:
                # Without this one broken row would abort the whole batch and,
                # with no attempt counted, do so again on every later run.
                logger.exception("Unexpected error while sending notification %s", notification.pk)
                if notification.mark_failed(f"Unexpected error: {type(exc).__name__}"):
                    failed += 1
            else:
                if not settings.SERVICE_COMMANDS_ENABLED:
                    with transaction.atomic():
                        if notification.mark_sent():
                            mark_related_reminder(notification)
                            sent += 1
        if quiet and not (sent or failed):
            return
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
                self._fan_out_broadcasts(lease_token)
            return list(NotificationOutbox.objects.filter(lease_token=lease_token).order_by("created_at", "id"))

    def _fan_out_broadcasts(self, lease_token):
        """Give every manager a separate row, so that one unreachable manager
        neither blocks the others nor makes them receive retries again."""
        claimed = NotificationOutbox.objects.filter(lease_token=lease_token)
        broadcasts = [notification for notification in claimed if notification.payload.get("chat_id") is None]
        if not broadcasts:
            return
        chat_ids = get_telegram_manager_chat_ids()
        if not chat_ids:
            return  # Delivery reports the missing recipients as an error.
        copies = []
        for notification in broadcasts:
            payload = notification.payload
            notification.payload = {**payload, "chat_id": chat_ids[0]}
            notification.save(update_fields=["payload", "updated_at"])
            copies.extend(
                NotificationOutbox(
                    event_type=notification.event_type,
                    deduplication_key=f"{notification.deduplication_key}:chat:{chat_id}",
                    payload={**payload, "chat_id": chat_id},
                    status=notification.status,
                    lease_token=lease_token,
                    lease_expires_at=notification.lease_expires_at,
                )
                for chat_id in chat_ids[1:]
            )
        NotificationOutbox.objects.bulk_create(copies, ignore_conflicts=True)
