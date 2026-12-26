from django.conf import settings
from django.utils.html import format_html

from company_info.models import CompanyInfo
from ks_klimat_kh.context_processors import format_phone_for_display_and_tel

DUPLICATE_SUBMISSION_MESSAGE = "Цю заявку ми вже отримали. Менеджер зв'яжеться з вами."


def build_order_confirmation_message(order_id):
    """A concrete, non-generic confirmation shown after a successful order:
    the order number, the configured response-time expectation, and a
    call-now fallback, so the customer never sees a made-up SLA."""
    response_time_text = getattr(settings, "LEAD_RESPONSE_TIME_TEXT", "")
    contacts = CompanyInfo.objects.first()
    raw_phone = contacts.phone.strip() if contacts and contacts.phone else getattr(settings, "HEADER_PHONE", "")
    phone_display, phone_href = format_phone_for_display_and_tel(raw_phone)

    if phone_display:
        return format_html(
            "Заявку №{} отримано.<br>Менеджер зателефонує вам {}.<br>"
            'Потрібно швидше? Зателефонуйте: <a href="tel:{}">{}</a>.',
            order_id,
            response_time_text,
            phone_href,
            phone_display,
        )
    return format_html(
        "Заявку №{} отримано.<br>Менеджер зателефонує вам {}.",
        order_id,
        response_time_text,
    )
