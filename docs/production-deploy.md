# Production deployment runbook

## Before the first deployment

1. Create `.env.microservices` and `.env.frontend` from their examples. Generate a unique secret for every placeholder; never reuse a local-preview token.
2. Put the gateway behind a real HTTPS edge (Cloudflare Tunnel/Proxy in Full strict mode or a reverse proxy with a valid certificate). Set `ALLOWED_HOSTS`, `SITE_URL`, `CSRF_TRUSTED_ORIGINS`, and `SECURE_PROXY_SSL_HEADER_ENABLED=True` when TLS terminates before the gateway.
3. Store `.env.*` outside git and restrict their file permissions to the deploy user.
4. Create an encrypted off-host backup destination. A Docker named volume is persistence, not a backup.

## Release procedure

```powershell
git fetch --tags
git checkout <approved-release-tag>
docker compose build
docker compose run --rm backend python manage.py migrate --noinput
docker compose run --rm backend python manage.py collectstatic --noinput
docker compose up -d
docker compose ps
```

Run the automated gate before every release:

```powershell
.\venv\Scripts\python.exe manage.py check
.\venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\venv\Scripts\python.exe manage.py test --settings=ks_klimat_kh.test_settings
.\venv\Scripts\ruff.exe check .
.\venv\Scripts\ruff.exe format --check .
.\venv\Scripts\bandit.exe -r . -x migrations,venv,staticfiles,media
```

Run `pip-audit -r requirements.txt` in Linux CI or the Docker build environment; the local Windows tool can fail before scanning because of console encoding.

## Backup and restore verification

Create a backup daily and copy it to encrypted off-host storage:

```powershell
.\scripts\backup_postgres.ps1 -BackupDirectory D:\secure-backups\ks-klimat
.\scripts\backup_media.ps1 -BackupDirectory D:\secure-backups\ks-klimat
```

The database dump and media backup must be retained as one backup set. Move media to versioned S3-compatible object storage when a single Docker host is no longer appropriate.

At least monthly, restore a copy to an isolated environment:

```powershell
.\scripts\restore_postgres.ps1 -BackupFile D:\secure-backups\ks-klimat\ks-klimat-postgres-YYYYMMDD-HHMMSS.dump -ConfirmRestore
```

Never run restore against live production without a maintenance window and a fresh backup made immediately before the operation.

## Smoke checks after deployment

1. Confirm `https://<domain>/healthz/` is HTTP 200 and HTTP redirects to HTTPS.
2. Create one test order from the catalog and verify it appears in Django admin.
3. Confirm the manager receives exactly one Telegram notification with a full URL.
4. Change the order status and inspect the immutable status history.
5. Check `docker compose logs --since 10m worker scheduler telegram_bot` for errors.
6. Check the admin `Notification outbox` for pending or failed notifications.

## Rollback

1. Put the gateway into maintenance mode or stop it.
2. Deploy the previous approved tag: `git checkout <previous-tag>` then `docker compose up -d --build`.
3. If a migration is incompatible with the previous release, restore the pre-deploy backup only after confirming the target database and maintenance window.
4. Repeat smoke checks before reopening public traffic.
