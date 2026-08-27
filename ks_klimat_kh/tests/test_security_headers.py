from django.test import TestCase, override_settings
from django.urls import reverse


class SecurityHeadersTests(TestCase):
    def test_public_response_has_browser_security_headers(self):
        response = self.client.get(reverse("home"))

        self.assertEqual(
            response.headers["Referrer-Policy"],
            "strict-origin-when-cross-origin",
        )
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("camera=()", response.headers["Permissions-Policy"])
        self.assertIn("microphone=()", response.headers["Permissions-Policy"])

    @override_settings(PERMISSIONS_POLICY="")
    def test_permissions_policy_can_be_disabled(self):
        response = self.client.get(reverse("home"))

        self.assertNotIn("Permissions-Policy", response.headers)
