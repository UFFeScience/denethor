#!/usr/bin/env bash
# Checks that the published provenance comes from the published logs: imports the 228 executions of groups 1 to 4
# from the archived logs into an empty database, restores the dump of 2025-06-29 into another one and compares the
# two by natural key (scripts/verify_import_from_logs.sql). No AWS account is needed: the import runs with
# --offline. It takes about 30 minutes, most of it in the import, so it is not part of scripts/reproduce.sh.
#
#   1. reads the run folders run_1 to run_4 of resources/logs/aws_lambda and resources/logs/aws_ec2 from the
#      working tree or, when they are not there (a sparse checkout), exports them from HEAD with git archive
#      (about 3.5 GB, removed at the end);
#   2. creates the import database with the three scripts of database/maintenance/ and imports the eight folders;
#   3. restores database/backup_29-06-2025/pg_dump_29_06_2025.backup into the dump database;
#   4. copies the tables of the dump and the manifest of the hashes (database/file_hashes.csv) into the schema
#      "dump" of the import database and compares.
#
# It exits with 0 when every check gives its expected value: the same executions, activations, transfers,
# statistics and files, with equal values (numbers within a relative 1e-9), every imported file with the SHA-256
# of database/file_hashes.csv, apart from the two documented differences (the 642,400 duplicated transfer rows of
# the dump and the estimated input transfer of maf_database_creator on Lambda in groups 1 to 3). Configurations
# are compared by provider and memory only.
#
# Needs the PostgreSQL 16 client tools (createdb, pg_restore, psql), a server of the same version or newer, and
# the packages of requirements.txt. The connection follows the libpq variables (PGHOST, PGPORT, PGUSER,
# PGPASSWORD); the importer is pointed at the same server.
#
#   scripts/verify_import_from_logs.sh [--import-db NAME] [--dump-db NAME] [--reuse] [--work-dir DIR]
#
#   --import-db NAME  database to import into (default: denethor_verify_import)
#   --dump-db NAME    database to restore the dump into (default: denethor_verify_dump)
#   --reuse           use a database that already exists instead of stopping: the import or the restore is
#                     skipped, and only the comparison runs again
#   --work-dir DIR    where the logs are exported and the import logs go (default: .tmp/verify_import_from_logs)
#
# Both databases are left in place at the end; remove them with dropdb.
set -euo pipefail

import_db=denethor_verify_import
dump_db=denethor_verify_dump
reuse=no
work=.tmp/verify_import_from_logs
while [ $# -gt 0 ]; do
    case "$1" in
        --import-db) import_db=$2; shift 2 ;;
        --dump-db) dump_db=$2; shift 2 ;;
        --reuse) reuse=yes; shift ;;
        --work-dir) work=$2; shift 2 ;;
        -h|--help) sed -n '2,33p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
done

cd "$(dirname "$0")/.."
python=${PYTHON:-python3}
dump=database/backup_29-06-2025/pg_dump_29_06_2025.backup
runs="run_1__first_n_files_002_to_050 run_2__random_n_files_002_to_050 run_3__random_n_files_002_to_050
      run_4__first_n_files_060_070_080_090_100"
mkdir -p "$work"
work=$(cd "$work" && pwd)
export PGTZ=UTC

db_exists() { psql -X -d "$1" -Atc "SELECT 1" >/dev/null 2>&1; }
elapsed() { local s=$(( $(date +%s) - $1 )); printf '%d min %02d s' $((s / 60)) $((s % 60)); }

# The importer reads DENETHOR_DB_*; they are set from the libpq variables, so that it writes where psql reads.
# A socket directory in PGHOST goes in the database name, as ?host=.
importer_env=()
set_importer_env() {
    local host=${PGHOST:-} database=$1
    if [ "${host#/}" != "$host" ]; then
        database="$database?host=$host"
        host=
    fi
    importer_env=("DENETHOR_DB_HOST=$host" "DENETHOR_DB_PORT=${PGPORT:-5432}" "DENETHOR_DB_DATABASE=$database"
                  "DENETHOR_DB_USER=${PGUSER:-$(id -un)}" "DENETHOR_DB_PASSWORD=${PGPASSWORD:-}")
}

started=$(date +%s)

echo "== 1. Archived logs"
logs=resources/logs
exported=
for run in $runs; do
    for provider in aws_lambda aws_ec2; do
        [ -d "$logs/$provider/$run" ] || exported=yes
    done
done
if [ -n "$exported" ] && ! { [ "$reuse" = yes ] && db_exists "$import_db"; }; then
    echo "the run folders are not in the working tree; exporting them from HEAD into $work/logs"
    rm -rf "$work/logs"
    mkdir -p "$work/logs"
    folders=()
    for run in $runs; do folders+=("$logs/aws_lambda/$run" "$logs/aws_ec2/$run"); done
    git archive HEAD -- "${folders[@]}" | tar -x -C "$work/logs"
    logs=$work/logs/resources/logs
fi

echo "== 2. Import into $import_db"
if db_exists "$import_db"; then
    if [ "$reuse" != yes ]; then
        echo "the database $import_db already exists; choose another name with --import-db or pass --reuse" >&2
        exit 2
    fi
    echo "using the existing database"
else
    createdb "$import_db"
    for script in database_creation database_views database_procs; do
        psql -X -q -v ON_ERROR_STOP=1 -d "$import_db" -f "database/maintenance/$script.sql" >/dev/null 2>&1 \
            || { echo "database/maintenance/$script.sql failed" >&2; exit 1; }
    done
    set_importer_env "$import_db"
    for run in $runs; do
        for provider in aws_lambda aws_ec2; do
            folder=$logs/$provider/$run
            log=$work/import_${provider}_${run%%__*}.log
            t0=$(date +%s)
            if ! env "${importer_env[@]}" PYTHONPATH=src${PYTHONPATH:+:$PYTHONPATH} \
                    "$python" src/import_provenance.py "$folder" --offline > "$log" 2>&1; then
                tail -n 20 "$log" >&2
                echo "the import of $folder failed; its output is in $log" >&2
                exit 1
            fi
            echo "$provider/$run: $(grep -m1 '^    executions:' "$log" | sed 's/^ *//')  ($(elapsed $t0))"
        done
    done
fi
if [ -n "$exported" ] && [ -d "$work/logs" ]; then
    rm -rf "$work/logs"
fi

echo "== 3. Dump of 2025-06-29 into $dump_db"
if db_exists "$dump_db"; then
    if [ "$reuse" != yes ]; then
        echo "the database $dump_db already exists; choose another name with --dump-db or pass --reuse" >&2
        exit 2
    fi
    echo "using the existing database"
else
    createdb "$dump_db"
    # A pg_restore newer than the server sets transaction_timeout, which a PostgreSQL 16 server does not know;
    # that error is harmless. Any other error stops the script.
    if ! pg_restore --no-owner --no-privileges -d "$dump_db" "$dump" 2> "$work/pg_restore.log"; then
        if grep 'pg_restore: error:' "$work/pg_restore.log" | grep -qv 'transaction_timeout'; then
            cat "$work/pg_restore.log" >&2
            exit 1
        fi
    fi
    echo "restored from $dump"
fi

echo "== 4. Comparison"
psql -X -q -v ON_ERROR_STOP=1 -d "$import_db" <<'SQL' >/dev/null
SET client_min_messages = warning;
DROP SCHEMA IF EXISTS dump CASCADE;
CREATE SCHEMA dump;
CREATE TABLE dump.provider (provider_id integer, provider_tag text);
CREATE TABLE dump.provider_configuration (conf_id integer, provider_id integer, memory_mb integer);
CREATE TABLE dump.workflow_activity (activity_id integer, activity_name text);
CREATE TABLE dump.statistics (statistics_id integer, statistics_name text);
CREATE TABLE dump.workflow_execution (we_id integer, execution_tag text, start_time timestamptz,
    end_time timestamptz, duration double precision, input_count integer, input_list text, runtime_data text,
    info text);
CREATE TABLE dump.service_execution (se_id integer, we_id integer, activity_id integer, provider_conf_id integer,
    request_id text, log_stream_name text, start_time timestamptz, end_time timestamptz,
    duration double precision, billed_duration double precision, init_duration double precision,
    memory_size integer, max_memory_used integer, consumed_files_count integer, consumed_files_size integer,
    consumed_files_transfer_duration double precision, produced_files_count integer, produced_files_size integer,
    produced_files_transfer_duration double precision, error_message text, original_values text);
CREATE TABLE dump.file (file_id integer, file_name text, file_bucket text, file_path text,
    file_size double precision);
CREATE TABLE dump.execution_file (se_id integer, file_id integer, transfer_duration double precision,
    transfer_type text);
CREATE TABLE dump.execution_statistics (se_id integer, statistics_id integer, value_float double precision,
    value_integer integer, value_string text);
CREATE TABLE dump.file_hashes (file_name text, file_path text, sha256 text);
\copy dump.file_hashes FROM 'database/file_hashes.csv' WITH (FORMAT csv, HEADER, DELIMITER ';')
SQL
copy_table() {
    local table=$1 columns=$2
    psql -X -q -v ON_ERROR_STOP=1 -d "$dump_db" -c "\\copy (SELECT $columns FROM $table) TO STDOUT" \
        | psql -X -q -v ON_ERROR_STOP=1 -d "$import_db" -c "\\copy dump.$table ($columns) FROM STDIN"
}
copy_table provider "provider_id, provider_tag"
copy_table provider_configuration "conf_id, provider_id, memory_mb"
copy_table workflow_activity "activity_id, activity_name"
copy_table statistics "statistics_id, statistics_name"
copy_table workflow_execution "we_id, execution_tag, start_time, end_time, duration, input_count, input_list, runtime_data, info"
copy_table service_execution "se_id, we_id, activity_id, provider_conf_id, request_id, log_stream_name, start_time, end_time, duration, billed_duration, init_duration, memory_size, max_memory_used, consumed_files_count, consumed_files_size, consumed_files_transfer_duration, produced_files_count, produced_files_size, produced_files_transfer_duration, error_message, original_values"
copy_table file "file_id, file_name, file_bucket, file_path, file_size"
copy_table execution_file "se_id, file_id, transfer_duration, transfer_type"
copy_table execution_statistics "se_id, statistics_id, value_float, value_integer, value_string"
psql -X -q -d "$import_db" -c "ANALYZE dump.service_execution; ANALYZE dump.execution_file; ANALYZE dump.file"

psql -X -q -v ON_ERROR_STOP=1 -d "$import_db" -f scripts/verify_import_from_logs.sql
failed=$(psql -X -d "$import_db" -Atc "SELECT count(*) FROM verify.checks WHERE found IS DISTINCT FROM expected")

echo
if [ "$failed" != 0 ]; then
    echo "== $failed checks DIFFERENT from the expected value ($(elapsed $started))"
    exit 1
fi
echo "== The import from the logs matches the dump of 2025-06-29, apart from the two documented differences ($(elapsed $started))"
