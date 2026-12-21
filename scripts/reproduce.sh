#!/usr/bin/env bash
# Reproduces the published results from the data in this repository, with no AWS account:
#
#   1. restores the provenance database in its final state into a new database;
#   2. runs the queries of database/provenance_queries/ and database/article_queries/ and compares each
#      result with the saved output;
#   3. exports the derivation path of an input file as PROV-N with the Provenance Exporter and compares
#      the document with the saved one;
#   4. builds a scheduling instance with the instance generator and compares the file with the
#      published one.
#
# Needs the PostgreSQL 16 client tools (createdb, pg_restore, psql), a server of the same version or
# newer, and the packages of requirements.txt. The connection follows the libpq variables (PGHOST,
# PGPORT, PGUSER, PGPASSWORD).
#
#   scripts/reproduce.sh [--database NAME] [--reuse] [--output DIR]
#
#   --database NAME   database to create (default: denethor_reproduction)
#   --reuse           use the database if it already exists, instead of stopping
#   --output DIR      where the exported document and the generated instance go (default: .tmp/reproduction)
#
# The database is left in place at the end; remove it with dropdb.
set -euo pipefail

database=denethor_reproduction
reuse=no
output=.tmp/reproduction
while [ $# -gt 0 ]; do
    case "$1" in
        --database) database=$2; shift 2 ;;
        --reuse) reuse=yes; shift ;;
        --output) output=$2; shift 2 ;;
        -h|--help) sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done

cd "$(dirname "$0")/.."
python=${PYTHON:-python3}
export PYTHONPATH=src${PYTHONPATH:+:$PYTHONPATH}
dump=database/final_state/pg_dump_final_state.backup
file=ORTHOMCL625
execution=wetag_1745267033712
instance=I002_T7_C5_D18_VM5
mkdir -p "$output"

echo "== 1. Provenance database: $database"
if psql -X -d "$database" -Atc "SELECT 1" >/dev/null 2>&1; then
    if [ "$reuse" != yes ]; then
        echo "the database $database already exists; choose another name with --database or pass --reuse" >&2
        exit 2
    fi
    echo "using the existing database"
else
    createdb "$database"
    # A pg_restore newer than the server sets transaction_timeout, which a PostgreSQL 16 server does not
    # know; that error is harmless. Any other error stops the script.
    if ! pg_restore --no-owner --no-privileges -d "$database" "$dump" 2> "$output/pg_restore.log"; then
        if grep 'pg_restore: error:' "$output/pg_restore.log" | grep -qv 'transaction_timeout'; then
            cat "$output/pg_restore.log" >&2
            exit 1
        fi
    fi
    psql -X -q -d "$database" -c "ANALYZE"
    echo "restored from $dump"
fi
psql -X -d "$database" -At -F ' ' <<'SQL'
SELECT 'workflow executions:', count(*) FROM workflow_execution
UNION ALL SELECT 'activations:', count(*) FROM service_execution
UNION ALL SELECT 'files:', count(*) FROM file;
SQL

echo "== 2. Queries"
PGDATABASE=$database "$python" database/provenance_queries/validate.py \
    database/provenance_queries database/article_queries

echo "== 3. Provenance Exporter: derivation path of $file in $execution"
"$python" src/export_provenance.py --file "$file" --execution "$execution" \
    --dsn "postgresql:///$database" --output "$output/derivation_path_$file.provn"
cmp "$output/derivation_path_$file.provn" "database/article_queries/outputs/derivation_path_$file.provn"
echo "the document matches the saved one"

echo "== 4. Instance generator: $instance"
"$python" src/generate_instances.py 68-72 124 --dsn "postgresql:///$database" --output-dir "$output"
cmp "$output/${instance}__fx68-72__vm124.txt" "resources/data/instance_files/phylotreeminer/$instance.txt"
echo "the instance matches the published one"

echo "== All four steps reproduced"
