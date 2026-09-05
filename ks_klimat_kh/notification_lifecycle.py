from django.apps import apps
from django.db import transaction
from django.utils import timezone


def mark_related_reminder(notification):
    """Record reminder delivery only after a notification was actually sent."""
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
    with transaction.atomic():
        model.objects.filter(id=object_id, **{f"{reminder_field}__isnull": True}).update(
            **{reminder_field: timezone.now(), "updated_at": timezone.now()}
        )
