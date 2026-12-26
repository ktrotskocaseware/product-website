from io import StringIO

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from catalog import product_specs
from ks_klimat_kh.tests.factories import create_product, unsaved_product


def with_cooling(name, value, **fields):
    return unsaved_product(name, specs={"capacity_cooling": value}, **fields)


class ProductSpecsTests(SimpleTestCase):
    def test_supplier_notations(self):
        for name, value, expected in (
            ("GWH09AVC", "2.7", "2,7 кВт"),
            ("SIH-24BIT", "7,1 / 7,8", "7,1 кВт"),
            ("CH-S18FTX", "5,30 (1,20-7,20)", "5,3 кВт"),
            ("ICC-36HR", "3.6-10.5-12.8 кВт", "10,5 кВт"),
            ("MCD-24HRDN1", "1.20-8.21 кВт", "1,2–8,21 кВт"),
            ("SRK25ZS-W", "900 - 3100", "0,9–3,1 кВт"),
        ):
            with self.subTest(value=value):
                self.assertEqual(str(product_specs.cooling_power(with_cooling(name, value))), expected)

    def test_implausible_values_are_left_out(self):
        for name, value in (
            ("GUD100G/A-T", "1.86"),  # 10 kW by the name: a shifted row.
            ("SIH-12BIM", "5,3 / 5,3"),
            ("RC", "Пульт підключається до серій ZSX"),
            ("RC", "220"),
            ("RC", "8.0-2.0"),
            ("RC", ""),
        ):
            with self.subTest(value=value):
                self.assertIsNone(product_specs.cooling_power(with_cooling(name, value)))

    def test_area_taken_from_the_minimum_of_a_range_is_corrected(self):
        product = with_cooling("MCD-24HRDN1", "1.20-8.21 кВт", brand="Midea", recommended_area_m2=10)
        self.assertEqual(product_specs.field_updates(product), {"power_btu": 24000, "recommended_area_m2": 70})

    def test_kilowatt_index_is_not_read_as_btu(self):
        product = unsaved_product("PLA-M60EA", brand="Mitsubishi", recommended_area_m2=160)
        self.assertEqual(product_specs.field_updates(product), {"recommended_area_m2": 60})

    def test_plausible_values_are_kept(self):
        product = with_cooling("GWH09AVC", "2.7", recommended_area_m2=30, power_btu=9000)
        self.assertEqual(product_specs.field_updates(product), {})

    def test_area_is_not_guessed_for_building_systems(self):
        vrf = unsaved_product("PUHY-P200", brand="Mitsubishi", specs={"source_product_type": "vrf"})
        hydro = unsaved_product("EHST30D", brand="Mitsubishi", series="Hydro Box with HEX")
        for product in (vrf, hydro):
            self.assertNotIn("recommended_area_m2", product_specs.field_updates(product))

    def test_country_and_energy_class(self):
        product = unsaved_product("X", specs={"country": "Thailand", "seer_scop": "7,0(А++)/4.0(А+)"})
        self.assertEqual(product_specs.field_updates(product), {"country": "Таїланд", "energy_class": "A++"})


class EnrichCatalogTests(TestCase):
    def test_enrich_command_changes_nothing_without_apply(self):
        product = create_product("GWH09", specs={"capacity_cooling": "2.7"})
        call_command("enrich_catalog", stdout=StringIO())
        product.refresh_from_db()
        self.assertIsNone(product.power_btu)
        call_command("enrich_catalog", "--apply", stdout=StringIO())
        product.refresh_from_db()
        self.assertEqual((product.power_btu, product.recommended_area_m2), (9000, 25))
