import json
from html import escape

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt

from catalog.models import ConditionerOrder
from ks_klimat_kh.models import TelegramUpdate
from ks_klimat_kh.order_status import ORDER_STATUS_DONE, ORDER_STATUS_IN_PROGRESS, ORDER_STATUS_NEW, transition_order
from ks_klimat_kh.telegram_notify import enqueue_telegram_notification
from service.models import BotLead, Order, ServiceOrder

ORDER_MODEL_MAP = {
    "home": Order,
    "service": ServiceOrder,
    "catalog": ConditionerOrder,
}

CUSTOMER_MENU_MARKUP = {
    "keyboard": [
        [{"text": "Хочу консультацію"}],
        [{"text": "Підібрати модель"}],
    ],
    "resize_keyboard": True,
    "is_persistent": True,
    "input_field_placeholder": "Оберіть, чим можемо допомогти",
}

CUSTOMER_HELP_TEXT = (
    "Оберіть дію на клавіатурі нижче:\n"
    "• <b>Хочу консультацію</b> — менеджер допоможе з вашим запитом.\n"
    "• <b>Підібрати модель</b> — допоможемо обрати кондиціонер."
)


def _admin_ids():
    ids = []
    for value in getattr(settings, "TELEGRAM_ADMIN_CHAT_IDS", []):
        try:
            ids.append(int(value))
        except (TypeError, ValueError):
            continue
    return set(ids)


def _is_admin(user_id):
    return user_id in _admin_ids()


def _format_order_line(prefix, order):
    return (
        f"[{escape(prefix)} #{order.id}] {escape(order.name)} | "
        f"{escape(order.phone)} | {escape(order.get_status_display())}"
    )


def _list_by_status(status):
    rows = []
    for prefix, model in ORDER_MODEL_MAP.items():
        rows.extend((prefix, obj) for obj in model.objects.filter(status=status).order_by("-created_at")[:5])
    return rows


def _enqueue_reply(chat_id, update_id, text, reply_markup=None):
    return enqueue_telegram_notification(
        "telegram_bot_reply",
        f"telegram-reply:{update_id}",
        text,
        chat_id=chat_id,
        telegram_update_id=update_id,
        **({"reply_markup": reply_markup} if reply_markup is not None else {}),
    )


def _enqueue_customer_menu(chat_id, update_id, *, is_admin=False, welcome=False):
    text = CUSTOMER_HELP_TEXT
    if welcome:
        text = "Вітаємо у боті КС Клімат! 👋\n\n" + text
    if is_admin:
        text += "\n\nКоманди менеджера: /new, /in_progress, /done, /assign."
    return _enqueue_reply(chat_id, update_id, text, reply_markup=CUSTOMER_MENU_MARKUP)


def _handle_assign(chat_id, update_id, arguments):
    if len(arguments) != 3:
        _enqueue_reply(chat_id, update_id, "Формат: /assign <home|service|catalog> <order_id> <@username>")
        return

    order_type, order_id_raw, username_raw = arguments
    order_type = order_type.lower()
    model = ORDER_MODEL_MAP.get(order_type)
    if not model:
        _enqueue_reply(chat_id, update_id, "Невірний тип заявки. Доступно: home, service, catalog.")
        return
    if not order_id_raw.isdigit():
        _enqueue_reply(chat_id, update_id, "order_id має бути числом.")
        return

    username = username_raw.lstrip("@")
    user_model = get_user_model()
    manager = user_model.objects.filter(username=username, is_active=True, is_staff=True).first()
    if not manager:
        _enqueue_reply(chat_id, update_id, "Менеджера з таким username не знайдено.")
        return

    order = model.objects.filter(id=int(order_id_raw)).first()
    if not order:
        _enqueue_reply(chat_id, update_id, "Заявку не знайдено.")
        return

    transition_order(order, ORDER_STATUS_IN_PROGRESS, manager=manager, source="telegram")
    _enqueue_reply(
        chat_id,
        update_id,
        f"Призначено {escape(manager.username)} на заявку {escape(order_type)} #{order.id}.",
    )


def _create_bot_lead(user_id, username, full_name, intent, text):
    return BotLead.objects.create(
        telegram_user_id=user_id,
        telegram_username=username or "",
        full_name=full_name or "",
        intent=intent,
        message=text,
    )


def process_telegram_update(payload):
    update_id = payload.get("update_id")
    if not isinstance(update_id, int) or isinstance(update_id, bool):
        return

    with transaction.atomic():
        _, created = TelegramUpdate.objects.get_or_create(update_id=update_id)
        if not created:
            return

        message = payload.get("message") or {}
        chat = message.get("chat") or {}
        sender = message.get("from") or {}

        chat_id = chat.get("id")
        user_id = sender.get("id")
        text = (message.get("text") or "").strip()
        username = sender.get("username", "")
        full_name = " ".join(
            part for part in [sender.get("first_name", ""), sender.get("last_name", "")] if part
        ).strip()

        if not chat_id or not user_id or not text:
            return

        text_lower = text.lower()
        if text_lower == "хочу консультацію":
            lead = _create_bot_lead(user_id, username, full_name, BotLead.INTENT_CONSULT, text)
            _enqueue_reply(chat_id, update_id, f"Дякуємо! Лід #{lead.id} на консультацію прийнято.")
            return
        if text_lower == "підібрати модель":
            lead = _create_bot_lead(user_id, username, full_name, BotLead.INTENT_PICK_MODEL, text)
            _enqueue_reply(chat_id, update_id, f"Дякуємо! Лід #{lead.id} на підбір моделі прийнято.")
            return

        if not text.startswith("/"):
            return

        command_token, *arguments = text.split()
        command = command_token[1:].split("@", 1)[0].lower()

        if command in {"start", "help"}:
            _enqueue_customer_menu(
                chat_id,
                update_id,
                is_admin=_is_admin(user_id),
                welcome=command == "start",
            )
            return

        if not _is_admin(user_id):
            _enqueue_reply(chat_id, update_id, "Команди доступні лише адміну.")
            return

        if command == "assign":
            _handle_assign(chat_id, update_id, arguments)
            return

        if command == "new":
            rows = _list_by_status(ORDER_STATUS_NEW)
        elif command == "in_progress":
            rows = _list_by_status(ORDER_STATUS_IN_PROGRESS)
        elif command == "done":
            rows = _list_by_status(ORDER_STATUS_DONE)
        else:
            _enqueue_reply(chat_id, update_id, "Доступні команди: /new, /in_progress, /done, /assign.")
            return

        if not rows:
            _enqueue_reply(chat_id, update_id, "Заявок не знайдено.")
            return

        lines = ["Заявки:"]
        lines.extend(_format_order_line(prefix, order) for prefix, order in rows[:15])
        _enqueue_reply(chat_id, update_id, "\n".join(lines))


@csrf_exempt
def telegram_webhook(request, secret):
    if not settings.TELEGRAM_NOTIFICATIONS_ENABLED:
        return HttpResponseForbidden("Telegram integration disabled.")
    expected_secret = settings.TELEGRAM_WEBHOOK_SECRET
    header_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not expected_secret or not (
        constant_time_compare(header_secret, expected_secret) or constant_time_compare(secret, expected_secret)
    ):
        return HttpResponseForbidden("Invalid webhook secret.")
    if request.method != "POST":
        return HttpResponseBadRequest("POST only.")
    if len(request.body) > getattr(settings, "TELEGRAM_WEBHOOK_MAX_BYTES", 65536):
        return HttpResponseBadRequest("Request body too large.")

    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return HttpResponseBadRequest("Invalid JSON.")
    if not isinstance(payload, dict):
        return HttpResponseBadRequest("Invalid JSON payload.")

    process_telegram_update(payload)
    return JsonResponse({"ok": True})
