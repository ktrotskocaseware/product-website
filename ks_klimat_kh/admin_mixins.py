from datetime import timedelta

from django.contrib import admin
from django.db.models import Q
from django.utils import timezone
from django.utils.html import format_html

from ks_klimat_kh.order_status import (
    ORDER_STATUS_CANCELLED,
    ORDER_STATUS_DONE,
    ORDER_STATUS_IN_PROGRESS,
    ORDER_STATUS_NEW,
    record_status_event,
    transition_queryset,
)

STATUS_BADGE_CLASS = {
    ORDER_STATUS_NEW: "status-new",
    ORDER_STATUS_IN_PROGRESS: "status-in-progress",
    ORDER_STATUS_DONE: "status-done",
    ORDER_STATUS_CANCELLED: "status-cancelled",
}


class AssignmentFilter(admin.SimpleListFilter):
    title = "Призначення"
    parameter_name = "assignment"

    def lookups(self, request, model_admin):
        return [
            ("unassigned", "Без менеджера"),
            ("mine", "Призначені мені"),
        ]

    def queryset(self, request, queryset):
        if self.value() == "unassigned":
            return queryset.filter(manager__isnull=True)
        if self.value() == "mine" and request.user.is_authenticated:
            return queryset.filter(manager=request.user)
        return queryset


class FreshnessFilter(admin.SimpleListFilter):
    title = "Актуальність"
    parameter_name = "freshness"

    def lookups(self, request, model_admin):
        return [
            ("today", "Нові сьогодні"),
            ("stale", "Без руху понад 24 год"),
        ]

    def queryset(self, request, queryset):
        now = timezone.now()
        if self.value() == "today":
            return queryset.filter(created_at__date=now.date())
        if self.value() == "stale":
            return queryset.filter(
                Q(status__in=[ORDER_STATUS_NEW, ORDER_STATUS_IN_PROGRESS]) & Q(created_at__lt=now - timedelta(hours=24))
            )
        return queryset


class OrderWorkflowAdminMixin:
    date_hierarchy = "created_at"
    list_per_page = 50
    readonly_fields = (
        "created_at",
        "updated_at",
        "source_page",
        "client_ip",
        "unaccepted_reminded_at",
        "service_reminder_6m_sent_at",
        "service_reminder_12m_sent_at",
        "completed_at",
    )
    actions = ("assign_to_me", "mark_new", "mark_in_progress", "mark_done", "mark_cancelled")

    def save_model(self, request, obj, form, change):
        previous_status = None
        if change and obj.pk:
            previous_status = type(obj).objects.filter(pk=obj.pk).values_list("status", flat=True).first()
        super().save_model(request, obj, form, change)
        if previous_status is not None:
            record_status_event(
                obj,
                previous_status,
                obj.status,
                actor=request.user,
                source="admin_edit",
            )

    @admin.display(description="Статус", ordering="status")
    def status_badge(self, obj):
        css_class = STATUS_BADGE_CLASS.get(obj.status, "status-new")
        return format_html('<span class="status-badge {}">{}</span>', css_class, obj.get_status_display())

    @admin.display(description="Телефон", ordering="phone")
    def phone_link(self, obj):
        return format_html('<a href="tel:{0}">{0}</a>', obj.phone)

    @admin.display(description="Вік заявки", ordering="created_at")
    def age_display(self, obj):
        delta = timezone.now() - obj.created_at
        total_minutes = int(delta.total_seconds() // 60)
        hours, minutes = divmod(total_minutes, 60)
        if hours:
            return f"{hours} год {minutes} хв"
        return f"{minutes} хв"

    @admin.action(description="Взяти вибрані заявки в роботу")
    def assign_to_me(self, request, queryset):
        updated = transition_queryset(
            queryset,
            ORDER_STATUS_IN_PROGRESS,
            manager=request.user,
            actor=request.user,
            source="admin_action",
        )
        self.message_user(request, f"Призначено вам заявок: {updated}.")

    @admin.action(description="Змінити статус на «Нова»")
    def mark_new(self, request, queryset):
        updated = transition_queryset(queryset, ORDER_STATUS_NEW, actor=request.user, source="admin_action")
        self.message_user(request, f"Оновлено заявок: {updated}.")

    @admin.action(description="Змінити статус на «У роботі»")
    def mark_in_progress(self, request, queryset):
        updated = transition_queryset(queryset, ORDER_STATUS_IN_PROGRESS, actor=request.user, source="admin_action")
        self.message_user(request, f"Оновлено заявок: {updated}.")

    @admin.action(description="Змінити статус на «Завершена»")
    def mark_done(self, request, queryset):
        updated = transition_queryset(queryset, ORDER_STATUS_DONE, actor=request.user, source="admin_action")
        self.message_user(request, f"Оновлено заявок: {updated}.")

    @admin.action(description="Змінити статус на «Скасована»")
    def mark_cancelled(self, request, queryset):
        updated = transition_queryset(queryset, ORDER_STATUS_CANCELLED, actor=request.user, source="admin_action")
        self.message_user(request, f"Оновлено заявок: {updated}.")
