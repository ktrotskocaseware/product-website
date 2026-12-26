from importlib import import_module

from django.apps import apps
from django.test import TestCase

from ks_klimat_kh.tests.factories import create_product


class AccessoryMigrationTests(TestCase):
    def test_remotes_and_dehumidifiers_leave_the_catalog(self):
        remote = create_product("RC-E5", brand="Mitsubishi Heavy", product_type="air_conditioner_set")
        dryer = create_product("CFO-16P", brand="Sinclair", recommended_area_m2=160)
        same_name = create_product("SWM-03", brand="Other")
        import_module("catalog.migrations.0028_move_accessories_out_of_air_conditioners").reclassify(apps, None)
        for product, expected in ((remote, "accessory"), (dryer, "other"), (same_name, "air_conditioner")):
            product.refresh_from_db()
            self.assertEqual(product.product_type, expected)
        self.assertIsNone(dryer.recommended_area_m2)
