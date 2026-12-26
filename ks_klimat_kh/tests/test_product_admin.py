from decimal import Decimal

from django import forms
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse

from catalog.models import CatalogProduct, Color, Company, ExchangeRate
from ks_klimat_kh.tests.factories import create_product


class FuzzyLimit(int):
    """Lets assertNumQueries check an upper limit."""

    def __eq__(self, other):
        return other <= int(self)

    __hash__ = int.__hash__


class ProductAdminTests(TestCase):
    def setUp(self):
        self.list_url = reverse("admin:catalog_catalogproduct_changelist")
        self.client.force_login(get_user_model().objects.create_superuser("boss", "boss@example.com", "pass"))

    def form_data(self, product=None, prices=(), **values):
        """What a browser would send: the current values of the page plus the edits."""
        url = self.change_url(product) if product else reverse("admin:catalog_catalogproduct_add")
        context = self.client.get(url).context
        form = context["adminform"].form
        data = {}
        for name, field in form.fields.items():
            value = form.get_initial_for_field(field, name)
            if name != "main_image" and value not in (None, False):
                data[name] = [getattr(item, "pk", item) for item in value] if name == "colors" else value
                if isinstance(field.widget, forms.TextInput):
                    data[name] = str(value).replace("\n", "")
        for formset in context["inline_admin_formsets"]:
            prefix = formset.formset.prefix
            data |= {f"{prefix}-TOTAL_FORMS": 0, f"{prefix}-INITIAL_FORMS": 0}
        data["prices-TOTAL_FORMS"] = len(prices)
        for index, (price_type, currency, amount) in enumerate(prices):
            row = {"price_type": price_type, "currency": currency, "amount": amount, "is_current": "on"}
            data |= {f"prices-{index}-{key}": value for key, value in row.items()}
        return url, data | values

    def log_in_with(self, *codenames):
        user = get_user_model().objects.create_user("manager", password="pass", is_staff=True)
        user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
        self.client.force_login(user)

    def change_url(self, product):
        return reverse("admin:catalog_catalogproduct_change", args=[product.pk])

    def save(self, *args, **kwargs):
        url, data = self.form_data(*args, **kwargs)
        return self.client.post(url, data, follow=True)

    def run_action(self, action, *products):
        data = {"action": action, "_selected_action": [product.pk for product in products]}
        return self.client.post(self.list_url, data, follow=True)

    def test_several_products_can_be_added_by_hand(self):
        brand = Company.objects.create(name="GREE")
        for name in ("GWH09", "GWH12"):
            response = self.save(name=name, brand=brand.pk, prices=[("retail", "UAH", "25000")])
            self.assertRedirects(response, self.list_url)
        product = CatalogProduct.objects.get(name="GWH12")
        self.assertEqual((product.model, product.price_uah), ("GWH12", Decimal("25000")))
        self.assertTrue(product.slug.startswith("gree-gwh12-"))
        self.assertContains(self.client.get(reverse("conditioner_detail", args=[product.slug])), "25\u00a0000\u00a0грн")

    def test_specs_are_edited_as_plain_fields(self):
        product = create_product("GWH09", specs={"capacity_cooling": "2.7", "seer_scop": "7.0"})
        self.save(product, refrigerant="R32")
        product.refresh_from_db()
        self.assertEqual(product.specs, {"capacity_cooling": "2.7", "seer_scop": "7.0", "refrigerant": "R32"})

    def test_specs_that_the_site_cannot_show_are_saved_with_a_warning(self):
        product = create_product("GWH24", specs={"capacity_cooling": "7.1"})
        response = self.save(product, capacity_cooling="", capacity_heating="7,5")
        self.assertContains(response, "Сайт не покаже: Обігрів, кВт")
        product.refresh_from_db()
        self.assertEqual(product.specs, {"capacity_cooling": "", "capacity_heating": "7,5"})

    def test_specs_hidden_by_another_edit_are_reported(self):
        product = create_product("GWH24", specs={"capacity_cooling": "7.1", "capacity_heating": "7.5"})
        self.assertNotContains(self.save(product), "Сайт не покаже")
        self.assertContains(self.save(product, capacity_cooling=""), "Сайт не покаже: Обігрів, кВт")

    def test_unreadable_imported_specs_do_not_block_saving(self):
        specs = {"capacity_cooling": "див.\nтаблицю", "refrigerant": None}
        product = create_product("GWH09", specs=specs)
        self.assertRedirects(self.save(product, warranty_months=36), self.list_url)
        product.refresh_from_db()
        self.assertEqual((product.specs, product.warranty_months), (specs, 36))

    def test_emptied_address_and_model_are_filled(self):
        product = create_product("GWH09")
        self.save(product, slug="", model="", name="GWH12")
        saved = CatalogProduct.objects.get(pk=product.pk)
        self.assertEqual((saved.slug, saved.model), (product.slug, "GWH12"))

    def test_manager_is_told_when_customers_do_not_see_the_product_or_price(self):
        product = create_product("GWH09")
        self.assertContains(self.save(product), "«Ціну уточнюйте»")
        self.assertContains(self.save(product, product_type="accessory"), "на сайті його не видно")

    def test_two_current_prices_of_one_kind_are_reported(self):
        product = create_product("GWH09", prices=[("retail", "UAH", "100")])
        self.assertContains(self.save(product, prices=[("retail", "UAH", "150")]), "кілька чинних цін")
        self.assertNotContains(self.save(create_product("GWH12"), prices=[("retail", "UAH", "150")]), "кілька чинних")

    def test_foreign_price_is_shown_in_both_currencies(self):
        ExchangeRate.objects.update_or_create(currency="USD", defaults={"rate_to_uah": "40"})
        create_product("GWH09", prices=[("retail", "USD", "450.00")])
        self.assertContains(self.client.get(self.list_url), "≈ 18\u00a0000\u00a0грн (450 USD)")

    def test_prices_follow_the_main_fields(self):
        page = self.client.get(self.change_url(create_product("GWH09"))).content.decode()
        self.assertLess(page.index("prices-group"), page.index("Характеристики"))
        self.assertEqual(page.count('id="prices-group"'), 1)

    @override_settings(ROOT_URLCONF="ks_klimat_kh.backend_urls")
    def test_page_opens_on_the_backend_without_the_catalog(self):
        product = create_product("GWH09")
        self.assertContains(self.client.get(self.change_url(product)), f"/catalog/{product.slug}/")

    def test_viewer_sees_the_specs(self):
        product = create_product("GWH09", specs={"capacity_cooling": "2.7"})
        self.log_in_with("view_catalogproduct")
        response = self.client.get(self.change_url(product))
        self.assertContains(response, "Потужність охолодження: 2,7 кВт")
        self.assertNotContains(response, "Capacity cooling")

    def test_list_shows_the_customer_price_and_filters(self):
        create_product("Priced", prices=[("retail", "UAH", "25000"), ("dealer", "USD", "400")])
        create_product("Hidden", is_indexable=False)
        self.assertContains(self.client.get(self.list_url), "25\u00a0000\u00a0грн")
        for query, name in (({"price": "no"}, "Hidden"), ({"on_site": "yes"}, "Priced"), ({"on_site": "no"}, "Hidden")):
            with self.subTest(query=query):
                products = self.client.get(self.list_url, query).context["cl"].result_list
                self.assertEqual([product.name for product in products], [name])

    def test_bulk_actions(self):
        product = create_product("GWH09")
        for action, field, value in (
            ("mark_out_of_stock", "is_in_stock", False),
            ("mark_in_stock", "is_in_stock", True),
            ("hide_from_site", "is_public", False),
            ("show_on_site", "is_public", True),
        ):
            with self.subTest(action=action):
                self.run_action(action, product)
                self.assertEqual(getattr(CatalogProduct.objects.get(pk=product.pk), field), value)
        self.assertEqual(LogEntry.objects.filter(object_id=product.pk).count(), 4)
        self.assertGreater(CatalogProduct.objects.get(pk=product.pk).updated_at, product.updated_at)

    def test_show_on_site_activates_and_reports_internal_types(self):
        product = create_product("GWH09", is_active=False)
        remote = create_product("Remote", product_type="accessory")
        self.assertContains(self.run_action("show_on_site", product, remote), "Не видно через тип товару: 1.")
        self.assertTrue(CatalogProduct.objects.get(pk=product.pk).is_public)

    def test_bulk_action_does_not_query_every_product(self):
        products = [create_product(f"GWH{number}") for number in range(30)]
        with self.assertNumQueries(FuzzyLimit(30)):
            self.run_action("mark_out_of_stock", *products)

    def test_copy_is_a_hidden_draft_with_its_own_keys(self):
        source = create_product(
            "GWH09",
            specs={"refrigerant": "R32"},
            prices=[("retail", "UAH", "25000"), ("dealer", "USD", "400")],
            rating_avg=5,
            rating_count=3,
        )
        source.prices.filter(price_type="dealer").update(is_current=False)
        source.colors.add(Color.objects.create(name="Білий"))
        source.images.create(image="side.png")
        source.components.create(component_product=create_product("GWH09/O"), role="outdoor", quantity=2)
        response = self.run_action("make_copy", source)
        copy = CatalogProduct.objects.get(name="GWH09 (копія)")
        self.assertRedirects(response, self.change_url(copy))
        self.assertEqual((copy.specs, copy.price_uah, copy.is_public), (source.specs, Decimal("25000"), False))
        self.assertEqual((copy.rating_avg, copy.rating_count), (None, 0))
        self.assertNotIn(copy.slug, ("", source.slug))
        self.assertEqual([price.price_type for price in copy.prices.all()], ["retail"])
        self.assertEqual([color.name for color in copy.colors.all()], ["Білий"])
        self.assertEqual([image.image.name for image in copy.images.all()], ["side.png"])
        self.assertEqual([(part.role, part.quantity) for part in copy.components.all()], [("outdoor", 2)])
        self.assertEqual(source.prices.count(), 2)

    def test_copy_needs_one_product_and_the_add_permission(self):
        products = [create_product("GWH09"), create_product("GWH12")]
        self.assertContains(self.run_action("make_copy", *products), "Виберіть один товар")
        self.log_in_with("view_catalogproduct", "change_catalogproduct")
        self.run_action("make_copy", products[0])
        self.assertEqual(CatalogProduct.objects.count(), 2)

    def test_replaced_main_photo_leaves_the_gallery(self):
        product = create_product("GWH09", main_image="old.png")
        product.images.create(image="old.png")
        product.images.create(image="other.png")
        self.save(product, **{"main_image-clear": "on"})
        self.assertEqual([image.name for image in CatalogProduct.objects.get(pk=product.pk).photos], ["other.png"])
