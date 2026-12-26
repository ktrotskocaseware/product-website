import json
from html import escape
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponseBadRequest, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt

from catalog.models import CatalogProduct, ConditionerOrder
from ks_klimat_kh.models import TelegramUpdate, get_telegram_manager_chat_ids
from ks_klimat_kh.money import format_uah
from ks_klimat_kh.order_status import ORDER_STATUS_DONE, ORDER_STATUS_IN_PROGRESS, ORDER_STATUS_NEW, transition_order
from ks_klimat_kh.telegram_notify import enqueue_telegram_notification
from service.models import BotLead, Order, ServiceOrder

KYIV_TIMEZONE = ZoneInfo("Europe/Kyiv")
MAX_MESSAGE_LENGTH = 4096
MAX_LISTED_PER_TYPE = 5
MAX_SHOWN_TEXT = 500
MAX_LEAD_MESSAGE_LENGTH = 2000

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
        [{"text": "До 25 м²"}, {"text": "26-35 м²"}],
        [{"text": "36-50 м²"}, {"text": "Понад 50 м²"}],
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
    "До 25 м²": (None, 25, "до 25 м²"),
    "26-35 м²": (26, 35, "26-35 м²"),
    "36-50 м²": (36, 50, "36-50 м²"),
    "Понад 50 м²": (51, None, "понад 50 м²"),
}

CONTACT_MARKUP = {
    "keyboard": [[{"text": "Поділитися номером", "request_contact": True}], [{"text": MAIN_MENU_LABEL}]],
    "resize_keyboard": True,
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
        f"Товар/послуга: {escape(_shorten(_order_subject(prefix, order)))}",
    ]
    address = getattr(order, "address", "")
    if address:
        lines.append(f"Адреса: {escape(address)}")
    lines.append(
        f"Створено: {escape(timezone.localtime(order.created_at, KYIV_TIMEZONE).strftime('%d.%m.%Y %H:%M'))} "
        f"({_age_text(order)} тому)"
    )
    return "\n".join(lines)


def _list_by_status(status):
    """Return (rows, total): a few rows of every type, so that a long queue of
    one type cannot push the others out of the message."""
    rows = []
    total = 0
    ordering = ("created_at", "pk") if status == ORDER_STATUS_NEW else ("-created_at", "-pk")
    sources = [(prefix, model.objects.filter(status=status)) for prefix, model in ORDER_MODEL_MAP.items()]
    if status == ORDER_STATUS_NEW:
        sources.append(("lead", BotLead.objects.filter(status=BotLead.STATUS_NEW)))
    for prefix, queryset in sources:
        total += queryset.count()
        rows.extend((prefix, obj) for obj in queryset.order_by(*ordering)[:MAX_LISTED_PER_TYPE])
    return rows, total


def _shorten(text, limit=MAX_SHOWN_TEXT):
    """Keep the end, where the latest addition is. Applied before escaping,
    which can make the text up to six times longer."""
    text = text or "-"
    return text if len(text) <= limit else f"…{text[-limit:]}"


def _lead_admin_url(lead):
    return _site_url(reverse("admin:service_botlead_change", args=[lead.id]))


def _format_lead_block(lead, title="Консультація"):
    return (
        f"<b>{title} №{lead.id}</b>\n"
        f"Клієнт: {escape(lead.full_name or 'Не вказано')}\n"
        f"Telegram: {escape('@' + lead.telegram_username if lead.telegram_username else 'не вказано')} "
        f"/ ID {lead.telegram_user_id}\n"
        f"Телефон: {escape(lead.phone or 'не вказано')}\n"
        f"Запит: {escape(_shorten(lead.message))}\n"
        f"Створено: {timezone.localtime(lead.created_at, KYIV_TIMEZONE).strftime('%d.%m.%Y %H:%M')}"
    )


def _build_order_list_reply(rows, total):
    """Keep whole blocks and reserve room for the omission count."""
    blocks = []
    keyboard_rows = []
    for prefix, order in rows:
        block = _format_lead_block(order) if prefix == "lead" else _format_order_block(prefix, order)
        candidate = "\n\n".join([*blocks, block])
        suffix = f"\n\nПоказано {len(blocks) + 1} із {total}"
        if len(candidate + suffix) > MAX_MESSAGE_LENGTH:
            break
        blocks.append(block)
        url = _lead_admin_url(order) if prefix == "lead" else _order_admin_url(prefix, order)
        buttons = [{"text": f"№{order.id} Відкрити в адмінці", "url": url}]
        if prefix != "lead" and order.status == ORDER_STATUS_NEW:
            buttons.append({"text": f"№{order.id} Взяти в роботу", "url": _order_take_url(prefix, order)})
        keyboard_rows.append(buttons)
    text = "\n\n".join(blocks)
    if len(blocks) < total:
        text += f"\n\nПоказано {len(blocks)} із {total}"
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
        text = f"{prefix}{format_uah(product.primary_price_uah)}"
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


def _enqueue_area_selection(chat_id, update_id, label, min_area, max_area):
    products = (
        CatalogProduct.objects.public().filter(is_in_stock=True).select_related("brand").prefetch_related("prices")
    )
    catalog_path = reverse("catalog", urlconf="ks_klimat_kh.urls") + "?"
    if min_area is not None:
        products = products.filter(recommended_area_m2__gte=min_area)
        catalog_path += f"area_min={min_area}&"
    if max_area is not None:
        products = products.filter(recommended_area_m2__lte=max_area)
        catalog_path += f"area_max={max_area}&"
    catalog_path += "stock=in_stock"
    ordering = "recommended_area_m2" if max_area is None else "-recommended_area_m2"
    products = list(products.order_by(ordering, "name")[:5])
    if not products:
        _enqueue_catalog_link(
            chat_id,
            update_id,
            page_path=reverse("catalog", urlconf="ks_klimat_kh.urls"),
            text=f"На жаль, зараз немає моделей {escape(label)} в наявності. Перегляньте повний каталог:",
        )
        return

    lines = [f"<b>Добірка для приміщення {escape(label)}</b>", ""]
    for product in products:
        product_url = _site_url(
            reverse("conditioner_detail", kwargs={"slug": product.slug}, urlconf="ks_klimat_kh.urls")
        )
        area = f"до {product.recommended_area_m2} м²" if product.recommended_area_m2 else "площа не вказана"
        lines.append(
            f'• <a href="{escape(product_url, quote=True)}">{escape(product.name)}</a> '
            f"— {_format_price(product)}, {area}"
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


def _notify_managers_of_new_lead(lead, update_id=None):
    title = "🆕 Нова консультація" if update_id is None else "Доповнення консультації"
    admin_url = _lead_admin_url(lead)
    text = f'{_format_lead_block(lead, title)}\n\n<a href="{escape(admin_url, quote=True)}">Відкрити в адмінці</a>'
    event = "bot_lead_created" if update_id is None else "bot_lead_updated"
    key = f"bot-lead-created:{lead.id}" if update_id is None else f"bot-lead-updated:{lead.id}:{update_id}"
    return enqueue_telegram_notification(event, key, text)


def _save_bot_lead(user_id, username, full_name, text, update_id, *, consultation=False, phone=None):
    lead = BotLead.objects.select_for_update().filter(telegram_user_id=user_id, status=BotLead.STATUS_NEW).first()
    created = lead is None
    if created:
        lead = BotLead(telegram_user_id=user_id, intent=BotLead.INTENT_CONSULT)
    lead.telegram_username = username or ""
    lead.full_name = full_name or ""
    if text and (created or not consultation):
        lead.message = "\n".join(filter(None, [lead.message, text]))[-MAX_LEAD_MESSAGE_LENGTH:]
    if phone is not None:
        lead.phone = phone[:32]
    lead.save()
    if created or not consultation or phone is not None:
        _notify_managers_of_new_lead(lead, None if created else update_id)
    return lead


def _handle_contact(chat_id, update_id, sender, contact, full_name):
    if contact.get("user_id") != sender["id"]:
        _enqueue_reply(chat_id, update_id, "Будь ласка, поділіться власним номером.", reply_markup=CONTACT_MARKUP)
        return
    _save_bot_lead(
        sender["id"], sender.get("username", ""), full_name, "", update_id, phone=contact.get("phone_number", "")
    )
    _enqueue_reply(chat_id, update_id, "Дякуємо! Ваш номер збережено.", reply_markup=CUSTOMER_MENU_MARKUP)


def _enqueue_order_list(chat_id, update_id, status):
    rows, total = _list_by_status(status)
    if not rows:
        _enqueue_reply(
            chat_id,
            update_id,
            "Заявок за цим статусом немає. Оберіть іншу дію в меню нижче.",
            reply_markup=MANAGER_MENU_MARKUP,
        )
        return
    text, markup = _build_order_list_reply(rows, total)
    _enqueue_reply(chat_id, update_id, text, reply_markup=markup)


def _handle_manager_message(chat, update_id, text, command, arguments):
    chat_id = chat["id"]
    statuses = {"new": ORDER_STATUS_NEW, "in_progress": ORDER_STATUS_IN_PROGRESS, "done": ORDER_STATUS_DONE}
    status = MANAGER_STATUS_LABELS.get(text) or statuses.get(command)
    if (status or command == "assign") and chat.get("type", "private") != "private":
        _enqueue_reply(chat_id, update_id, "Ця дія доступна лише в приватному чаті.")
    elif status:
        _enqueue_order_list(chat_id, update_id, status)
    elif command == "assign":
        _handle_assign(chat_id, update_id, arguments)
    elif text.startswith("/"):
        _enqueue_reply(chat_id, update_id, "Доступні команди: /new, /in_progress, /done, /assign.")
    else:
        _enqueue_reply(chat_id, update_id, "Оберіть дію з робочого меню.", reply_markup=MANAGER_MENU_MARKUP)


def _handle_customer_message(chat_id, update_id, sender, full_name, text):
    if text.lower() == "хочу консультацію":
        lead = _save_bot_lead(sender["id"], sender.get("username", ""), full_name, text, update_id, consultation=True)
        _enqueue_reply(
            chat_id, update_id, f"Дякуємо! Лід #{lead.id} на консультацію прийнято.", reply_markup=CONTACT_MARKUP
        )
    elif text == PICK_MODEL_LABEL:
        _enqueue_reply(
            chat_id,
            update_id,
            "Оберіть площу приміщення — покажу актуальні моделі в наявності.",
            reply_markup=AREA_PICKER_MARKUP,
        )
    elif text in AREA_OPTIONS:
        min_area, max_area, label = AREA_OPTIONS[text]
        _enqueue_area_selection(chat_id, update_id, label, min_area, max_area)
    elif text in {CATALOG_LABEL, SERVICE_LABEL}:
        is_catalog = text == CATALOG_LABEL
        _enqueue_catalog_link(
            chat_id,
            update_id,
            page_path=reverse("catalog" if is_catalog else "service", urlconf="ks_klimat_kh.urls"),
            text="Актуальний каталог кондиціонерів:"
            if is_catalog
            else "Монтаж, чистка, діагностика та ремонт кондиціонерів:",
        )
    elif text == MAIN_MENU_LABEL or text in MANAGER_STATUS_LABELS or text == "Поділитися номером":
        _enqueue_customer_menu(chat_id, update_id)
    elif text.startswith("/"):
        _enqueue_reply(chat_id, update_id, "Команди доступні лише адміну.")
    else:
        _save_bot_lead(sender["id"], sender.get("username", ""), full_name, text, update_id)
        _enqueue_reply(chat_id, update_id, "Дякуємо! Ваш запит передано менеджеру.", reply_markup=CONTACT_MARKUP)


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
        text = (message.get("text") or message.get("caption") or "").strip()
        if not chat_id or not user_id:
            return
        full_name = " ".join(filter(None, [sender.get("first_name", ""), sender.get("last_name", "")])).strip()
        is_manager = _is_admin(user_id)
        if not is_manager and chat.get("type", "private") != "private" and not text.startswith("/"):
            return  # Ordinary group conversation is not a request to the shop.
        if message.get("contact") and not is_manager:
            _handle_contact(chat_id, update_id, sender, message["contact"], full_name)
            return
        if not text:
            if not is_manager:  # A voice message, photo or sticker without words.
                _enqueue_reply(
                    chat_id,
                    update_id,
                    "Напишіть, будь ласка, ваш запит текстом або поділіться номером телефону.",
                    reply_markup=CONTACT_MARKUP,
                )
            return
        command, arguments = "", []
        if text.startswith("/"):
            token, *arguments = text.split()
            command = token[1:].split("@", 1)[0].lower()
        if command in {"start", "help"}:
            menu = _enqueue_manager_menu if is_manager else _enqueue_customer_menu
            menu(chat_id, update_id, welcome=command == "start")
        elif is_manager:
            _handle_manager_message(chat, update_id, text, command, arguments)
        else:
            _handle_customer_message(chat_id, update_id, sender, full_name, text)


@csrf_exempt
def telegram_webhook(request, secret):
    if not settings.TELEGRAM_NOTIFICATIONS_ENABLED:
        return HttpResponseForbidden("Telegram integration disabled.")
    expected_secret = settings.TELEGRAM_WEBHOOK_SECRET
    header_secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not expected_secret or not (
        constant_time_compare(header_secret, expected_secret) and constant_time_compare(secret, expected_secret)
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
    """Confirm a new order before assigning it to the current manager."""
    model = ORDER_MODEL_MAP.get(order_type)
    if model is None:
        return HttpResponseBadRequest("Unknown order type.")
    opts = model._meta
    if not request.user.has_perm(f"{opts.app_label}.change_{opts.model_name}"):
        raise PermissionDenied
    if request.method == "POST":
        with transaction.atomic():
            order = get_object_or_404(model.objects.select_for_update(), id=order_id)
            if order.status == ORDER_STATUS_NEW:
                transition_order(
                    order, ORDER_STATUS_IN_PROGRESS, manager=request.user, actor=request.user, source="telegram"
                )
            else:
                messages.warning(request, f"Заявка вже має статус: {order.get_status_display()}.")
        return redirect(_order_admin_url(order_type, order))
    order = get_object_or_404(model, id=order_id)
    context = {**admin.site.each_context(request), "title": "Взяти в роботу", "order": order, "opts": opts}
    return render(request, "admin/take_order.html", context)
