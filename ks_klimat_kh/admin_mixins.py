from datetime import timedelta

from django import forms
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
            return queryset.filter(created_at__date=timezone.localdate())
        if self.value() == "stale":
            return queryset.filter(
                Q(status__in=[ORDER_STATUS_NEW, ORDER_STATUS_IN_PROGRESS]) & Q(created_at__lt=now - timedelta(hours=24))
            )
        return queryset


class OrderWorkflowForm(forms.ModelForm):
    """Rejects a form opened before someone else changed the same order, which
    would otherwise silently put the old status and manager back."""

    loaded_version = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.current_version = self.get_version() if self.instance.pk else ""
        self.initial["loaded_version"] = self.current_version

    def get_version(self):
        return self.instance.updated_at.isoformat()

    def clean(self):
        cleaned_data = super().clean()
        loaded_version = self.cleaned_data.get("loaded_version")
        if loaded_version and loaded_version != self.current_version:
            raise forms.ValidationError(
                "Заявку вже змінили після відкриття сторінки. Оновіть сторінку та внесіть зміни ще раз.",
                code="stale_order",
            )
        return cleaned_data


class VersionedSelect(forms.Select):
    """The admin list renders only list_editable columns, so the hidden version
    of a row travels together with its status."""

    hidden_field = None

    def render(self, name, value, attrs=None, renderer=None):
        select = super().render(name, value, attrs, renderer)
        return format_html("{}{}", select, str(self.hidden_field) if self.hidden_field else "")


class OrderListForm(OrderWorkflowForm):
    """One row of the admin list, where only the status and manager are edited."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        status = self.fields["status"]
        status.widget = VersionedSelect(choices=status.choices)
        status.widget.hidden_field = self["loaded_version"]

    def get_version(self):
        return f"{self.instance.status}:{self.instance.manager_id or ''}"


class StaleEditProtectionMixin:
    form = OrderWorkflowForm

    def get_changelist_form(self, request, **kwargs):
        return super().get_changelist_form(request, **{"form": OrderListForm, **kwargs})

    def get_fieldsets(self, request, obj=None):
        fieldsets = [*super().get_fieldsets(request, obj)]
        if obj is not None and self.has_change_permission(request, obj):
            fieldsets.append((None, {"fields": ("loaded_version",)}))
        return fieldsets


class OrderWorkflowAdminMixin(StaleEditProtectionMixin):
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

    @admin.action(description="Взяти вибрані заявки в роботу", permissions=["change"])
    def assign_to_me(self, request, queryset):
        updated = transition_queryset(
            queryset,
            ORDER_STATUS_IN_PROGRESS,
            manager=request.user,
            actor=request.user,
            source="admin_action",
        )
        self.message_user(request, f"Призначено вам заявок: {updated}.")

    @admin.action(description="Змінити статус на «Нова»", permissions=["change"])
    def mark_new(self, request, queryset):
        updated = transition_queryset(queryset, ORDER_STATUS_NEW, actor=request.user, source="admin_action")
        self.message_user(request, f"Оновлено заявок: {updated}.")

    @admin.action(description="Змінити статус на «У роботі»", permissions=["change"])
    def mark_in_progress(self, request, queryset):
        updated = transition_queryset(queryset, ORDER_STATUS_IN_PROGRESS, actor=request.user, source="admin_action")
        self.message_user(request, f"Оновлено заявок: {updated}.")

    @admin.action(description="Змінити статус на «Завершена»", permissions=["change"])
    def mark_done(self, request, queryset):
        updated = transition_queryset(queryset, ORDER_STATUS_DONE, actor=request.user, source="admin_action")
        self.message_user(request, f"Оновлено заявок: {updated}.")

    @admin.action(description="Змінити статус на «Скасована»", permissions=["change"])
    def mark_cancelled(self, request, queryset):
        updated = transition_queryset(queryset, ORDER_STATUS_CANCELLED, actor=request.user, source="admin_action")
        self.message_user(request, f"Оновлено заявок: {updated}.")
