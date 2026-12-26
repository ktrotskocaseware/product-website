import json
import re
from http.client import HTTPException
from urllib import request
from urllib.error import HTTPError

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse


class Command(BaseCommand):
    help = "Tell Telegram to deliver bot messages to this site (SITE_URL)."

    def handle(self, *args, **options):
        token = settings.TELEGRAM_BOT_TOKEN
        secret = settings.TELEGRAM_WEBHOOK_SECRET
        if not token or not settings.SITE_URL.startswith("https://"):
            raise CommandError("TELEGRAM_BOT_TOKEN and an https:// SITE_URL are required.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,256}", secret):
            raise CommandError("TELEGRAM_WEBHOOK_SECRET must be 16-256 characters: letters, digits, _ and -.")
        path = reverse("telegram_webhook", kwargs={"secret": secret})
        payload = {
            "url": f"{settings.SITE_URL.rstrip('/')}{path}",
            "secret_token": secret,
            "allowed_updates": ["message"],
        }
        req = request.Request(
            f"https://api.telegram.org/bot{token}/setWebhook",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        # Error texts must not include the URL, which contains the bot token.
        try:
            with request.urlopen(req, timeout=10) as response:  # nosec B310
                accepted = json.loads(response.read().decode("utf-8")).get("ok") is True
        except HTTPError as exc:
            raise CommandError(f"Telegram rejected the request: HTTP {exc.code}.") from None
        except (OSError, HTTPException, ValueError) as exc:
            raise CommandError(f"Cannot reach Telegram: {type(exc).__name__}.") from None
        if not accepted:
            raise CommandError("Telegram did not accept the webhook.")
        self.stdout.write(self.style.SUCCESS(f"Webhook is set for {settings.SITE_URL}"))
