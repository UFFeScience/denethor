#!/usr/bin/env bash
# Produces the dump of the final state again, after SQL that changes it (for example, the procedure of
# database_procs.sql), in the way final_state/pg_dump_final_state.backup was produced:
#
#   1. restores a dump into a new work database owned by the role denethor, keeping the owners;
#   2. runs the SQL files given with --sql, in order, as the role denethor, so that what they create
#      belongs to it, like the rest of the database;
#   3. dumps the work database with pg_dump 16 and PGTZ=UTC: pg_dump writes the timestamp with time zone
#      columns in the time zone of its session, so a dump made in another time zone has the same content
#      in other bytes;
#   4. lists the items of the table of contents that the new dump adds or removes, the row count of each
#      table before and after the SQL, and the SHA-256 and size of the new dump; then drops the work
#      database.
#
# Needs the PostgreSQL 16 client tools (createdb, dropdb, pg_restore, pg_dump, psql), a PostgreSQL 16 server
# with the role denethor (CREATE ROLE denethor NOLOGIN), and a user that may create objects owned by it (a
# superuser, or a member of denethor). The connection follows the libpq variables (PGHOST, PGPORT, PGUSER,
# PGPASSWORD).
#
#   database/maintenance/dump_final_state.sh [--from DUMP] [--sql FILE]... [--database NAME] [--output FILE] [--keep]
#
#   --from DUMP       dump to start from (default: database/final_state/pg_dump_final_state.backup)
#   --sql FILE        SQL file to run after the restore; repeat it for more than one file
#   --database NAME   work database to create (default: denethor_final_state_dump); the script stops if it
#                     already exists. The dump records in its header this name and the locale of the work
#                     database, which is that of the cluster: the dump of final_state/ comes from a work
#                     database named denethor, with LC_COLLATE en_US.UTF-8 and LC_CTYPE pt_BR.UTF-8
#   --output FILE     the new dump (default: .tmp/pg_dump_final_state.backup)
#   --keep            leave the work database in place at the end
#
# The new dump does not replace the one in final_state/: check the output and copy it there.
set -euo pipefail

root=$(cd "$(dirname "$0")/../.." && pwd)
from=$root/database/final_state/pg_dump_final_state.backup
sql=()
database=denethor_final_state_dump
output=$root/.tmp/pg_dump_final_state.backup
keep=no
while [ $# -gt 0 ]; do
    case "$1" in
        --from) from=$2; shift 2 ;;
        --sql) sql+=("$2"); shift 2 ;;
        --database) database=$2; shift 2 ;;
        --output) output=$2; shift 2 ;;
        --keep) keep=yes; shift ;;
        -h|--help) sed -n '2,31p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done

for f in "$from" ${sql[@]+"${sql[@]}"}; do
    [ -f "$f" ] || { echo "file not found: $f" >&2; exit 2; }
done
for tool in pg_dump pg_restore; do
    version=$("$tool" --version | awk '{ print $3 }' | cut -d . -f 1)
    if [ "$version" != 16 ]; then
        echo "$tool is version ${version:-unknown}; the final-state dump is produced with PostgreSQL 16" >&2
        exit 2
    fi
done
if [ "$(psql -X -d postgres -Atc "SELECT count(*) FROM pg_roles WHERE rolname = 'denethor'")" != 1 ]; then
    echo "the role denethor does not exist on the server; create it with: CREATE ROLE denethor NOLOGIN" >&2
    exit 2
fi
if psql -X -d "$database" -Atc "SELECT 1" >/dev/null 2>&1; then
    echo "the database $database already exists; choose another name with --database" >&2
    exit 2
fi

work=$(mktemp -d)
created=no
cleanup() {
    if [ "$created" = yes ] && [ "$keep" != yes ]; then
        dropdb "$database" || echo "could not drop the work database $database" >&2
    fi
    rm -rf "$work"
}
trap cleanup EXIT

# The row count of each table of the public schema.
count_rows() {
    psql -X -d "$database" -At -F ' ' <<'SQL'
SELECT table_name,
       (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) AS c FROM public.%I', table_name),
                                            false, true, '')))[1]::text
FROM information_schema.tables
WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
SQL
}

# The table of contents of a dump without its header and without the dump IDs and OIDs of each item.
list_items() {
    pg_restore -l "$1" | grep -v '^;' | sed 's/^[0-9]*; [0-9]* [0-9]* //' | LC_ALL=C sort
}

list_items "$from" > "$work/items_before"

echo "== 1. Restore of $from into $database"
createdb -O denethor "$database"
created=yes
# A pg_restore newer than the server sets transaction_timeout, which a PostgreSQL 16 server does not
# know; that error is harmless. Any other error stops the script.
if ! pg_restore -d "$database" "$from" 2> "$work/pg_restore.log"; then
    if grep 'pg_restore: error:' "$work/pg_restore.log" | grep -qv 'transaction_timeout'; then
        cat "$work/pg_restore.log" >&2
        exit 1
    fi
fi
count_rows | LC_ALL=C sort > "$work/rows_before"

echo "== 2. SQL as the role denethor"
for f in ${sql[@]+"${sql[@]}"}; do
    echo "-- $f"
    PGOPTIONS="${PGOPTIONS:+$PGOPTIONS }-c role=denethor" psql -X -q -v ON_ERROR_STOP=1 -d "$database" -f "$f"
done
count_rows | LC_ALL=C sort > "$work/rows_after"

echo "== 3. pg_dump with PGTZ=UTC into $output"
mkdir -p "$(dirname "$output")"
PGTZ=UTC pg_dump -Fc -d "$database" -f "$output"

echo "== 4. Checks"
list_items "$output" > "$work/items_after"
echo "items of the table of contents: $(wc -l < "$work/items_before") -> $(wc -l < "$work/items_after")"
diff "$work/items_before" "$work/items_after" | grep '^[<>]' | sed 's/^</removed:/; s/^>/added:/' || true
echo "rows per table (before the SQL, after the SQL):"
LC_ALL=C join -a 1 -a 2 -e '-' -o 0,1.2,2.2 "$work/rows_before" "$work/rows_after" |
    awk '{ printf "  %-32s %12s %12s%s\n", $1, $2, $3, ($2 == $3 ? "" : "  changed") }'
if cmp -s "$work/rows_before" "$work/rows_after"; then
    echo "no table changed its row count"
fi
echo "owners other than denethor: $(pg_restore -l "$output" | grep -v '^;' | grep -cv ' denethor$' || true)"
echo "SHA-256 $(sha256sum "$output" | cut -d ' ' -f 1)  $(stat -c %s "$output") bytes  $output"
