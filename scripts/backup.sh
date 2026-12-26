#!/usr/bin/env bash
# Save the database and uploaded files of the running production stack.
# Usage: scripts/backup.sh [directory]   (default: ./backups)
# KEEP_DAYS (default 14) controls when old local backups are deleted.
set -euo pipefail
umask 077

cd "$(dirname "$0")/.."
target="${1:-backups}"
keep_days="${KEEP_DAYS:-14}"
name="ks-klimat-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$target"
partial="$(mktemp -d "$target/.partial.XXXXXX")"
trap 'rm -rf "$partial"' EXIT

docker compose exec -T postgres pg_dump -U ks_klimat -d ks_klimat -Fc > "$partial/database.dump"
docker compose exec -T web tar -C /app/media -czf - . > "$partial/media.tar.gz"
# An unreadable dump must fail now, not on the day it is needed.
docker compose exec -T postgres pg_restore --list < "$partial/database.dump" > /dev/null
gzip -t "$partial/media.tar.gz"

mv "$partial" "$target/$name"
trap - EXIT
find "$target" -mindepth 1 -maxdepth 1 -type d -name 'ks-klimat-*' -mtime "+$keep_days" -exec rm -rf {} +
echo "Backup created: $target/$name"
