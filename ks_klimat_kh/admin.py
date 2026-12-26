from django.apps import apps
from django.contrib import admin
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.html import format_html

from ks_klimat_kh.models import NotificationOutbox, OrderStatusEvent, TelegramManager
from ks_klimat_kh.order_status import ORDER_STATUS_CHOICES

STATUS_LABELS = dict(ORDER_STATUS_CHOICES)


@admin.register(NotificationOutbox)
class NotificationOutboxAdmin(admin.ModelAdmin):
    list_display = ("id", "event_type", "status", "attempt_count", "created_at", "updated_at")
    list_filter = ("status", "event_type", "created_at")
    search_fields = ("=id", "deduplication_key", "last_error")
    readonly_fields = (
        "event_type",
        "deduplication_key",
        "payload",
        "status",
        "attempt_count",
        "next_attempt_at",
        "lease_expires_at",
        "lease_token",
        "last_error",
        "created_at",
        "updated_at",
        "sent_at",
    )
    ordering = ("-created_at",)
    actions = ("retry_failed",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_retry_permission(self, request):
        return request.user.has_perm("ks_klimat_kh.change_notificationoutbox")

    @admin.action(description="Надіслати невдалі сповіщення ще раз", permissions=["retry"])
    def retry_failed(self, request, queryset):
        now = timezone.now()
        updated = queryset.filter(status=NotificationOutbox.STATUS_FAILED).update(
            status=NotificationOutbox.STATUS_PENDING, attempt_count=0, next_attempt_at=now, updated_at=now
        )
        self.message_user(request, f"Повернуто в чергу сповіщень: {updated}.")


@admin.register(OrderStatusEvent)
class OrderStatusEventAdmin(admin.ModelAdmin):
    list_display = (
        "created_at",
        "order_link",
        "previous_status_display",
        "new_status_display",
        "actor",
        "source",
    )
    list_filter = ("order_type", "previous_status", "new_status", "source", "created_at")
    search_fields = ("=order_id", "order_type", "actor__username", "actor__email")
    list_select_related = ("actor",)
    date_hierarchy = "created_at"
    ordering = ("-created_at", "-pk")
    readonly_fields = (
        "order_type",
        "order_id",
        "previous_status",
        "new_status",
        "actor",
        "source",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Заявка", ordering="order_id")
    def order_link(self, obj):
        try:
            app_label, model_name = obj.order_type.split(".", 1)
            model = apps.get_model(app_label, model_name)
            order = model.objects.filter(pk=obj.order_id).first()
            if order is None:
                return f"{obj.order_type} #{obj.order_id} (видалена)"
            url = reverse(f"admin:{app_label}_{model_name}_change", args=(obj.order_id,))
            return format_html('<a href="{}">{} #{}</a>', url, model._meta.verbose_name, obj.order_id)
        except (LookupError, NoReverseMatch, ValueError):
            return f"{obj.order_type} #{obj.order_id}"

    @admin.display(description="Було", ordering="previous_status")
    def previous_status_display(self, obj):
        return STATUS_LABELS.get(obj.previous_status, obj.previous_status)

    @admin.display(description="Стало", ordering="new_status")
    def new_status_display(self, obj):
        return STATUS_LABELS.get(obj.new_status, obj.new_status)


@admin.register(TelegramManager)
class TelegramManagerAdmin(admin.ModelAdmin):
    list_display = ("label", "chat_id", "is_active", "updated_at")
    list_editable = ("is_active",)
    list_filter = ("is_active",)
    search_fields = ("label", "=chat_id")
    readonly_fields = ("created_at", "updated_at")
    fieldsets = (
        ("Доступ до Telegram", {"fields": ("label", "chat_id", "is_active")}),
        ("Службове", {"fields": ("created_at", "updated_at")}),
    )
