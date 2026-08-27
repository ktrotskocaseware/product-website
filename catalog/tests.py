from django.core.exceptions import ValidationError
from django.forms import modelform_factory
from django.test import TestCase

from .models import Color


class ColorValidationTests(TestCase):
    def test_accepts_strict_six_digit_hex_color(self):
        color = Color(name="Білий", hash="#FfFfFf")

        color.full_clean()

    def test_model_validation_rejects_css_injection(self):
        color = Color(name="Небезпечний", hash="red;display:none")

        with self.assertRaises(ValidationError) as context:
            color.full_clean()

        self.assertIn("hash", context.exception.message_dict)

    def test_model_form_rejects_non_hex_color(self):
        color_form = modelform_factory(Color, fields=("name", "hash"))

        form = color_form(data={"name": "Некоректний", "hash": "#fff"})

        self.assertFalse(form.is_valid())
        self.assertIn("hash", form.errors)

    def test_color_may_be_unspecified(self):
        color = Color(name="Без кольору", hash=None)

        color.full_clean()
