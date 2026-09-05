from django.db import transaction

ORDER_STATUS_NEW = "new"
ORDER_STATUS_IN_PROGRESS = "in_progress"
ORDER_STATUS_DONE = "done"
ORDER_STATUS_CANCELLED = "cancelled"

ORDER_STATUS_CHOICES = [
    (ORDER_STATUS_NEW, "Нова"),
    (ORDER_STATUS_IN_PROGRESS, "У роботі"),
    (ORDER_STATUS_DONE, "Завершена"),
    (ORDER_STATUS_CANCELLED, "Скасована"),
]


def order_type_for(order):
    return order._meta.label_lower


def record_status_event(order, previous_status, new_status, *, actor=None, source="system"):
    if previous_status == new_status:
        return None

    from ks_klimat_kh.models import OrderStatusEvent

    return OrderStatusEvent.objects.create(
        order_type=order_type_for(order),
        order_id=order.pk,
        previous_status=previous_status,
        new_status=new_status,
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        source=source,
    )


@transaction.atomic
def transition_order(order, status, manager=None, *, actor=None, source="system"):
    """Lock the current row before transitioning so a concurrent update cannot be
    silently overwritten by a caller holding a stale in-memory instance."""
    model = type(order)
    locked_order = model.objects.select_for_update().get(pk=order.pk)
    previous_status = locked_order.status
    locked_order.status = status
    if manager is not None:
        locked_order.manager = manager
    locked_order.save()
    record_status_event(locked_order, previous_status, status, actor=actor, source=source)

    order.status = locked_order.status
    order.manager_id = locked_order.manager_id
    if hasattr(locked_order, "completed_at"):
        order.completed_at = locked_order.completed_at
    if hasattr(locked_order, "updated_at"):
        order.updated_at = locked_order.updated_at
    return locked_order


def transition_queryset(queryset, status, manager=None, *, actor=None, source="system"):
    count = 0
    for order in queryset.iterator():
        transition_order(order, status, manager=manager, actor=actor, source=source)
        count += 1
    return count
