"""Helpers of the tests of the provenance import script: running it, and reading the scratch database."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import psycopg2

FIXTURES = Path(__file__).parent / "fixtures"
LAMBDA_TAGS = ("wetag_1745600458735", "wetag_1745601560556")
EC2_TAG = "wetag_1745013809114"

#: Tables written by the importer.
TABLES = ("provider", "provider_configuration", "workflow", "workflow_activity", "statistics", "workflow_execution",
          "service_execution", "file", "execution_file", "execution_statistics")


def _dsn_parts(dsn: str) -> dict:
    return dict(part.split("=", 1) for part in dsn.split())


def run_import(dsn: str, *paths, repo_root: Path, cwd: Path) -> subprocess.CompletedProcess:
    """Run the import script with ``--offline`` against the scratch database ``dsn``."""
    parts = _dsn_parts(dsn)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DENETHOR_", "PG"))}
    env.update({
        "DENETHOR_DB_HOST": "", "DENETHOR_DB_PORT": "5432", "DENETHOR_DB_USER": parts["user"],
        "DENETHOR_DB_PASSWORD": "unused", "DENETHOR_DB_DATABASE": f"{parts['dbname']}?host={parts['host']}",
        "PYTHONPATH": str(repo_root / "src"),
    })
    command = [sys.executable, "-B", str(repo_root / "src" / "import_provenace_using_metadata_file.py"),
               *map(str, paths), "--offline"]
    return subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, timeout=300)


def query(dsn: str, sql: str, params=None) -> list:
    connection = psycopg2.connect(dsn)
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall()
    finally:
        connection.close()


def execute(dsn: str, sql: str) -> None:
    connection = psycopg2.connect(dsn)
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql)
        connection.commit()
    finally:
        connection.close()


def fingerprint(dsn: str) -> dict:
    """``{table: (rows, md5 of the rows in order)}`` of the tables written by the importer, ids included."""
    result = {}
    for table in TABLES:
        result[table] = query(dsn, f"SELECT count(*), md5(coalesce(string_agg(t::text, E'\\n' ORDER BY t::text), ''))"
                                   f" FROM {table} t")[0]
    return result


def counts(dsn: str) -> dict:
    return {table: rows for table, (rows, _) in fingerprint(dsn).items()}


def content(dsn: str) -> dict:
    """The rows of the importer by natural key, without the generated ids."""
    return {
        "executions": query(dsn, """
            SELECT execution_tag, start_time, end_time, duration, input_count, input_list, runtime_data, info
            FROM workflow_execution ORDER BY 1"""),
        "activations": query(dsn, """
            SELECT w.execution_tag, s.request_id, a.activity_name, p.provider_tag, c.memory_mb, s.log_stream_name,
                   s.start_time, s.end_time, s.duration, s.billed_duration, s.init_duration, s.memory_size,
                   s.max_memory_used, s.consumed_files_count, s.consumed_files_size,
                   s.consumed_files_transfer_duration, s.produced_files_count, s.produced_files_size,
                   s.produced_files_transfer_duration, s.error_message
            FROM service_execution s JOIN workflow_execution w USING (we_id) JOIN workflow_activity a USING (activity_id)
                 JOIN provider_configuration c ON c.conf_id = s.provider_conf_id JOIN provider p USING (provider_id)
            ORDER BY 2"""),
        "transfers": query(dsn, """
            SELECT s.request_id, f.file_name, f.file_bucket, f.file_path, f.file_size, e.transfer_type,
                   e.transfer_duration
            FROM execution_file e JOIN service_execution s USING (se_id) JOIN file f USING (file_id)
            ORDER BY 1, 2, 3, 4, 6, 7"""),
        "statistics": query(dsn, """
            SELECT s.request_id, st.statistics_name, e.value_float, e.value_integer, e.value_string
            FROM execution_statistics e JOIN service_execution s USING (se_id) JOIN statistics st USING (statistics_id)
            ORDER BY 1, 2"""),
        "files": query(dsn, "SELECT file_name, file_bucket, file_path, file_size, file_hash_code FROM file ORDER BY 1, 2, 3"),
        "configurations": query(dsn, """
            SELECT p.provider_tag, c.memory_mb, c.timeout, c.vcpu, c.storage_mb
            FROM provider_configuration c JOIN provider p USING (provider_id) ORDER BY 1, 2"""),
    }
