#!/usr/bin/env bash
# Back up the local-only plan (docs/) outside the repository.
#
# Keeps the newest ten archives by default. Never touches a remote; copying
# the backup directory somewhere safe stays a manual decision (docs/17).
set -euo pipefail

cd "$(dirname "$0")/.."

plan_dir="${KRAKEN_PLAN_DIR:-docs}"
backup_dir="${KRAKEN_PLAN_BACKUP_DIR:-$HOME/kraken-plan-backups}"

if [ ! -d "$plan_dir" ]; then
  echo "backup-plan: no plan directory at $plan_dir" >&2
  exit 1
fi

mkdir -p "$backup_dir"
stamp="$(date +%Y%m%d-%H%M%S)"
archive="$backup_dir/plan-$stamp.tar.gz"
counter=1
while [ -e "$archive" ]; do
  counter=$((counter + 1))
  archive="$backup_dir/plan-$stamp-$counter.tar.gz"
done
tar -czf "$archive" -C "$(dirname "$plan_dir")" "$(basename "$plan_dir")"
ls -1t "$backup_dir"/plan-*.tar.gz | tail -n +11 | while read -r old; do
  rm -f "$old"
done
echo "backup: $archive"
