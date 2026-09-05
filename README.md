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
    Scheduler[send_order_reminders] --> Outbox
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

## Split-service deployment

The repository includes a Docker Compose topology with a public gateway, an SSR
frontend service, private backend/admin API, isolated Telegram webhook gateway,
an outbox worker, a reminder scheduler, PostgreSQL and Redis. Copy
`.env.microservices.example` to `.env.microservices` (used by `backend`,
`worker`, `scheduler`, and `telegram_bot`) and `.env.frontend.example` to
`.env.frontend` (used only by `frontend`), supply unique secrets, then run:

```bash
docker compose up --build
```

Only the gateway exposes a host port (`8080` by default). PostgreSQL, Redis,
the backend internal API, worker and scheduler are on a private Docker
network. Telegram must use
`https://your-domain.example/telegram/webhook/<secret>/`; it is checked both by
the URL secret and Telegram's secret header. The bot forwards verified updates
to the backend using a separate internal service token.

`frontend` gets its own, smaller env file: it still writes orders and reviews
directly to PostgreSQL for the current SSR implementation, so it needs a
working database connection, but it must never hold the Telegram bot token,
the Telegram service token, or the internal service token, since it never
talks to Telegram or the internal APIs that those protect. See
[docs/architecture.md](docs/architecture.md) for the plan to move frontend to
a read-only database role once its write paths move behind the backend API.

For the release sequence, HTTPS requirements, backup/restore verification and rollback procedure, use [docs/production-deploy.md](docs/production-deploy.md).

### Static and media files

`collectstatic --noinput` runs automatically each time `frontend` or `backend`
starts, so the production image never depends on a `staticfiles/` directory
being present in the git checkout or Docker build context (excluded via
`.dockerignore`); WhiteNoise then serves the freshly collected files from
inside each Django process.

Uploaded media (`ImageField` uploads under `MEDIA_ROOT`) is written to the
named Docker volume `media_data`, shared by `frontend` and `backend`, and the
`gateway` Nginx container mounts the same volume read-only to serve `/media/`
directly. This keeps uploads durable across container restarts and rebuilds
without requiring object storage for a first production deployment. Set
`DEFAULT_FILE_STORAGE` to a S3-compatible backend when you outgrow a single
Docker host; `ks_klimat_kh/settings.py` already reads it from the environment,
so no code changes are required, only replacing the volume-based setup with a
`django-storages` backend and updating `deploy/nginx/default.conf` to stop
serving `/media/` locally.

### Reminder scheduler

The `scheduler` service runs `python manage.py send_order_reminders` in a
simple `while true; do ...; sleep $SCHEDULER_INTERVAL_SECONDS; done` loop
(default interval: 900 seconds / 15 minutes, configurable via
`SCHEDULER_INTERVAL_SECONDS`). The loop body runs to completion before the
next sleep, so a restart or a slow run can never overlap with another run of
the same command. If the container restarts, Compose's restart policy simply
starts the loop again; because `send_order_reminders` is idempotent per order
(it only notifies orders whose reminder timestamp is still unset), a restart
mid-cycle cannot double-send a reminder. Watch its stdout (`docker compose
logs -f scheduler`) for the `Reminders sent: N` line to confirm it is running;
no separate health check is needed since it only touches the database and the
notification outbox, never Telegram directly.

## Environment Variables

Copy `.env.example` and set values for the target environment. Production must set:

- `DEBUG=False`
- `DJANGO_ENV=production`
- `SECRET_KEY`
- `ALLOWED_HOSTS`
- `SITE_URL=https://...`
- `DB_ENGINE=django.db.backends.postgresql`
- `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT`
- `REDIS_URL`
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
.\venv\Scripts\bandit.exe -r . -x migrations,venv,staticfiles,media
.\venv\Scripts\pip-audit.exe -r requirements.txt
git diff --check
```

## Operations

- Web process: `gunicorn ks_klimat_kh.wsgi`
- Outbox worker: `python manage.py process_notification_outbox`
- Reminder scheduler: `python manage.py send_order_reminders`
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

This fetches USD/EUR cash rates from PrivatBank's public, no-auth API (`api.privatbank.ua`) and updates the two `ExchangeRate` rows — it never invents a number: on any network or parsing failure it leaves existing rates untouched and exits with an error. In split-service deployment this runs on a schedule via the `exchange_rate_updater` service (default: every 6 hours, `EXCHANGE_RATE_UPDATE_INTERVAL_SECONDS`), which is the only other container besides `telegram_bot` attached to the non-internal `egress` Docker network — every other private-network service (postgres, redis, backend, worker, scheduler) has no internet route at all.

## Deployment Overview

1. Provision PostgreSQL and Redis.
2. Configure production environment variables.
3. Install `requirements.txt`.
4. Run `python manage.py migrate`.
5. Run `python manage.py collectstatic --noinput`.
6. Start the web process.
7. Run `process_notification_outbox` as a worker or scheduled command.
8. Run `send_order_reminders` on a schedule.
9. Configure persistent media/object storage if user uploads must survive deploys.

## Security Notes

- Production fails closed for missing `SECRET_KEY`, empty `ALLOWED_HOSTS`, invalid `SITE_URL`, and missing Redis when rate limiting is enabled.
- Telegram webhook supports `X-Telegram-Bot-Api-Secret-Token`, duplicate `update_id` protection, and asynchronous replies.
- Telegram delivery errors do not block order creation and are retried through the outbox.
- Crashed workers cannot strand notifications indefinitely; expired delivery leases are reclaimed.
- Rate limiting uses authenticated user keys or client IP and only trusts forwarded headers when explicitly enabled.

## SEO

The project provides robots.txt, sitemap.xml, canonical slug URLs, permanent redirects from legacy numeric URLs, Open Graph tags, and safe JSON-LD. Product offers are emitted only when price and currency are available. Out-of-stock public products remain indexable with accurate availability metadata unless business requirements change.

## Screenshots

No verified screenshots are committed yet. Repository owner checklist:

- Add catalog screenshot.
- Add product detail screenshot.
- Add service order screenshot.
- Add admin/order workflow screenshot if it contains no personal data.

## Known Trade-Offs

- The outbox worker and reminder scheduler are intentionally simple, database-backed loops; Celery is not introduced.
- Local development remains SQLite-based.
- Split-service production media persistence uses a named Docker volume served by Nginx; moving to S3-compatible object storage only requires setting `DEFAULT_FILE_STORAGE` and updating the Nginx `/media/` route, no code changes.
- `frontend` still needs read-write PostgreSQL access because it creates orders and reviews directly; a read-only frontend database role is a documented next step, not yet implemented, since it would break checkout today.
- Legacy duplicate reviews are preserved but excluded from active rating/display through `is_superseded`.
- Service order items retain name/price snapshots so later catalog edits do not rewrite order history.
