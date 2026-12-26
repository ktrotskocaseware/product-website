# Architecture

## Project layout
- ks_klimat_kh/: Django project (settings, urls, wsgi/asgi, base templates)
- catalog/: product catalog app
- service/: service and homepage app
- company_info/: single-row contact info app
- media/: uploaded images and assets

## Settings highlights
- Django version: see requirements.txt
- Installed apps: catalog, service, company_info, ks_klimat_kh
- Templates: project-level templates in ks_klimat_kh/templates and app templates via APP_DIRS
- Static files: Django app finders discover each app's `static/` directory; production assets are collected into `STATIC_ROOT`
- Media: MEDIA_ROOT=media, MEDIA_URL=/media/
- Whitenoise is enabled for static file serving

## Request flow
- Root URL conf: ks_klimat_kh/urls.py
- Default route redirects to /service/home/

## Production deployment

`docker-compose.yml` runs the whole project as one Django image: `web`,
`worker` and `scheduler` behind Caddy, with PostgreSQL and Redis. This is the
recommended setup, see [production-deploy.md](production-deploy.md).

## Optional split-service deployment

`docker-compose.split.yml` divides the same code into separate services. It is
not needed at the current size, and nothing else depends on it. Run it with
`docker compose --env-file .env.microservices -f docker-compose.split.yml up -d --build`
behind a proxy that terminates HTTPS:

- `gateway` is the only public container. It routes public pages to `frontend`,
  `/admin/` to `backend`, and Telegram webhooks to `telegram_bot`.
- `frontend` serves the existing server-rendered customer experience. It is an
  independently deployable boundary while the UI is gradually moved to a
  standalone API client.
- `backend` hosts Django Admin and the private internal API. It has no published
  port and is reachable only from the private Docker network.
- `telegram_bot` is a minimal WSGI gateway. It verifies both Telegram secrets,
  then forwards the raw update to `backend` with `X-Internal-Service-Token`.
  It also executes backend-issued notification commands and reports `sent` or
  `failed` status back to the backend; it never owns order state. It keeps a
  small durable SQLite delivery ledger (`TELEGRAM_LEDGER_PATH`, mounted on the
  `telegram_ledger_data` volume) keyed by the notification id and creation time so a retried
  command — issued with a fresh `lease_token` after the service-report
  callback to `backend` failed or timed out — never calls the Telegram API a
  second time for a notification it already delivered; it only retries the
  report.
- `worker` independently sends outbox notifications, so Telegram API failures
  cannot interrupt checkout or customer pages.
- `scheduler` runs `send_order_reminders` in a restart-safe, non-overlapping
  loop.
- PostgreSQL and Redis have no public ports.
- `frontend` reads its configuration from a separate, smaller env file than
  `backend`/`worker`/`scheduler`/`telegram_bot`, so it never holds the
  Telegram bot token, the Telegram service token, or the internal service
  token. It still connects to PostgreSQL with full read/write credentials
  because it creates `ConditionerOrder`/`ServiceOrder`/`Review` rows directly
  as part of the current SSR checkout and review flows. Moving those writes
  behind a `backend`-owned write API is the prerequisite for giving `frontend`
  a read-only PostgreSQL role instead; until then, narrowing its DB grants
  would break checkout, so this stays a documented next step rather than a
  change made in this pass.
- Uploaded media is stored on the `media_data` named volume, mounted
  read-write into `frontend`/`backend` (where `ImageField` uploads happen) and
  read-only into `gateway`, which serves `/media/` directly via an Nginx
  `alias`. `DEFAULT_FILE_STORAGE` remains overridable through the environment
  (`ks_klimat_kh/settings.py`), so switching to an S3-compatible backend later
  needs no code change, only removing the volume mounts and the Nginx
  `/media/` location once object storage takes over.

The next extraction step is replacing frontend's direct Django data access with
versioned `/api/v1/` endpoints. The first contract is a read-only public product
API (`/api/v1/products/` and `/api/v1/products/<slug>/`) with a deliberately
small response schema and no personal data. Only this safe product data is
available through the gateway; internal APIs remain private. The current
boundary is intentionally staged so the live checkout is not rewritten in one
risky deployment.

## Data storage
- SQLite database for local development (db.sqlite3), PostgreSQL in production
- Media files stored under media/ (images, logos, catalog photos)
- Service orders keep normalized line items with historical name/price snapshots
- Telegram delivery uses a database outbox with expiring worker leases

## Admin
- company_info uses a singleton pattern and custom admin rules to prevent multiple records
