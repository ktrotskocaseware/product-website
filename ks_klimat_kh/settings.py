import json
import os
from pathlib import Path
from urllib.parse import urlparse

from django.core.exceptions import ImproperlyConfigured

# Django 5.2 settings for the KS KLIMAT KH project.
BASE_DIR = Path(__file__).resolve().parent.parent
LOCAL_ENVIRONMENTS = {"local", "development", "dev", "test"}
# manage.py selects "local" by itself. A web server started without DJANGO_ENV
# gets the strict production checks instead of DEBUG and a known SECRET_KEY.
DJANGO_ENV = os.getenv("DJANGO_ENV", "production").lower()
SERVICE_ROLE = os.getenv("SERVICE_ROLE", "monolith").lower()
MICROSERVICES_ENABLED = os.getenv("MICROSERVICES_ENABLED", "False").lower() in ("1", "true", "yes", "on")


def env_bool(name, default="False"):
    return os.getenv(name, default).lower() in ("1", "true", "yes", "on")


def env_int(name, default):
    value = os.getenv(name, str(default))
    try:
        return int(value)
    except ValueError as exc:
        raise ImproperlyConfigured(f"{name} must be an integer.") from exc


def env_list(name, default):
    value = os.getenv(name)
    if value is None:
        return default
    return [item.strip() for item in value.split(",") if item.strip()]


def require_env(name):
    value = os.getenv(name, "").strip()
    if not value:
        raise ImproperlyConfigured(f"{name} environment variable is required.")
    return value


def validate_site_url(value):
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ImproperlyConfigured("SITE_URL must be an absolute HTTPS URL in production.")


DEBUG = env_bool("DEBUG", "True" if DJANGO_ENV in LOCAL_ENVIRONMENTS else "False")
SECRET_KEY = os.getenv("SECRET_KEY", "")
UNSAFE_SECRET_KEYS = {
    "",
    "dev-insecure-secret-key-change-me",
    "django-insecure-change-me",
    "change-me",
}
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-insecure-secret-key-change-me"  # nosec B105
    else:
        raise ImproperlyConfigured("SECRET_KEY environment variable must be set when DEBUG is False.")
if not DEBUG and SECRET_KEY in UNSAFE_SECRET_KEYS:
    raise ImproperlyConfigured("SECRET_KEY is a known unsafe placeholder and cannot be used in production.")

ALLOWED_HOSTS = env_list(
    "ALLOWED_HOSTS",
    [
        "127.0.0.1",
        "localhost",
        "192.168.1.14",
    ]
    if DEBUG
    else [],
)
if not DEBUG and (not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS):
    raise ImproperlyConfigured("ALLOWED_HOSTS must be explicitly set and non-empty in production.")

# Empty by default everywhere: CSRF's Origin check only trusts a request's own
# scheme+host unless explicitly told otherwise here. Needed for the local
# Cloudflare Tunnel preview (a random *.trycloudflare.com subdomain each run)
# and for any other reverse proxy that serves the site under a different
# public hostname than Django itself sees.
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", [])


def load_google_oauth_app(base_dir):
    client_id = os.getenv("GOOGLE_OAUTH2_CLIENT_ID", "")
    secret = os.getenv("GOOGLE_OAUTH2_CLIENT_SECRET", "")
    if client_id and secret:
        return client_id, secret
    secret_file = os.getenv("GOOGLE_OAUTH2_CLIENT_SECRET_FILE", "")
    if not secret_file:
        default_path = base_dir / "secrets" / "google_oauth_client.json"
        if default_path.exists():
            secret_file = str(default_path)
    if secret_file:
        try:
            with open(secret_file, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            web = data.get("web", data)
            client_id = client_id or web.get("client_id", "")
            secret = secret or web.get("client_secret", "")
        except (OSError, json.JSONDecodeError):
            pass
    return client_id, secret


APPS = [
    "catalog",
    "service",
    "ks_klimat_kh",
]

# Application definition
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    "django.contrib.sitemaps",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "company_info",
] + APPS

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "ks_klimat_kh.middleware.SecurityHeadersMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# Limit referrer data sent to other origins while preserving full same-origin
# referrers for analytics and debugging. Disable browser capabilities the site
# does not use, reducing the impact of an injected third-party resource.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
PERMISSIONS_POLICY = (
    "accelerometer=(), autoplay=(), camera=(), geolocation=(), gyroscope=(), "
    "magnetometer=(), microphone=(), payment=(), usb=()"
)

# Everything is served from this site: no CDN, no inline scripts. Product colour
# swatches use inline style attributes. Google is the only external form target.
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data:",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self' https://accounts.google.com",
        "frame-ancestors 'none'",
    ]
)

ROOT_URLCONF = {
    "frontend": "ks_klimat_kh.frontend_urls",
    "backend": "ks_klimat_kh.backend_urls",
}.get(SERVICE_ROLE, "ks_klimat_kh.urls")

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [os.path.join(BASE_DIR, "ks_klimat_kh/templates")],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "django.template.context_processors.media",
                "ks_klimat_kh.context_processors.site_metadata",
                "ks_klimat_kh.context_processors.company_contacts",
            ],
        },
    },
]

WSGI_APPLICATION = "ks_klimat_kh.wsgi.application"


DB_ENGINE = os.getenv("DB_ENGINE", "django.db.backends.sqlite3") if DEBUG else require_env("DB_ENGINE")
if DB_ENGINE == "django.db.backends.sqlite3":
    DB_NAME = os.getenv("DB_NAME", str(BASE_DIR / "db.sqlite3"))
else:
    DB_NAME = require_env("DB_NAME") if not DEBUG else os.getenv("DB_NAME", "")
    if not DEBUG:
        require_env("DB_USER")
        require_env("DB_HOST")

DATABASES = {
    "default": {
        "ENGINE": DB_ENGINE,
        "NAME": DB_NAME,
        "USER": os.getenv("DB_USER", ""),
        "PASSWORD": os.getenv("DB_PASSWORD", ""),
        "HOST": os.getenv("DB_HOST", ""),
        "PORT": os.getenv("DB_PORT", ""),
        "CONN_MAX_AGE": 0 if DB_ENGINE == "django.db.backends.sqlite3" else env_int("DB_CONN_MAX_AGE", 60),
        "CONN_HEALTH_CHECKS": True,
    }
}


AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

LANGUAGE_CODE = "uk"

TIME_ZONE = "Europe/Kyiv"

USE_I18N = True

USE_TZ = True


STATIC_URL = "/static/"

STATIC_ROOT = os.path.join(BASE_DIR, "staticfiles")
STORAGES = {
    "default": {
        "BACKEND": os.getenv("DEFAULT_FILE_STORAGE", "django.core.files.storage.FileSystemStorage"),
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}
WHITENOISE_MANIFEST_STRICT = env_bool("WHITENOISE_MANIFEST_STRICT", "False" if DEBUG else "True")

MEDIA_ROOT = os.path.join(BASE_DIR, "media")
MEDIA_URL = "/media/"

CONSOLE_EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
SMTP_EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", CONSOLE_EMAIL_BACKEND if DEBUG else SMTP_EMAIL_BACKEND)
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", "True")
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "no-reply@localhost")
if not DEBUG:
    # Otherwise password-reset links would be written to the server log.
    if EMAIL_BACKEND == CONSOLE_EMAIL_BACKEND:
        raise ImproperlyConfigured("The console email backend cannot be used in production.")
    if EMAIL_BACKEND == SMTP_EMAIL_BACKEND:
        require_env("EMAIL_HOST")
        require_env("DEFAULT_FROM_EMAIL")

SITE_NAME = os.getenv("SITE_NAME", "KS KLIMAT KH")
SITE_URL = os.getenv("SITE_URL", "")
if not DEBUG:
    SITE_URL = require_env("SITE_URL")
    validate_site_url(SITE_URL)

SITE_ID = 1
LOGIN_URL = "/accounts/login/"
LOGIN_REDIRECT_URL = "/service/home/"
LOGOUT_REDIRECT_URL = "/service/home/"

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_ADAPTER = "ks_klimat_kh.account_adapter.AccountAdapter"
ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION = True
ACCOUNT_LOGIN_ON_PASSWORD_RESET = True

GOOGLE_OAUTH2_CLIENT_ID, GOOGLE_OAUTH2_CLIENT_SECRET = load_google_oauth_app(BASE_DIR)

SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "APP": {
            "client_id": GOOGLE_OAUTH2_CLIENT_ID,
            "secret": GOOGLE_OAUTH2_CLIENT_SECRET,
            "key": "",
        }
    }
}

REDIS_URL = os.getenv("REDIS_URL", "").strip()
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "ks-klimat-local",
    }
}
if REDIS_URL:
    CACHES["default"] = {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": REDIS_URL,
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
        },
    }

RATE_LIMITS = {
    "review": {"limit": 3, "window": 60},
    "conditioner_order": {"limit": 5, "window": 60},
    "service_order": {"limit": 5, "window": 60},
    "home_order": {"limit": 5, "window": 60},
    "admin_login": {"limit": 10, "window": 600},
}
RATE_LIMITING_ENABLED = env_bool("RATE_LIMITING_ENABLED", "True")
if not DEBUG and RATE_LIMITING_ENABLED and not REDIS_URL:
    raise ImproperlyConfigured("REDIS_URL is required in production when rate limiting is enabled.")

LEAD_RESPONSE_TIME_TEXT = os.getenv("LEAD_RESPONSE_TIME_TEXT", "протягом 15 хвилин у робочий час")
HEADER_PHONE = os.getenv("HEADER_PHONE", "")

USE_X_FORWARDED_FOR = env_bool("USE_X_FORWARDED_FOR", "False")
TRUST_PROXY_HEADERS = env_bool("TRUST_PROXY_HEADERS", "False")
# How many of our own reverse proxies append to X-Forwarded-For.
TRUSTED_PROXY_COUNT = env_int("TRUSTED_PROXY_COUNT", 1)
if TRUSTED_PROXY_COUNT < 1:
    raise ImproperlyConfigured("TRUSTED_PROXY_COUNT must be greater than zero.")
TELEGRAM_NOTIFICATIONS_ENABLED = env_bool("TELEGRAM_NOTIFICATIONS_ENABLED", "False")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_ADMIN_CHAT_IDS = env_list("TELEGRAM_ADMIN_CHAT_IDS", [])
TELEGRAM_WEBHOOK_SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
TELEGRAM_WEBHOOK_MAX_BYTES = env_int("TELEGRAM_WEBHOOK_MAX_BYTES", 65536)
NOTIFICATION_OUTBOX_LEASE_SECONDS = env_int("NOTIFICATION_OUTBOX_LEASE_SECONDS", 300)
# The delay doubles up to one hour, so 24 attempts span about 18 hours.
NOTIFICATION_OUTBOX_MAX_ATTEMPTS = env_int("NOTIFICATION_OUTBOX_MAX_ATTEMPTS", 24)
if NOTIFICATION_OUTBOX_MAX_ATTEMPTS <= 0:
    raise ImproperlyConfigured("NOTIFICATION_OUTBOX_MAX_ATTEMPTS must be greater than zero.")
NOTIFICATION_RETENTION_DAYS = env_int("NOTIFICATION_RETENTION_DAYS", 90)
if NOTIFICATION_RETENTION_DAYS <= 0:
    raise ImproperlyConfigured("NOTIFICATION_RETENTION_DAYS must be greater than zero.")
INTERNAL_SERVICE_TOKEN = os.getenv("INTERNAL_SERVICE_TOKEN", "")
SERVICE_COMMANDS_ENABLED = env_bool("SERVICE_COMMANDS_ENABLED", "False")
TELEGRAM_SERVICE_COMMAND_URL = os.getenv("TELEGRAM_SERVICE_COMMAND_URL", "")
TELEGRAM_SERVICE_TOKEN = os.getenv("TELEGRAM_SERVICE_TOKEN", "")
if MICROSERVICES_ENABLED and SERVICE_ROLE == "backend" and not INTERNAL_SERVICE_TOKEN:
    raise ImproperlyConfigured("INTERNAL_SERVICE_TOKEN is required for the backend microservice.")
if (
    MICROSERVICES_ENABLED
    and SERVICE_ROLE == "backend"
    and (not TELEGRAM_SERVICE_COMMAND_URL or not TELEGRAM_SERVICE_TOKEN)
):
    raise ImproperlyConfigured("Telegram service command URL and token are required for the backend microservice.")

if not DEBUG:
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", "True")
    # Called over plain HTTP inside the container network; proxies do not expose /internal/.
    SECURE_REDIRECT_EXEMPT = [r"^healthz/$", r"^internal/"]
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = env_int("SECURE_HSTS_SECONDS", 31536000)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", "False")
    SECURE_HSTS_PRELOAD = env_bool("SECURE_HSTS_PRELOAD", "False")

# Always an explicit opt-in via the env var, in production or not: a reverse
# proxy that terminates TLS (Cloudflare Tunnel in local preview, a real proxy
# in production) must tell Django the original request was HTTPS, or
# request.is_secure()/request.scheme is wrong and secure cookies, redirects,
# and CSRF's own-origin check silently break.
if env_bool("SECURE_PROXY_SSL_HEADER_ENABLED", "False"):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "console": {
            "format": "%(levelname)s %(asctime)s %(name)s %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "console",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": os.getenv("DJANGO_LOG_LEVEL", "INFO"),
    },
    "loggers": {
        "django.security": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}


# Default primary key field type
# https://docs.djangoproject.com/en/4.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
