#!/usr/bin/env bash
# Replace the production database and uploaded files with a backup.
# Usage: scripts/restore.sh backups/ks-klimat-YYYYMMDD-HHMMSS --yes
set -euo pipefail

cd "$(dirname "$0")/.."
source_dir="${1:?backup directory is required}"
if [[ "${2:-}" != "--yes" ]]; then
    echo "This replaces ALL current data. Repeat the command with --yes to continue." >&2
    exit 1
fi
[[ -f "$source_dir/database.dump" && -f "$source_dir/media.tar.gz" ]] || {
    echo "Not a backup directory: $source_dir" >&2
    exit 1
}

# Check the backup before the current data is touched.
docker compose exec -T postgres pg_restore --list < "$source_dir/database.dump" > /dev/null
gzip -t "$source_dir/media.tar.gz"

trap 'echo "Restore FAILED and the site is stopped. Fix the problem and run the command again." >&2' ERR
docker compose stop caddy web worker scheduler
# A new empty database: tables added by a newer release must not survive.
docker compose exec -T postgres dropdb -U ks_klimat --maintenance-db=postgres --force --if-exists ks_klimat
docker compose exec -T postgres createdb -U ks_klimat --maintenance-db=postgres ks_klimat
docker compose exec -T postgres pg_restore -U ks_klimat -d ks_klimat \
    --no-owner --single-transaction < "$source_dir/database.dump"
docker compose run --rm -T --no-deps web tar -C /app/media -xzf - < "$source_dir/media.tar.gz"
docker compose up -d
trap - ERR
echo "Restored from: $source_dir"
