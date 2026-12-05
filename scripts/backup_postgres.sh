#!/bin/sh
set -eu
umask 077

: "${PGHOST:?}"
: "${PGUSER:?}"
: "${PGDATABASE:?}"
: "${PGPASSWORD:?}"
BACKUP_RETENTION_DAYS=${BACKUP_RETENTION_DAYS:-14}
BACKUP_DIR=${BACKUP_DIR:-/backups}
case "$BACKUP_RETENTION_DAYS" in
  ''|*[!0-9]*) echo 'BACKUP_RETENTION_DAYS must be a positive integer' >&2; exit 1 ;;
esac
[ "$BACKUP_RETENTION_DAYS" -ge 1 ] || { echo 'BACKUP_RETENTION_DAYS must be positive' >&2; exit 1; }
case "$#:${1:-}" in 0:|1:--once) ;; *) echo 'Usage: backup_postgres.sh [--once]' >&2; exit 2 ;; esac
mkdir -p "$BACKUP_DIR"

backup_once() (
  set -e
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  batch="yandu-${stamp}"
  staging=$(mktemp -d "$BACKUP_DIR/.yandu-XXXXXX")
  trap 'rm -rf "$staging"' EXIT
  trap 'exit 1' HUP INT TERM
  pg_dump --format=custom --no-owner --no-privileges --file="$staging/$batch.dump"
  pg_restore --list "$staging/$batch.dump" >/dev/null
  set -- "$batch.dump"
  if [ -n "${APP_DATA_DIR:-}" ]; then
    for dir in uploads chat-uploads feedback-uploads; do
      [ -d "$APP_DATA_DIR/$dir" ] && [ ! -L "$APP_DATA_DIR/$dir" ] || {
        echo 'Image directory missing or unsafe; backup is incomplete' >&2
        exit 1
      }
    done
    COPYFILE_DISABLE=1 tar -czf "$staging/$batch.uploads.tar.gz" -C "$APP_DATA_DIR" uploads chat-uploads feedback-uploads
    tar -tzf "$staging/$batch.uploads.tar.gz" >/dev/null
    set -- "$@" "$batch.uploads.tar.gz"
  fi
  (cd "$staging" && sha256sum "$@" > "$batch.sha256")
  # Consumers use the manifest as the completion marker. A collision cannot
  # replace a file that an older manifest already authenticates.
  for file in "$@" "$batch.sha256"; do
    ln "$staging/$file" "$BACKUP_DIR/$file"
  done
  find "$BACKUP_DIR" -maxdepth 1 -type f -name 'yandu-*.sha256' -mtime "+${BACKUP_RETENTION_DAYS}" -delete
  find "$BACKUP_DIR" -maxdepth 1 -type f \( -name 'yandu-*.dump' -o -name 'yandu-*.uploads.tar.gz' \) -mtime "+${BACKUP_RETENTION_DAYS}" -delete
  echo "Backup complete: $batch.sha256"
)

while :; do
  backup_once
  [ "${1:-}" != --once ] || exit 0
  sleep 86400
done
