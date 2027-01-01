#!/usr/bin/env bash
# Replaces the database with a backup. See DEVELOPMENT.md.
#
# Usage: scripts/restore.sh <backup.dump>
# CAIRN_DB and CAIRN_BACKUP_DIR work as for backup.sh.
set -euo pipefail

[ $# -eq 1 ] && [ -s "$1" ] || { echo "Usage: $0 <backup.dump>" >&2; exit 1; }
file="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
cd "$(dirname "$0")/.."

# CAIRN_ENV_FILE=.env.production points this at production
compose() { docker compose ${CAIRN_ENV_FILE:+--env-file "$CAIRN_ENV_FILE"} "$@"; }

in_db() {
    compose exec -T db bash -c 'export PGPASSWORD="$POSTGRES_PASS" PGHOST=localhost PGUSER="$POSTGRES_USER"; "$@"' _ "$@"
}

# Calls that need no input get none, or they would swallow the name typed below
main_db="$(compose exec -T db printenv POSTGRES_DBNAME </dev/null)"
db="${CAIRN_DB:-$main_db}"
fresh="${db}_restore_tmp"

in_db pg_restore --list <"$file" >/dev/null || { echo "$file isn't a readable backup." >&2; exit 1; }

echo "This replaces everything in the database '$db' with $file."
printf "Type the database name to go on: "
read -r answer || answer=""
[ "$answer" = "$db" ] || { echo "That isn't the database name, so nothing was changed." >&2; exit 1; }

echo "Taking a safety backup first..."
CAIRN_DB="$db" CAIRN_LABEL=prerestore scripts/backup.sh </dev/null

restart=""
cleanup() {
    in_db dropdb --if-exists --force --maintenance-db=postgres "$fresh" </dev/null >/dev/null 2>&1 || true
    if [ -n "$restart" ]; then compose start backend </dev/null; fi
}
trap cleanup EXIT

# Loaded beside the old one first, so a bad file leaves the database as it was
in_db dropdb --if-exists --force --maintenance-db=postgres "$fresh" </dev/null
in_db createdb --maintenance-db=postgres -T template0 "$fresh" </dev/null
# Without pg_cron, which the database image adds, Ometto doesn't use, and Postgres allows
# only in a database with the original name
in_db bash -c '
    dump="$(mktemp)"; trap "rm -f $dump $dump.list" EXIT
    cat >"$dump"
    pg_restore --list "$dump" | grep -vE "EXTENSION (- )?pg_cron|(TABLE DATA|SEQUENCE SET) cron " >"$dump.list"
    pg_restore --exit-on-error --no-owner -L "$dump.list" -d "$1" "$dump"
' _ "$fresh" <"$file"

# The backend only uses the main database
if [ "$db" = "$main_db" ] && [ -n "$(compose ps -q --status running backend </dev/null)" ]; then
    restart=yes
    compose stop backend </dev/null
fi
in_db dropdb --if-exists --force --maintenance-db=postgres "$db" </dev/null
# Should this fail, the restored data is in $fresh, so don't let cleanup drop it
trap 'if [ -n "$restart" ]; then echo "The restored data is in $fresh. Rename it to $db before starting the backend." >&2; fi' EXIT
in_db psql -q -v ON_ERROR_STOP=1 -d postgres -c "ALTER DATABASE \"$fresh\" RENAME TO \"$db\"" </dev/null
trap - EXIT
if [ -n "$restart" ]; then compose start backend </dev/null; fi
echo "Restored $db from $file"
