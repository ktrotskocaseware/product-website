from django.test import SimpleTestCase

from ks_klimat_kh.money import format_uah


class MoneyTests(SimpleTestCase):
    def test_price_format(self):
        self.assertEqual(format_uah("12345.60"), "12\u00a0346\u00a0грн")
        self.assertEqual(format_uah(999), "999\u00a0грн")
