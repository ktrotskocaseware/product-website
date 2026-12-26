from uuid import uuid4

from django import template
from django.utils.html import format_html

from ks_klimat_kh.submissions import TOKEN_FIELD

register = template.Library()


@register.simple_tag
def submission_token():
    return format_html('<input type="hidden" name="{}" value="{}">', TOKEN_FIELD, uuid4())
