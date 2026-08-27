import json

from django.conf import settings
from django.http import HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt

from ks_klimat_kh.telegram_bot import process_telegram_update


@csrf_exempt
def internal_telegram_update(request):
    """Accept Telegram updates only from the private bot service."""
    if request.method != "POST":
        return HttpResponseBadRequest("POST only.")
    expected_token = settings.INTERNAL_SERVICE_TOKEN
    supplied_token = request.headers.get("X-Internal-Service-Token", "")
    if not expected_token or not constant_time_compare(supplied_token, expected_token):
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
