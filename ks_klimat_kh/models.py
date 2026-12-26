from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class NotificationOutbox(models.Model):
    STATUS_PENDING = "pending"
    STATUS_PROCESSING = "processing"
    STATUS_SENT = "sent"
    STATUS_FAILED = "failed"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending"),
        (STATUS_PROCESSING, "Processing"),
        (STATUS_SENT, "Sent"),
        (STATUS_FAILED, "Failed"),
    ]

    event_type = models.CharField(max_length=100, db_index=True)
    deduplication_key = models.CharField(max_length=255, unique=True)
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True)
    attempt_count = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now, db_index=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    lease_token = models.UUIDField(null=True, blank=True, editable=False)
    last_error = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Сповіщення"
        verbose_name_plural = "Черга сповіщень"
        ordering = ("created_at",)
        indexes = [
            models.Index(fields=("status", "next_attempt_at")),
            models.Index(fields=("status", "lease_expires_at")),
        ]

    def mark_sent(self):
        now = timezone.now()
        updated = (
            type(self)
            .objects.filter(
                pk=self.pk,
                status=self.STATUS_PROCESSING,
                lease_token=self.lease_token,
            )
            .update(
                status=self.STATUS_SENT,
                sent_at=now,
                last_error="",
                lease_expires_at=None,
                lease_token=None,
                updated_at=now,
            )
        )
        if updated:
            self.status = self.STATUS_SENT
            self.sent_at = now
            self.last_error = ""
            self.lease_expires_at = None
            self.lease_token = None
        return bool(updated)

    def mark_failed(self, message):
        attempt_count = self.attempt_count + 1
        delay = min(60 * (2 ** max(attempt_count - 1, 0)), 3600)
        now = timezone.now()
        max_attempts = getattr(settings, "NOTIFICATION_OUTBOX_MAX_ATTEMPTS", 24)
        permanently_failed = attempt_count >= max_attempts
        next_attempt_at = now if permanently_failed else now + timedelta(seconds=delay)
        last_error = str(message)[:1000]
        updated = (
            type(self)
            .objects.filter(
                pk=self.pk,
                status=self.STATUS_PROCESSING,
                lease_token=self.lease_token,
            )
            .update(
                attempt_count=attempt_count,
                status=self.STATUS_FAILED if permanently_failed else self.STATUS_PENDING,
                next_attempt_at=next_attempt_at,
                last_error=last_error,
                lease_expires_at=None,
                lease_token=None,
                updated_at=now,
            )
        )
        if updated:
            self.attempt_count = attempt_count
            self.status = self.STATUS_FAILED if permanently_failed else self.STATUS_PENDING
            self.next_attempt_at = next_attempt_at
            self.last_error = last_error
            self.lease_expires_at = None
            self.lease_token = None
        return bool(updated)

    def __str__(self):
        return f"{self.event_type}: {self.deduplication_key}"


class TelegramUpdate(models.Model):
    update_id = models.BigIntegerField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Оновлення Telegram"
        verbose_name_plural = "Оновлення Telegram"
        ordering = ("-created_at",)

    def __str__(self):
        return str(self.update_id)


class TelegramManager(models.Model):
    label = models.CharField("Ім'я або роль", max_length=100, blank=True, default="")
    chat_id = models.BigIntegerField("Telegram chat ID", unique=True)
    is_active = models.BooleanField("Активний", default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("label", "chat_id")
        verbose_name = "Telegram-менеджер"
        verbose_name_plural = "Telegram-менеджери"

    def __str__(self):
        return self.label or str(self.chat_id)


def get_telegram_manager_chat_ids():
    """Use database-managed recipients once any manager row exists, regardless of
    whether all of them happen to be inactive; fall back to the env list only when
    no manager rows have been configured at all."""
    manager_chat_ids = list(TelegramManager.objects.values_list("chat_id", "is_active"))
    if manager_chat_ids:
        return [chat_id for chat_id, is_active in manager_chat_ids if is_active]
    return [
        int(value) for value in getattr(settings, "TELEGRAM_ADMIN_CHAT_IDS", []) if str(value).lstrip("-").isdigit()
    ]


class OrderStatusEvent(models.Model):
    """Immutable audit record for status changes across all order models."""

    order_type = models.CharField(max_length=100, db_index=True)
    order_id = models.PositiveBigIntegerField(db_index=True)
    previous_status = models.CharField(max_length=20)
    new_status = models.CharField(max_length=20)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="order_status_events",
    )
    source = models.CharField(max_length=50, default="system", db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "Зміна статусу"
        verbose_name_plural = "Історія статусів"
        ordering = ("-created_at", "-pk")
        indexes = [models.Index(fields=("order_type", "order_id", "created_at"))]

    def __str__(self):
        return f"{self.order_type} #{self.order_id}: {self.previous_status} → {self.new_status}"
