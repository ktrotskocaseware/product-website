import os
import subprocess
import sys
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from catalog.models import Review
from ks_klimat_kh.rate_limit import get_client_ip
from ks_klimat_kh.tests.factories import create_product
from service.models import BotLead, Order

BEHIND_PROXY = {"USE_X_FORWARDED_FOR": True, "TRUST_PROXY_HEADERS": True}


class ClientIpTests(SimpleTestCase):
    def ip(self, forwarded="", remote="10.0.0.2"):
        return get_client_ip(RequestFactory().get("/", HTTP_X_FORWARDED_FOR=forwarded, REMOTE_ADDR=remote))

    def test_header_is_ignored_without_a_trusted_proxy(self):
        self.assertEqual(self.ip("1.1.1.1"), "10.0.0.2")

    @override_settings(**BEHIND_PROXY)
    def test_forged_entries_are_ignored(self):
        self.assertEqual(self.ip("1.1.1.1, 203.0.113.7"), "203.0.113.7")

    @override_settings(**BEHIND_PROXY, TRUSTED_PROXY_COUNT=2)
    def test_two_proxies(self):
        self.assertEqual(self.ip("1.1.1.1, 203.0.113.7, 10.0.0.5"), "203.0.113.7")

    @override_settings(**BEHIND_PROXY)
    def test_invalid_address_is_not_stored(self):
        self.assertIsNone(self.ip("not-an-ip"))


class LoginProtectionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_admin_login_is_rate_limited(self):
        statuses = [
            self.client.post("/admin/login/", {"username": "admin", "password": "wrong"}).status_code for _ in range(11)
        ]
        self.assertEqual(statuses, [200] * 10 + [429])

    def test_admin_login_still_works(self):
        get_user_model().objects.create_superuser("root", "root@example.com", "s3cret-pass")
        response = self.client.post("/admin/login/?next=/admin/", {"username": "root", "password": "s3cret-pass"})
        self.assertRedirects(response, "/admin/")

    @override_settings(**BEHIND_PROXY)
    def test_forged_header_does_not_bypass_customer_login_limit(self):
        blocked = 0
        for index in range(40):
            response = self.client.post(
                reverse("account_login"),
                {"login": f"user{index}@example.com", "password": "wrong"},
                HTTP_X_FORWARDED_FOR=f"198.51.100.{index}, 203.0.113.7",
            )
            blocked += response.status_code == 429
        self.assertGreater(blocked, 0)

    def test_signup_requires_a_confirmed_email(self):
        data = {"email": "new@example.com", "password1": "s3cret-pass-1", "password2": "s3cret-pass-1"}
        self.client.post(reverse("account_signup"), data)
        self.assertTrue(get_user_model().objects.filter(email="new@example.com").exists())
        self.assertNotIn("_auth_user_id", self.client.session)


@override_settings(ROOT_URLCONF="ks_klimat_kh.backend_urls")
class BackendLoginProtectionTests(TestCase):
    def test_admin_only_service_can_render_the_limit_page(self):
        cache.clear()
        self.addCleanup(cache.clear)
        for _ in range(11):
            response = self.client.post("/admin/login/", {"username": "admin", "password": "wrong"})
        self.assertEqual(response.status_code, 429)


class ContentSecurityPolicyTests(TestCase):
    def test_pages_have_no_inline_scripts(self):
        product = create_product()
        urls = [
            reverse("home"),
            reverse("service"),
            reverse("catalog"),
            reverse("conditioner_detail", args=[product.slug]),
            reverse("account_login"),
            reverse("account_signup"),
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertIn("script-src 'self';", response.headers["Content-Security-Policy"])
                html = response.content.decode()
                self.assertNotIn("<script>", html)
                self.assertNotRegex(html, r"\son[a-z]+=")


class ReviewPrivacyTests(TestCase):
    def test_username_is_not_published(self):
        product = create_product()
        user = get_user_model().objects.create_user("ivan.petrenko", "ivan.petrenko@example.com")
        Review.objects.create(conditioner=product, user=user, text="Чудово", rating=5)
        url = reverse("conditioner_detail", args=[product.slug])
        self.assertNotContains(self.client.get(url), "ivan.petrenko")
        user.first_name = "Іван"
        user.save()
        self.assertContains(self.client.get(url), "Іван")


class OrderAdminTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser("root", "root@example.com", "pass"))
        self.order = Order.objects.create(name="Client", phone="+380671234567", place="Офіс")
        self.url = reverse("admin:service_order_change", args=[self.order.pk])

    def form_data(self):
        form = self.client.get(self.url).context["adminform"].form
        names = ("name", "phone", "place", "status", "admin_comment", "loaded_version")
        return {name: form.initial[name] for name in names} | {"manager": ""}

    def test_stale_form_cannot_overwrite_a_newer_status(self):
        stale = self.form_data()
        Order.objects.filter(pk=self.order.pk).update(
            status="in_progress", updated_at=timezone.now() + timedelta(seconds=1)
        )
        response = self.client.post(self.url, stale | {"admin_comment": "Late"})
        self.assertContains(response, "вже змінили")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "in_progress")

    def list_data(self, model_name):
        """What the browser would send back from the list page unchanged."""
        url = reverse(f"admin:service_{model_name}_changelist")
        response = self.client.get(url)
        formset = response.context["cl"].formset
        data = {field.html_name: field.value() for field in formset.management_form}
        for form in formset:
            data |= {field.html_name: field.value() or "" for field in form}
            self.assertContains(response, f'name="{form["loaded_version"].html_name}"', count=1)
        return url, data | {"_save": "Save"}

    def test_list_edit_does_not_revert_another_manager(self):
        other = Order.objects.create(name="Other", phone="+380671234568", place="Офіс")
        url, data = self.list_data("order")
        Order.objects.filter(pk=self.order.pk).update(status="in_progress")
        row = next(key for key, value in data.items() if key.endswith("-id") and value == other.pk)
        response = self.client.post(url, data | {row.replace("-id", "-status"): "done"})
        self.assertContains(response, "вже змінили")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "in_progress")

    def test_current_list_is_saved(self):
        url, data = self.list_data("order")
        self.assertEqual(self.client.post(url, data | {"form-0-status": "done"}).status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "done")

    def test_lead_edit_does_not_erase_what_the_customer_added(self):
        lead = BotLead.objects.create(telegram_user_id=5, intent=BotLead.INTENT_CONSULT)
        url = reverse("admin:service_botlead_change", args=[lead.pk])
        form = self.client.get(url).context["adminform"].form
        data = {name: form[name].value() or "" for name in form.fields}
        BotLead.objects.filter(pk=lead.pk).update(phone="123", updated_at=timezone.now() + timedelta(seconds=1))
        self.assertContains(self.client.post(url, data | {"status": "in_progress"}), "вже змінили")
        lead.refresh_from_db()
        self.assertEqual(lead.phone, "123")
        self.list_data("botlead")

    def test_current_form_is_saved(self):
        self.assertEqual(self.client.post(self.url, self.form_data() | {"admin_comment": "Ok"}).status_code, 302)
        self.order.refresh_from_db()
        self.assertEqual(self.order.admin_comment, "Ok")


class ProductionDefaultsTests(SimpleTestCase):
    COMPLETE = {
        "DJANGO_ENV": "production",
        "SECRET_KEY": "a-unique-value-used-only-by-this-test",
        "ALLOWED_HOSTS": "example.com",
        "SITE_URL": "https://example.com",
        "DB_ENGINE": "django.db.backends.sqlite3",
        "REDIS_URL": "redis://localhost:6379/0",
        "EMAIL_HOST": "smtp.example.com",
        "DEFAULT_FROM_EMAIL": "shop@example.com",
    }

    def load(self, **overrides):
        keep = {name: os.environ[name] for name in ("PATH", "SYSTEMROOT") if name in os.environ}
        env = keep | self.COMPLETE | overrides
        env = {name: value for name, value in env.items() if value is not None}
        code = "import ks_klimat_kh.settings as s; print('DEBUG', s.DEBUG)"
        return subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30)

    def test_complete_configuration_loads(self):
        result = self.load()
        self.assertIn("DEBUG False", result.stdout, result.stderr)

    def test_missing_environment_name_means_production(self):
        self.assertIn("DEBUG False", self.load(DJANGO_ENV=None).stdout)

    def test_required_settings_fail_closed(self):
        for name in ("SECRET_KEY", "ALLOWED_HOSTS", "SITE_URL", "DB_ENGINE", "REDIS_URL", "EMAIL_HOST"):
            with self.subTest(name=name):
                result = self.load(**{name: None})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(name, result.stderr)
