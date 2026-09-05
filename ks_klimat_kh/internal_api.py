import json
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.http import HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt

from ks_klimat_kh.models import NotificationOutbox
from ks_klimat_kh.notification_lifecycle import mark_related_reminder
from ks_klimat_kh.telegram_bot import process_telegram_update


def _has_valid_service_token(request):
    expected_token = settings.INTERNAL_SERVICE_TOKEN
    supplied_token = request.headers.get("X-Internal-Service-Token", "")
    return bool(expected_token and constant_time_compare(supplied_token, expected_token))


@csrf_exempt
def internal_telegram_update(request):
    """Accept Telegram updates only from the private bot service."""
    if request.method != "POST":
        return HttpResponseBadRequest("POST only.")
    if not _has_valid_service_token(request):
        return HttpResponseForbidden("Invalid internal service token.")
    if len(request.body) > settings.TELEGRAM_WEBHOOK_MAX_BYTES:
        return HttpResponseBadRequest("Request body too large.")
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return HttpResponseBadRequest("Invalid JSON payload.")
    if not isinstance(payload, dict):
        return HttpResponseBadRequest("Invalid JSON payload.")

    process_telegram_update(payload)
    return JsonResponse({"ok": True})


@csrf_exempt
def internal_telegram_report(request):
    """Accept an execution result from the isolated Telegram service."""
    if request.method != "POST":
        return HttpResponseBadRequest("POST only.")
    if not _has_valid_service_token(request):
        return HttpResponseForbidden("Invalid internal service token.")
    try:
        payload = json.loads(request.body.decode("utf-8"))
        notification_id = int(payload["notification_id"])
        lease_token = UUID(payload["lease_token"])
        status = payload["status"]
    except (KeyError, TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return HttpResponseBadRequest("Invalid service report.")
    if status not in {"sent", "failed"}:
        return HttpResponseBadRequest("Invalid service report status.")

    with transaction.atomic():
        notification = (
            NotificationOutbox.objects.select_for_update()
            .filter(
                id=notification_id,
                status=NotificationOutbox.STATUS_PROCESSING,
                lease_token=lease_token,
            )
            .first()
        )
        if notification is None:
            return JsonResponse({"accepted": False}, status=409)
        if status == "sent":
            notification.mark_sent()
            mark_related_reminder(notification)
        else:
            notification.mark_failed(payload.get("error", "Telegram service command failed."))
    return JsonResponse({"accepted": True})
