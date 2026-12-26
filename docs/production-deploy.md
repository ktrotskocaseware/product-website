# Production deployment runbook

One Linux server (2 GB RAM is enough to start), Docker with the Compose plugin,
and a domain whose DNS **A record already points to the server**. Ports 80 and
443 must be open. Caddy obtains and renews the HTTPS certificate by itself.

```text
Caddy (80/443, HTTPS, /media/) -> web (Django) -> PostgreSQL, Redis
                                  worker    (Telegram notifications)
                                  scheduler (reminders, exchange rates, cleanup)
```

If Cloudflare manages the DNS, use "DNS only" for the record. With the orange
cloud on, Django would see Cloudflare's address instead of the customer's, and
all visitors would share one rate limit.

## 1. First start

```bash
git clone <repository> ks-klimat && cd ks-klimat
cp .env.production.example .env && chmod 600 .env
nano .env                      # DOMAIN, SECRET_KEY, POSTGRES_PASSWORD, EMAIL_*, TELEGRAM_*
docker compose build web       # one image for web, worker, scheduler and migrate
docker compose up -d
docker compose ps -a           # "migrate" exits with code 0, the others keep running
```

Generate a new `SECRET_KEY` with `openssl rand -hex 32`; keys from the git
history are public. A missing required value stops the start with its name in
`docker compose logs migrate`.

## 2. Move the data from the local SQLite database

On the Windows computer, with the local site stopped:

```powershell
.\venv\Scripts\python.exe manage.py migrate
.\venv\Scripts\python.exe manage.py convert_metafile_images
$env:PYTHONUTF8 = "1"
.\venv\Scripts\python.exe manage.py dumpdata --natural-foreign --natural-primary -e contenttypes -e auth.permission -e sessions -e admin.logentry -e ks_klimat_kh.notificationoutbox -e ks_klimat_kh.telegramupdate -o data.json
tar -czf media.tar.gz -C media .
```

`convert_metafile_images` turns EMF photos into WebP and works on Windows only.
`data.json` contains customer data and password hashes: send it with `scp` and
delete both copies afterwards.

On the server. **`flush` deletes everything in the server database**, so do this
only before the first real order:

```bash
docker compose stop caddy web worker scheduler
docker compose run --rm -T web python manage.py flush --noinput
docker compose run --rm -T web python manage.py loaddata --format=json - < data.json
docker compose run --rm -T web python manage.py configure_site
docker compose run --rm -T web tar -C /app/media -xzf - < media.tar.gz
docker compose up -d
rm data.json media.tar.gz
```

Without local data to move, create an administrator instead:
`docker compose exec web python manage.py createsuperuser`.

## 3. Connect Telegram and Google

```bash
docker compose exec web python manage.py set_telegram_webhook
```

A bot has one webhook: this disconnects the local preview from the same bot. Use
a separate bot for local tests.

For Google sign-in, register `https://<DOMAIN>/accounts/google/login/callback/`
as the redirect URI in Google Cloud Console.

## 4. Smoke check

1. `https://<domain>/` opens, and `http://` redirects to it.
2. Order from the catalog and from the services page. Both appear in the admin,
   and every manager gets exactly one Telegram message for each.
3. Register a customer: the confirmation email arrives and its link works.
4. Prices in UAH are shown and are up to date (admin, "Курси валют").
5. `docker compose logs --since 10m web worker scheduler` has no errors, and the
   admin's notification queue has no failed rows.

## 5. Backups

`scripts/backup.sh` saves the database and uploaded files and keeps 14 days.
Run it daily, with `crontab -e`:

```cron
30 3 * * * cd /home/deploy/ks-klimat && scripts/backup.sh >> backups/backup.log 2>&1
```

Create the `backups` directory first. Copy it to another machine or encrypted
storage as well: a backup on the same server does not survive losing the server.

Once a month, restore a copy on a separate machine. Its `.env` must have
`TELEGRAM_NOTIFICATIONS_ENABLED=False`, an empty `TELEGRAM_BOT_TOKEN` and a test
`DOMAIN` (`localhost` is fine). Otherwise the copy sends real reminders to
managers. The restore replaces all current data there:

```bash
docker compose build web && docker compose up -d
scripts/restore.sh backups/ks-klimat-YYYYMMDD-HHMMSS --yes
```

## 6. Update and rollback

```bash
scripts/backup.sh
git pull
docker compose build web
docker compose up -d            # applies migrations before the new version starts
docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile
```

To roll back, check out the previous tag and repeat the last three commands. If
the release changed the database in an incompatible way, check out the tag, run
`docker compose build web` and then `scripts/restore.sh` with the backup made
before the update.

## Environment differences

The PowerShell scripts in `scripts/` do the same backup from a Windows host with
Docker. The optional multi-service variant is described in
[architecture.md](architecture.md).
