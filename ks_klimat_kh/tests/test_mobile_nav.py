from django.test import TestCase
from django.urls import reverse


class MobileNavAccessibilityTests(TestCase):
    def test_nav_toggle_exposes_expected_and_controls_the_menu(self):
        response = self.client.get(reverse("home"))
        html = response.content.decode()

        self.assertIn('id="nav-toggle"', html)
        self.assertIn('aria-controls="primary-nav-menu"', html)
        self.assertIn('aria-expanded="false"', html)
        self.assertIn('id="primary-nav-menu"', html)

    def test_header_js_is_loaded(self):
        response = self.client.get(reverse("home"))

        # ManifestStaticFilesStorage fingerprints filenames in production.  The
        # rendered URL must therefore be asserted by its stable asset path,
        # rather than an unhashed development filename.
        self.assertContains(response, "js/header")
