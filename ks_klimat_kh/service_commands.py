import json
from urllib import error, request

from django.conf import settings

from ks_klimat_kh.models import get_telegram_manager_chat_ids


class ServiceCommandDeliveryError(Exception):
    pass


def dispatch_telegram_notification(notification):
    """Send a backend-owned notification command to the Telegram microservice."""
    command_url = getattr(settings, "TELEGRAM_SERVICE_COMMAND_URL", "")
    service_token = getattr(settings, "TELEGRAM_SERVICE_TOKEN", "")
    if not command_url or not service_token:
        raise ServiceCommandDeliveryError("Telegram service command endpoint is not configured.")

    payload = notification.payload
    chat_id = payload.get("chat_id")
    command = {
        "notification_id": notification.id,
        "lease_token": str(notification.lease_token),
        "chat_ids": [chat_id] if chat_id is not None else get_telegram_manager_chat_ids(),
        "text": payload["text"],
    }
    if payload.get("reply_markup") is not None:
        command["reply_markup"] = payload["reply_markup"]
    if not command["chat_ids"]:
        raise ServiceCommandDeliveryError("Telegram target chat list is empty.")

    backend_request = request.Request(
        command_url,
        data=json.dumps(command).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-Telegram-Service-Token": service_token},
        method="POST",
    )
    try:
        with request.urlopen(backend_request, timeout=8) as response:  # nosec B310
            response_body = json.loads(response.read().decode("utf-8"))
    except (error.HTTPError, error.URLError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ServiceCommandDeliveryError("Telegram service command failed.") from exc
    if response_body.get("accepted") is not True:
        raise ServiceCommandDeliveryError("Telegram service did not accept the command.")
