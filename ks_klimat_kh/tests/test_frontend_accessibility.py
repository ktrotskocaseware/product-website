from django.test import TestCase
from django.urls import reverse

from catalog.models import CatalogProduct, Company


class OrderFormAccessibilityTests(TestCase):
    def test_home_order_form_has_labels_and_mobile_input_hints(self):
        response = self.client.get(reverse("home"))

        self.assertContains(response, 'aria-labelledby="home-order-title"')
        self.assertContains(response, '<label for="name">Ваше ім\'я</label>', html=True)
        self.assertContains(response, 'type="tel"')
        self.assertContains(response, 'inputmode="tel"')
        self.assertContains(response, 'autocomplete="tel"')
        self.assertContains(response, "<legend>Тип приміщення</legend>", html=True)

    def test_service_order_form_has_labels_and_autocomplete_hints(self):
        response = self.client.get(reverse("service"))

        self.assertContains(response, 'aria-labelledby="service-order-title"')
        self.assertContains(response, '<label for="address">Адреса</label>', html=True)
        self.assertContains(response, 'autocomplete="street-address"')
        self.assertContains(response, "<legend>Оберіть потрібні послуги</legend>", html=True)

    def test_product_order_form_has_mobile_input_hints(self):
        company = Company.objects.create(name="Test brand")
        product = CatalogProduct.objects.create(
            brand=company,
            name="Accessible AC",
            model="A11Y-1",
            slug="accessible-ac",
            source_key="accessible-ac",
            product_type=CatalogProduct.TYPE_AIR_CONDITIONER,
            description="Test product",
        )

        response = self.client.get(reverse("conditioner_detail", kwargs={"slug": product.slug}))

        self.assertContains(response, 'type="tel"')
        self.assertContains(response, 'inputmode="tel"')
        self.assertContains(response, 'autocomplete="name"')
        self.assertContains(response, 'autocomplete="street-address"')


class FaqAccessibilityTests(TestCase):
    def test_faq_uses_buttons_with_expansion_state_and_answer_relationship(self):
        response = self.client.get(reverse("home"))

        self.assertContains(response, 'class="faq-question"', count=5)
        # 5 FAQ toggles plus the header's mobile nav toggle button.
        self.assertContains(response, 'aria-expanded="false"', count=6)
        self.assertContains(response, 'aria-controls="faq-answer-1"')
        self.assertContains(response, 'id="faq-answer-1" hidden')
