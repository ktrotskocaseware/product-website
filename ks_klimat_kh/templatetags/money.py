from django import template

from ks_klimat_kh.money import format_uah

register = template.Library()
register.filter("uah", format_uah)
