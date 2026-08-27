# Architecture

## Project layout
- ks_klimat_kh/: Django project (settings, urls, wsgi/asgi, base templates)
- catalog/: product catalog app
- service/: service and homepage app
- company_info/: single-row contact info app
- media/: uploaded images and assets

## Settings highlights
- Django version in requirements.txt: 5.2.16
- Installed apps: catalog, service, company_info, ks_klimat_kh
- Templates: project-level templates in ks_klimat_kh/templates and app templates via APP_DIRS
- Static files: Django app finders discover each app's `static/` directory; production assets are collected into `STATIC_ROOT`
- Media: MEDIA_ROOT=media, MEDIA_URL=/media/
- Whitenoise is enabled for static file serving

## Request flow
- Root URL conf: ks_klimat_kh/urls.py
- Default route redirects to /service/home/

## Split-service deployment

`docker-compose.yml` provides a safe migration path from the modular monolith:

- `gateway` is the only public container. It routes public pages to `frontend`,
  `/admin/` to `backend`, and Telegram webhooks to `telegram_bot`.
- `frontend` serves the existing server-rendered customer experience. It is an
  independently deployable boundary while the UI is gradually moved to a
  standalone API client.
- `backend` hosts Django Admin and the private internal API. It has no published
  port and is reachable only from the private Docker network.
- `telegram_bot` is a minimal WSGI gateway. It verifies both Telegram secrets,
  then forwards the raw update to `backend` with `X-Internal-Service-Token`.
- `worker` independently sends outbox notifications, so Telegram API failures
  cannot interrupt checkout or customer pages.
- PostgreSQL and Redis have no public ports.

The next extraction step is replacing frontend's direct Django data access with
versioned `/api/v1/` endpoints. The current boundary is intentionally staged so
the live checkout is not rewritten in one risky deployment.

## Data storage
- SQLite database: db.sqlite3
- Media files stored under media/ (images, logos, catalog photos)
- Service orders keep normalized line items with historical name/price snapshots
- Telegram delivery uses a database outbox with expiring worker leases

## Admin
- company_info uses a singleton pattern and custom admin rules to prevent multiple records
