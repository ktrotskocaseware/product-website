from django.contrib import admin
from django.utils.html import format_html

from ks_klimat_kh.admin_mixins import (
    AssignmentFilter,
    FreshnessFilter,
    OrderWorkflowAdminMixin,
    StaleEditProtectionMixin,
)

from .models import AirConditioningService, BotLead, Order, ServiceOrder, ServiceOrderItem


@admin.register(AirConditioningService)
class AirConditioningServiceAdmin(admin.ModelAdmin):
    list_display = ("service_name", "service_price", "price_from", "currency")
    list_editable = ("service_price", "price_from", "currency")
    search_fields = ("service_name",)
    list_filter = ("currency",)


@admin.register(Order)
class OrderAdmin(OrderWorkflowAdminMixin, admin.ModelAdmin):
    list_display = ("status_badge", "status", "created_at", "name", "phone_link", "place", "manager", "age_display")
    list_display_links = ("name",)
    list_editable = ("status", "manager")
    list_filter = ("status", AssignmentFilter, FreshnessFilter, "manager", "created_at")
    search_fields = ("name", "phone", "place", "source_page", "admin_comment")
    list_select_related = ("manager",)
    fieldsets = (
        ("Клієнт", {"fields": ("name", "phone", "place")}),
        ("Обробка", {"fields": ("status", "manager", "admin_comment")}),
        (
            "Службові дані",
            {
                "fields": (
                    "source_page",
                    "client_ip",
                    "unaccepted_reminded_at",
                    "service_reminder_6m_sent_at",
                    "service_reminder_12m_sent_at",
                    "completed_at",
                    "created_at",
                    "updated_at",
                )
            },
        ),
    )


class ServiceOrderItemInline(admin.TabularInline):
    model = ServiceOrderItem
    extra = 0
    autocomplete_fields = ("service",)
    readonly_fields = ("name_snapshot", "price_snapshot", "created_at")


@admin.register(ServiceOrder)
class ServiceOrderAdmin(OrderWorkflowAdminMixin, admin.ModelAdmin):
    inlines = (ServiceOrderItemInline,)
    list_display = (
        "status_badge",
        "status",
        "created_at",
        "name",
        "phone_link",
        "place",
        "address",
        "manager",
        "age_display",
    )
    list_display_links = ("name",)
    list_editable = ("status", "manager")
    list_filter = ("status", AssignmentFilter, FreshnessFilter, "manager", "created_at")
    search_fields = ("name", "phone", "place", "address", "source_page", "admin_comment")
    list_select_related = ("manager",)
    fieldsets = (
        ("Клієнт", {"fields": ("name", "phone", "address", "place")}),
        ("Обробка", {"fields": ("status", "manager", "admin_comment")}),
        (
            "Службові дані",
            {
                "fields": (
                    "source_page",
                    "client_ip",
                    "unaccepted_reminded_at",
                    "service_reminder_6m_sent_at",
                    "service_reminder_12m_sent_at",
                    "completed_at",
                    "created_at",
                    "updated_at",
                )
            },
        ),
    )


@admin.register(BotLead)
class BotLeadAdmin(StaleEditProtectionMixin, admin.ModelAdmin):
    list_display = (
        "created_at",
        "intent",
        "telegram_user_id",
        "telegram_username",
        "full_name",
        "phone",
        "status",
        "manager",
        "telegram_dialog_link",
    )
    list_filter = ("intent", "status", "manager", "created_at")
    search_fields = ("telegram_username", "full_name", "phone", "message", "telegram_user_id")
    list_editable = ("status", "manager")
    list_display_links = ("telegram_user_id",)
    readonly_fields = ("telegram_dialog_link",)
    fieldsets = (
        ("Клієнт", {"fields": ("telegram_user_id", "telegram_username", "telegram_dialog_link", "full_name", "phone")}),
        ("Запит", {"fields": ("intent", "message")}),
        ("Обробка", {"fields": ("status", "manager")}),
    )

    @admin.display(description="Telegram")
    def telegram_dialog_link(self, obj):
        if not obj.telegram_username:
            return "-"
        url = f"https://t.me/{obj.telegram_username}"
        return format_html('<a href="{}" target="_blank" rel="noopener">Написати @{}</a>', url, obj.telegram_username)
