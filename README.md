# KS KLIMAT KH

Django-based product catalog and service ordering platform with Telegram notifications, Google OAuth, SEO support, and reliable background delivery.

## Features

- Product catalog with filters, comparison, canonical slug URLs, reviews, ratings, and JSON-LD.
- Conditioner, home, and service order forms.
- Database-backed Telegram notification outbox with retryable, lease-protected delivery.
- Fast asynchronous Telegram webhook replies through the same outbox.
- Customer Telegram menu with `/start`, `/help`, consultation, catalogue/service links, and live model selection by room area.
- Reminder scheduler for unaccepted orders and post-completion service reminders.
- Google OAuth through `django-allauth`.
- Sitemap, robots.txt, canonical metadata, Open Graph, and custom error pages.
- Production-oriented settings validation, Redis-backed rate limiting, WhiteNoise static assets, and health check.

## Technology Stack

- Python 3.11
- Django 5.2
- SQLite for local development
- PostgreSQL for production
- Redis for production rate limiting/cache
- WhiteNoise for static assets
- django-allauth for OAuth
- Ruff, Bandit, pip-audit, coverage

## Architecture

```mermaid
flowchart LR
    User[Користувач] --> Django[Django web app]
    Django --> Catalog[catalog app]
    Django --> Service[service app]
    Django --> DB[(SQLite/PostgreSQL)]
    Django --> Cache[(Redis in production)]
    Django --> Outbox[(NotificationOutbox)]
    Worker[process_notification_outbox] --> Outbox
    Worker --> Telegram[Telegram Bot API]
    Scheduler[run_scheduler] --> Outbox
```

## Local Setup

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements-dev.txt
copy .env.example .env
.\venv\Scripts\python.exe manage.py migrate
.\venv\Scripts\python.exe manage.py runserver
```

Local development may use SQLite, local-memory cache, local media, and disabled Telegram.

## Public preview from your computer

For a temporary public test without deploying to a hosting provider, install
`Cloudflare.cloudflared` with winget and run:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start_local_preview.ps1
```

The script applies pending migrations, starts Django on `127.0.0.1:8000`,
starts a five-second notification-outbox loop, and prints an HTTPS
`trycloudflare.com` URL. Keep that terminal and the computer running while the
preview is in use. The URL changes whenever the tunnel restarts.

To exercise Telegram end-to-end, copy `.env.local-preview.example` to `.env`
and fill in `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ADMIN_CHAT_IDS`, and
`TELEGRAM_WEBHOOK_SECRET`. The script reads this ignored file and configures
the webhook automatically. Never commit `.env` or share the generated preview
link publicly.

To stop the local Django server, worker and tunnel explicitly, run:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\stop_local_preview.ps1
```

The repeatable manual checks for the public URL, admin workflow and Telegram
are in [docs/local-preview-qa.md](docs/local-preview-qa.md).

## Production deployment

```bash
cp .env.production.example .env   # fill in the values
docker compose build web
docker compose up -d
```

This starts Caddy with automatic HTTPS, the Django site, the notification
worker, the scheduler, PostgreSQL and Redis on one server. Moving existing data,
Telegram, backups, updates and rollback are described in
[docs/production-deploy.md](docs/production-deploy.md).

Static files are collected into the image and served by WhiteNoise. Uploaded
images live in the `media_data` volume and are served by Caddy.

A variant with separate public, admin and Telegram services is kept in
`docker-compose.split.yml`; see [docs/architecture.md](docs/architecture.md). It
adds operational work without a benefit at the current size.

## Environment Variables

Local development uses `.env.example`, the server uses `.env.production.example`. `manage.py` selects the local environment by default; any other entry point without `DJANGO_ENV` is treated as production. Production must set:

- `DEBUG=False`
- `DJANGO_ENV=production`
- `SECRET_KEY`
- `ALLOWED_HOSTS`
- `SITE_URL=https://...`
- `DB_ENGINE=django.db.backends.postgresql`
- `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`
- `REDIS_URL`
- `EMAIL_HOST`, `DEFAULT_FROM_EMAIL` (registration requires a confirmed email address)
- behind a proxy: `SECURE_PROXY_SSL_HEADER_ENABLED`, `USE_X_FORWARDED_FOR`, `TRUST_PROXY_HEADERS` and the number of proxies in `TRUSTED_PROXY_COUNT`
- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ADMIN_CHAT_IDS`, `TELEGRAM_WEBHOOK_SECRET` when Telegram is enabled

## Database And Migrations

```powershell
.\venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\venv\Scripts\python.exe manage.py migrate
```

Existing completed orders are backfilled with `completed_at = updated_at`. Existing duplicate reviews are preserved by marking older rows as `is_superseded=True`, then enforcing one active review per user/product.

## Tests And Quality

```powershell
.\venv\Scripts\python.exe manage.py check
.\venv\Scripts\python.exe manage.py test --settings=ks_klimat_kh.test_settings
.\venv\Scripts\python.exe manage.py collectstatic --noinput
.\venv\Scripts\ruff.exe check .
.\venv\Scripts\ruff.exe format --check .
.\venv\Scripts\bandit.exe -c pyproject.toml -r .
.\venv\Scripts\pip-audit.exe -r requirements.txt
git diff --check
```

## Operations

- Web process: `gunicorn ks_klimat_kh.wsgi`
- Outbox worker: `python manage.py process_notification_outbox --loop 5`
- Scheduler: `python manage.py run_scheduler` runs reminders every 15 minutes, exchange rates every 6 hours and `cleanup_personal_data` daily (finished notifications older than `NOTIFICATION_RETENTION_DAYS`, 90 by default)
- Recalculate the stored UAH prices: `python manage.py refresh_catalog_prices`
- Convert EMF/WMF product photos to WebP (Windows only): `python manage.py convert_metafile_images`
- Register the bot webhook: `python manage.py set_telegram_webhook`
- Copy `SITE_URL` to account emails: `python manage.py configure_site`
- Catalog data quality audit: `python manage.py audit_catalog_data` (add `--warnings` for non-blocking issues, `--json` for machine-readable output, `--strict` to exit non-zero in CI when errors exist)
- Static assets: `python manage.py collectstatic --noinput`
- Health check: `/healthz/` checks only the Django web process.

The Django admin includes localized order workflows, "assign to me" actions, SLA-oriented filters, and an immutable status-change audit log.

### Catalog pricing in mixed currencies

Product prices are imported in whatever currency the source data uses (UAH, USD, or EUR). To keep catalog sorting, filtering, and price comparisons meaningful across currencies, every non-UAH price is converted to UAH using an admin-managed exchange rate (Django admin → **Курси валют**). The original catalog/product/API/Telegram displays always show the converted UAH price first, with the real original-currency price shown alongside in parentheses when it differs from UAH — the original number is never hidden or replaced. A foreign price with no configured rate is never guessed at: it is excluded from price sorting (sorts last) and flagged by `audit_catalog_data` as a warning until an admin sets the rate.

Rates can be entered manually in the admin, or kept current automatically with:

```powershell
python manage.py update_exchange_rates
```

This fetches USD/EUR cash rates from PrivatBank's public, no-auth API (`api.privatbank.ua`) and updates the two `ExchangeRate` rows — it never invents a number: on any network or parsing failure it leaves existing rates untouched and exits with an error. In production the scheduler runs it every 6 hours.

Only retail prices are public. A product that has only dealer, gross or wholesale prices is shown as "Ціну уточнюйте", and those amounts are never published on the site, in the API or in structured data.

## Security Notes

- Production fails closed for missing `SECRET_KEY`, empty `ALLOWED_HOSTS`, invalid `SITE_URL`, and missing Redis when rate limiting is enabled.
- Telegram webhook requires both the secret in its address and `X-Telegram-Bot-Api-Secret-Token`, and has duplicate `update_id` protection, and asynchronous replies.
- Telegram delivery errors do not block order creation and are retried through the outbox.
- Crashed workers cannot strand notifications indefinitely; expired delivery leases are reclaimed.
- Rate limiting, including the admin login, uses authenticated user keys or client IP. Forwarded headers are trusted only when enabled, and only the entries added by our own proxies.
- A Content-Security-Policy allows scripts only from the site's own files, so templates must not contain inline scripts or event attributes.

## SEO

The project provides robots.txt, sitemap.xml, canonical slug URLs, permanent redirects from legacy numeric URLs, Open Graph tags, and safe JSON-LD. Product offers are emitted only when price and currency are available. Brand pages (`/catalog/?company=...`) and catalog pages have their own canonical address and are indexed; other filter combinations are not. Out-of-stock public products remain indexable with accurate availability metadata unless business requirements change.

## Screenshots

No verified screenshots are committed yet. Repository owner checklist:

- Add catalog screenshot.
- Add product detail screenshot.
- Add service order screenshot.
- Add admin/order workflow screenshot if it contains no personal data.

## Known Trade-Offs

- The outbox worker and reminder scheduler are intentionally simple, database-backed loops; Celery is not introduced.
- Local development remains SQLite-based.
- Production keeps uploaded media in a Docker volume on one server; `DEFAULT_FILE_STORAGE` can select object storage later.
- Legacy duplicate reviews are preserved but excluded from active rating/display through `is_superseded`.
- Service order items retain name/price snapshots so later catalog edits do not rewrite order history.
