from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from ks_klimat_kh.validators import validate_phone


class PhoneValidationTests(SimpleTestCase):
    def test_common_ukrainian_formats_are_normalized(self):
        for value in (
            "(067) 123-45-67",
            "067.123.45.67",
            "067 123–45–67",
            "80671234567",
            "380671234567",
            "+38 (067) 123-45-67",
        ):
            with self.subTest(value=value):
                self.assertEqual(validate_phone(value), "+380671234567")

    def test_foreign_number_needs_a_plus(self):
        self.assertEqual(validate_phone("+48 501 234 567"), "+48501234567")
        with self.assertRaises(ValidationError):
            validate_phone("48501234567")

    def test_invalid_numbers_are_rejected(self):
        for value in ("", "abc", "123", "+38067123", "067123456", "067+1234567", "٠٦٧١٢٣٤٥٦٧"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                validate_phone(value)
