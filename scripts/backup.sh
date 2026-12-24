#!/usr/bin/env bash
# Dumps the database to ~/cairn-backups. See DEVELOPMENT.md.
#
# CAIRN_DB          database to dump (default: the one docker-compose.yml set up)
# CAIRN_BACKUP_DIR  where to put it
# CAIRN_LABEL       "backup" (old ones are removed) or another word (all are kept)
set -euo pipefail
umask 077

cd "$(dirname "$0")/.."
KEEP=14
dir="${CAIRN_BACKUP_DIR:-$HOME/cairn-backups}"
label="${CAIRN_LABEL:-backup}"

# CAIRN_ENV_FILE=.env.production points this at production
compose() { docker compose ${CAIRN_ENV_FILE:+--env-file "$CAIRN_ENV_FILE"} "$@"; }

# Runs a command in the db container, which already knows the user and password
in_db() {
    compose exec -T db bash -c 'export PGPASSWORD="$POSTGRES_PASS" PGHOST=localhost PGUSER="$POSTGRES_USER"; "$@"' _ "$@"
}

db="${CAIRN_DB:-$(compose exec -T db printenv POSTGRES_DBNAME </dev/null)}"
mkdir -p "$dir"
file="$dir/$db-$label-$(date +%Y%m%d-%H%M%S).dump"
if [ -e "$file" ]; then
    echo "$file already exists. Try again in a second." >&2
    exit 1
fi
partial="$file.partial"
trap 'rm -f "$partial"' EXIT

in_db pg_dump -Fc --no-owner "$db" </dev/null >"$partial"
[ -s "$partial" ] || { echo "The dump is empty." >&2; exit 1; }
in_db pg_restore --list <"$partial" >/dev/null || { echo "The dump can't be read." >&2; exit 1; }
# --list reads only the table of contents, so also read all the data
in_db pg_restore -f /dev/null <"$partial" || { echo "The dump is incomplete." >&2; exit 1; }

chmod 600 "$partial"
mv "$partial" "$file"
echo "Saved $file"

if [ "$label" = backup ]; then
    # The names sort by time. Only files this script named are counted.
    stamp='[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9]'
    old=()
    for f in "$dir/$db-backup-"$stamp.dump; do
        [ -e "$f" ] && old+=("$f")
    done
    for ((i = 0; i < ${#old[@]} - KEEP; i++)); do
        rm -f "${old[$i]}"
    done
fi
