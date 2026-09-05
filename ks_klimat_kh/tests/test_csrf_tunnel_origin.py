"""Regression test for a real bug hit while testing Google OAuth login through
the local Cloudflare Tunnel preview: Django saw the request as plain HTTP
(no trusted proxy header), while the browser's actual Origin header was
https://<random>.trycloudflare.com, so Django's CSRF "Origin checking failed"
check rejected the request with 403 before it ever reached the view.
"""

from django.test import Client, TestCase, override_settings
from django.urls import reverse

TUNNEL_HOST = "example-preview.trycloudflare.com"
TUNNEL_ORIGIN = f"https://{TUNNEL_HOST}"


class CsrfTunnelOriginTests(TestCase):
    def _post_login_from_tunnel(self):
        client = Client(enforce_csrf_checks=True)
        # No secure=True: mirrors Django not being told the real connection
        # (terminated by Cloudflare) was HTTPS, exactly as in local preview
        # when SECURE_PROXY_SSL_HEADER is not configured/trusted.
        get_response = client.get(reverse("account_login"), HTTP_HOST=TUNNEL_HOST)
        csrf_token = get_response.cookies["csrftoken"].value
        return client.post(
            reverse("account_login"),
            {"login": "someone@example.com", "password": "wrong-password", "csrfmiddlewaretoken": csrf_token},
            HTTP_HOST=TUNNEL_HOST,
            HTTP_ORIGIN=TUNNEL_ORIGIN,
        )

    @override_settings(ALLOWED_HOSTS=[TUNNEL_HOST])
    def test_reproduces_the_reported_bug_without_trusted_origins(self):
        response = self._post_login_from_tunnel()

        self.assertEqual(response.status_code, 403)

    @override_settings(ALLOWED_HOSTS=[TUNNEL_HOST], CSRF_TRUSTED_ORIGINS=["https://*.trycloudflare.com"])
    def test_wildcard_trusted_origin_fixes_it(self):
        response = self._post_login_from_tunnel()

        # No longer rejected at the CSRF/Origin layer; the wrong password
        # re-renders the login form (200), it does not 403.
        self.assertNotEqual(response.status_code, 403)
        self.assertEqual(response.status_code, 200)
