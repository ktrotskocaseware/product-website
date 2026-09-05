import json
from html import escape

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt

from catalog.models import CatalogProduct, ConditionerOrder
from ks_klimat_kh.models import TelegramUpdate, get_telegram_manager_chat_ids
from ks_klimat_kh.order_status import ORDER_STATUS_DONE, ORDER_STATUS_IN_PROGRESS, ORDER_STATUS_NEW, transition_order
from ks_klimat_kh.telegram_notify import enqueue_telegram_notification
from service.models import BotLead, Order, ServiceOrder

ORDER_MODEL_MAP = {
    "home": Order,
    "service": ServiceOrder,
    "catalog": ConditionerOrder,
}

ORDER_ADMIN_URL_NAMES = {
    "home": "admin:service_order_change",
    "service": "admin:service_serviceorder_change",
    "catalog": "admin:catalog_conditionerorder_change",
}

ORDER_TYPE_LABELS = {
    "home": "Головна",
    "service": "Послуги",
    "catalog": "Каталог",
}

CUSTOMER_MENU_MARKUP = {
    "keyboard": [
        [{"text": "Хочу консультацію"}],
        [{"text": "Підібрати модель"}, {"text": "Каталог товарів"}],
        [{"text": "Послуги"}],
    ],
    "resize_keyboard": True,
    "is_persistent": True,
    "input_field_placeholder": "Оберіть, чим можемо допомогти",
}

AREA_PICKER_MARKUP = {
    "keyboard": [
        [{"text": "До 25 м²"}, {"text": "До 35 м²"}],
        [{"text": "До 50 м²"}, {"text": "Понад 50 м²"}],
        [{"text": "До головного меню"}],
    ],
    "resize_keyboard": True,
    "is_persistent": True,
}

CATALOG_LABEL = "Каталог товарів"
SERVICE_LABEL = "Послуги"
PICK_MODEL_LABEL = "Підібрати модель"
MAIN_MENU_LABEL = "До головного меню"
AREA_OPTIONS = {
    "До 25 м²": (25, "до 25 м²"),
    "До 35 м²": (35, "до 35 м²"),
    "До 50 м²": (50, "до 50 м²"),
    "Понад 50 м²": (None, "понад 50 м²"),
}

MANAGER_MENU_MARKUP = {
    "keyboard": [
        [{"text": "Нові заявки"}, {"text": "Заявки в роботі"}],
        [{"text": "Завершені заявки"}],
    ],
    "resize_keyboard": True,
    "is_persistent": True,
    "input_field_placeholder": "Оберіть робочу дію",
}
MANAGER_STATUS_LABELS = {
    "Нові заявки": ORDER_STATUS_NEW,
    "Заявки в роботі": ORDER_STATUS_IN_PROGRESS,
    "Завершені заявки": ORDER_STATUS_DONE,
}

CUSTOMER_HELP_TEXT = (
    "Оберіть дію на клавіатурі нижче:\n"
    "• <b>Хочу консультацію</b> — менеджер допоможе з вашим запитом.\n"
    "• <b>Підібрати модель</b> — добірка за площею приміщення.\n"
    "• <b>Каталог товарів</b> — усі актуальні моделі та ціни."
)


def _admin_ids():
    return set(get_telegram_manager_chat_ids())


def _is_admin(user_id):
    return user_id in _admin_ids()


def _order_subject(prefix, order):
    """The product/service the order is about, so managers do not have to
    open the admin just to see what was ordered."""
    if prefix == "catalog":
        return order.conditioner.name
    if prefix == "service":
        return order.service_summary
    return order.place


def _age_text(order):
    delta = timezone.now() - order.created_at
    total_minutes = int(delta.total_seconds() // 60)
    hours, minutes = divmod(total_minutes, 60)
    if hours:
        return f"{hours} год {minutes} хв"
    return f"{minutes} хв"


def _order_admin_url(prefix, order):
    return _site_url(reverse(ORDER_ADMIN_URL_NAMES[prefix], args=[order.id]))


def _order_take_url(prefix, order):
    return _site_url(reverse("manager_take_order", kwargs={"order_type": prefix, "order_id": order.id}))


def _format_order_block(prefix, order):
    label = ORDER_TYPE_LABELS.get(prefix, prefix)
    lines = [
        f"<b>{escape(label)} №{order.id}</b> — {escape(order.get_status_display())}",
        f"Клієнт: {escape(order.name)} | {escape(order.phone)}",
        f"Товар/послуга: {escape(_order_subject(prefix, order))}",
    ]
    address = getattr(order, "address", "")
    if address:
        lines.append(f"Адреса: {escape(address)}")
    lines.append(f"Створено: {escape(order.created_at.strftime('%d.%m.%Y %H:%M'))} ({_age_text(order)} тому)")
    return "\n".join(lines)


def _list_by_status(status):
    rows = []
    for prefix, model in ORDER_MODEL_MAP.items():
        rows.extend((prefix, obj) for obj in model.objects.filter(status=status).order_by("-created_at")[:5])
    return rows


def _build_order_list_reply(rows):
    """Build the manager-facing list text and one inline_keyboard row of
    "Відкрити в адмінці" / "Взяти в роботу" buttons per order."""
    blocks = []
    keyboard_rows = []
    for prefix, order in rows[:15]:
        blocks.append(_format_order_block(prefix, order))
        keyboard_rows.append(
            [
                {"text": f"№{order.id} Відкрити в адмінці", "url": _order_admin_url(prefix, order)},
                {"text": f"№{order.id} Взяти в роботу", "url": _order_take_url(prefix, order)},
            ]
        )
    text = "\n\n".join(blocks)
    return text, {"inline_keyboard": keyboard_rows}


def _enqueue_reply(chat_id, update_id, text, reply_markup=None):
    return enqueue_telegram_notification(
        "telegram_bot_reply",
        f"telegram-reply:{update_id}",
        text,
        chat_id=chat_id,
        telegram_update_id=update_id,
        **({"reply_markup": reply_markup} if reply_markup is not None else {}),
    )


def _enqueue_customer_menu(chat_id, update_id, *, welcome=False):
    text = CUSTOMER_HELP_TEXT
    if welcome:
        text = "Вітаємо у боті КС Клімат! 👋\n\n" + text
    return _enqueue_reply(chat_id, update_id, text, reply_markup=CUSTOMER_MENU_MARKUP)


def _enqueue_manager_menu(chat_id, update_id, *, welcome=False):
    text = "Оберіть робочу дію на клавіатурі нижче."
    if welcome:
        text = "Вітаємо, менеджере! 👋\n\n" + text
    return _enqueue_reply(chat_id, update_id, text, reply_markup=MANAGER_MENU_MARKUP)


def _site_url(path):
    return f"{getattr(settings, 'SITE_URL', '').rstrip('/')}{path}"


def _format_price(product):
    if product.primary_price_uah is not None:
        prefix = "≈ " if product.primary_price_is_foreign else ""
        text = f"{prefix}{product.primary_price_uah} UAH"
        if product.primary_price_is_foreign:
            text += f" ({product.primary_price} {product.primary_currency})"
        return text
    if product.primary_price is not None:
        return f"{product.primary_price} {product.primary_currency}".strip()
    return "Ціну уточнюйте"


def _enqueue_catalog_link(chat_id, update_id, *, page_path, text):
    url = _site_url(page_path)
    markup = {"inline_keyboard": [[{"text": "Відкрити на сайті", "url": url}]]}
    return _enqueue_reply(chat_id, update_id, f"{text}\n{escape(url)}", reply_markup=markup)


def _enqueue_area_selection(chat_id, update_id, label, max_area):
    products = (
        CatalogProduct.objects.public().filter(is_in_stock=True).select_related("brand").prefetch_related("prices")
    )
    if max_area is None:
        products = products.filter(recommended_area_m2__gt=50)
        catalog_path = f"{reverse('catalog')}?area_min=51&stock=in_stock"
    else:
        products = products.filter(recommended_area_m2__lte=max_area)
        catalog_path = f"{reverse('catalog')}?area_max={max_area}&stock=in_stock"

    products = list(products.order_by("recommended_area_m2", "name")[:5])
    if not products:
        _enqueue_catalog_link(
            chat_id,
            update_id,
            page_path=reverse("catalog"),
            text=f"На жаль, зараз немає моделей {escape(label)} в наявності. Перегляньте повний каталог:",
        )
        return

    lines = [f"<b>Добірка для приміщення {escape(label)}</b>", ""]
    for product in products:
        product_url = _site_url(reverse("conditioner_detail", kwargs={"slug": product.slug}))
        area = f"до {product.recommended_area_m2} м²" if product.recommended_area_m2 else "площа не вказана"
        lines.append(
            f'• <a href="{escape(product_url, quote=True)}">{escape(product.name)}</a> — {_format_price(product)}, {area}'
        )
    markup = {"inline_keyboard": [[{"text": "Усі моделі за параметрами", "url": _site_url(catalog_path)}]]}
    _enqueue_reply(chat_id, update_id, "\n".join(lines), reply_markup=markup)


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


def _notify_managers_of_new_lead(lead):
    """Enqueue a manager-facing lead alert through the outbox; Telegram HTTP
    delivery happens only via the worker, never synchronously from the
    webhook request."""
    username_part = f"@{lead.telegram_username}" if lead.telegram_username else "не вказано"
    full_name = lead.full_name or "Не вказано"
    message_text = lead.message or "-"
    admin_url = _site_url(reverse("admin:service_botlead_change", args=[lead.id]))
    text = (
        f"🆕 <b>Нова консультація №{lead.id}</b>\n"
        f"Клієнт: {escape(full_name)}\n"
        f"Telegram: {escape(username_part)} / ID {lead.telegram_user_id}\n"
        f"Запит: {escape(message_text)}\n"
        f"Створено: {escape(lead.created_at.strftime('%d.%m.%Y %H:%M'))}\n\n"
        f'Відкрити в адмінці: <a href="{escape(admin_url, quote=True)}">{escape(admin_url)}</a>'
    )
    return enqueue_telegram_notification("bot_lead_created", f"bot-lead-created:{lead.id}", text)


def _create_bot_lead(user_id, username, full_name, intent, text):
    lead = BotLead.objects.create(
        telegram_user_id=user_id,
        telegram_username=username or "",
        full_name=full_name or "",
        intent=intent,
        message=text,
    )
    _notify_managers_of_new_lead(lead)
    return lead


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

        is_manager = _is_admin(user_id)
        if text.startswith("/"):
            command_token, *arguments = text.split()
            command = command_token[1:].split("@", 1)[0].lower()
            if command in {"start", "help"}:
                if is_manager:
                    _enqueue_manager_menu(chat_id, update_id, welcome=command == "start")
                else:
                    _enqueue_customer_menu(chat_id, update_id, welcome=command == "start")
                return
        else:
            command = ""
            arguments = []

        if is_manager:
            status = MANAGER_STATUS_LABELS.get(text)
            if status:
                rows = _list_by_status(status)
                if not rows:
                    _enqueue_reply(
                        chat_id,
                        update_id,
                        "Заявок за цим статусом немає. Оберіть іншу дію в меню нижче.",
                        reply_markup=MANAGER_MENU_MARKUP,
                    )
                else:
                    list_text, list_markup = _build_order_list_reply(rows)
                    _enqueue_reply(chat_id, update_id, list_text, reply_markup=list_markup)
                return
            if not text.startswith("/"):
                _enqueue_reply(chat_id, update_id, "Оберіть дію з робочого меню.", reply_markup=MANAGER_MENU_MARKUP)
                return

        text_lower = text.lower()
        if text_lower == "хочу консультацію":
            lead = _create_bot_lead(user_id, username, full_name, BotLead.INTENT_CONSULT, text)
            _enqueue_reply(chat_id, update_id, f"Дякуємо! Лід #{lead.id} на консультацію прийнято.")
            return
        if text == PICK_MODEL_LABEL:
            _enqueue_reply(
                chat_id,
                update_id,
                "Оберіть максимальну площу приміщення — покажу актуальні моделі в наявності.",
                reply_markup=AREA_PICKER_MARKUP,
            )
            return
        if text in AREA_OPTIONS:
            max_area, label = AREA_OPTIONS[text]
            _enqueue_area_selection(chat_id, update_id, label, max_area)
            return
        if text == CATALOG_LABEL:
            _enqueue_catalog_link(
                chat_id,
                update_id,
                page_path=reverse("catalog"),
                text="Актуальний каталог кондиціонерів:",
            )
            return
        if text == SERVICE_LABEL:
            _enqueue_catalog_link(
                chat_id,
                update_id,
                page_path=reverse("service"),
                text="Монтаж, чистка, діагностика та ремонт кондиціонерів:",
            )
            return
        if text == MAIN_MENU_LABEL:
            _enqueue_customer_menu(chat_id, update_id)
            return

        if not text.startswith("/"):
            return

        if not is_manager:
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
            _enqueue_reply(
                chat_id,
                update_id,
                "Заявок за цим статусом немає. Оберіть іншу дію в меню нижче.",
                reply_markup=MANAGER_MENU_MARKUP,
            )
            return

        list_text, list_markup = _build_order_list_reply(rows)
        _enqueue_reply(chat_id, update_id, list_text, reply_markup=list_markup)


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


@staff_member_required
def manager_take_order(request, order_type, order_id):
    """One-click "Взяти в роботу" for a manager opening a Telegram deep link.
    Assigns the current staff user and redirects to the admin change page, so
    inline callback_query handling is not required for this common action."""
    model = ORDER_MODEL_MAP.get(order_type)
    if model is None:
        return HttpResponseBadRequest("Unknown order type.")
    order = get_object_or_404(model, id=order_id)
    transition_order(order, ORDER_STATUS_IN_PROGRESS, manager=request.user, actor=request.user, source="telegram")
    return redirect(_order_admin_url(order_type, order))
