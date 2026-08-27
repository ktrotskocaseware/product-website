"""Settings used by the test suite.

Tests render templates directly from source and must not depend on a manifest
created by a previous ``collectstatic`` run. Production continues to use the
hashed WhiteNoise manifest storage configured in ``settings.py``.
"""

from . import settings as base_settings
from .settings import *  # noqa: F403

STORAGES = {
    **base_settings.STORAGES,
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}

# CI loads the production configuration to validate its required environment,
# but request tests use Django's in-process HTTP client rather than HTTPS.
SECURE_SSL_REDIRECT = False
SITE_URL = ""
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "ks-klimat-tests",
    }
}

# Password strength is covered by Django itself; use a fast deterministic
# hasher so application tests do not spend most of their runtime on PBKDF2.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
