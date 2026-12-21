"""The procedure ``delete_execution_data`` is in the final dump, in the maintenance scripts and in ``schema.sql``.

* the final dump has it, with the same body as the database that ``database/maintenance/`` creates;
* called in the final dump for one execution (``we_id`` 124), it deletes that execution's rows in
  ``execution_file``, ``execution_statistics``, ``service_execution`` and ``workflow_execution`` and nothing else;
* in the database of the tests, importing the example logs, calling it for every execution and importing again ends
  as the first import, by natural key: it is what the message of ``src/import_provenance.py`` promises;
* ``schema.sql`` declares it, and ``database_procs.sql`` does not call it when loaded.
"""
import os
import re
import subprocess

import psycopg2
import pytest

from import_helpers import EC2_TAG, LAMBDA_TAGS, TABLES, content, counts, query

pytestmark = pytest.mark.pg

PROCEDURE = "delete_execution_data"
#: The execution deleted from the final dump, and the tables the procedure writes, in the order it deletes from.
EXECUTION = 124
DELETED_FROM = ("execution_file", "execution_statistics", "service_execution", "workflow_execution")
OF_THE_EXECUTION = {
    "execution_file": "se_id IN (SELECT se_id FROM service_execution WHERE we_id = {we})",
    "execution_statistics": "se_id IN (SELECT se_id FROM service_execution WHERE we_id = {we})",
    "service_execution": "we_id = {we}",
    "workflow_execution": "we_id = {we}",
}


@pytest.fixture(scope="module")
def final_state_db(pg_server, repo_root):
    """DSN of a database with the whole final dump restored, once for the module; do not write to it."""
    dsn = pg_server.new_empty_database()
    parts = dict(part.split("=", 1) for part in dsn.split())
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    dump = repo_root / "database" / "final_state" / "pg_dump_final_state.backup"
    subprocess.run([str(pg_server.binaries / "pg_restore"), "-h", parts["host"], "-U", parts["user"],
                    "-d", parts["dbname"], "--no-owner", "--no-privileges", str(dump)],
                   env=env, check=True, capture_output=True, timeout=300)
    yield dsn
    pg_server.drop_database(dsn)


def _procedure(dsn: str) -> list:
    return query(dsn, """SELECT p.prokind, pg_get_function_identity_arguments(p.oid), p.prosrc
                         FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                         WHERE n.nspname = 'public' AND p.proname = %s""", (PROCEDURE,))


def _rows(dsn: str, table: str, where: str = "true") -> tuple:
    """(rows, sum of the 64-bit hashes of the rows' text): changes with any row added, removed or rewritten."""
    return query(dsn, f"SELECT count(*), coalesce(sum(hashtextextended(t::text, 0)::numeric), 0) "
                      f"FROM {table} t WHERE {where}")[0]


def _call(dsn: str, tag: str) -> list:
    """``CALL delete_execution_data(tag)`` in its own transaction; the NOTICE lines it raises."""
    connection = psycopg2.connect(dsn)
    try:
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute(f"CALL {PROCEDURE}(%s)", (tag,))
        return [notice.strip() for notice in connection.notices]
    finally:
        connection.close()


def test_the_final_dump_has_the_procedure_with_the_body_of_the_maintenance_scripts(final_state_db, provdb):
    restored = _procedure(final_state_db)
    created = _procedure(provdb)
    assert len(restored) == 1 and len(created) == 1
    assert restored[0][:2] == ("p", "IN p_execution_tag character varying")
    assert restored[0][2] == created[0][2]
    assert "DELETE FROM workflow_execution" in restored[0][2]


def test_the_procedure_of_the_final_dump_deletes_the_rows_of_one_execution_and_nothing_else(final_state_db,
                                                                                            pg_server):
    where = {table: clause.format(we=EXECUTION) for table, clause in OF_THE_EXECUTION.items()}
    others = {table: f"NOT ({clause})" for table, clause in where.items()}
    (tag,) = query(final_state_db, "SELECT execution_tag FROM workflow_execution WHERE we_id = %s", (EXECUTION,))[0]

    rows = {table: _rows(final_state_db, table, where[table])[0] for table in DELETED_FROM}
    assert all(rows.values()), rows  # the execution has rows in the four tables, so the test can tell
    kept_others = {table: _rows(final_state_db, table, others[table]) for table in DELETED_FROM}
    untouched = {table: _rows(final_state_db, table) for table in TABLES + ("file_metrics", "file_original_values",
                                                                           "vm_configurations", "bucket_ranges")
                 if table not in DELETED_FROM}
    assert len(untouched) == 10 and untouched["file"][0] == 1437

    copy = pg_server.copy_database(final_state_db)
    try:
        notices = _call(copy, tag)
        assert notices == [f"NOTICE:  Deleted {rows[table]} rows from {table}" for table in DELETED_FROM]
        for table in DELETED_FROM:
            assert _rows(copy, table, where[table])[0] == 0
            assert _rows(copy, table, others[table]) == kept_others[table]
            assert _rows(copy, table)[0] == _rows(final_state_db, table)[0] - rows[table]
        assert {table: _rows(copy, table) for table in untouched} == untouched
        # The same call again finds nothing and deletes nothing.
        assert _call(copy, tag) == [f"NOTICE:  Deleted 0 rows from {table}" for table in DELETED_FROM]
    finally:
        pg_server.drop_database(copy)


def test_importing_again_after_deleting_the_executions_ends_as_the_first_import(provdb, importer, logs):
    first = importer(provdb, logs / "lambda", logs / "ec2")
    assert first.returncode == 0, first.stdout[-3000:] + first.stderr
    imported = content(provdb)
    rows = counts(provdb)
    assert rows["workflow_execution"] == 3 and rows["service_execution"] > 0 and rows["execution_file"] > 0

    for tag in (*LAMBDA_TAGS, EC2_TAG):
        _call(provdb, tag)
    emptied = counts(provdb)
    assert {table: emptied[table] for table in DELETED_FROM} == dict.fromkeys(DELETED_FROM, 0)
    # What the importer finds by natural key and keeps is not the procedure's to delete
    assert {table: emptied[table] for table in TABLES if table not in DELETED_FROM} \
        == {table: rows[table] for table in TABLES if table not in DELETED_FROM}

    again = importer(provdb, logs / "lambda", logs / "ec2")
    assert again.returncode == 0, again.stdout[-3000:] + again.stderr
    assert counts(provdb) == rows
    assert content(provdb) == imported


def test_the_procedure_is_declared_in_schema_sql_and_not_called_by_the_script_that_creates_it(repo_root):
    schema = (repo_root / "database" / "schema.sql").read_text("utf-8")
    assert f"CREATE PROCEDURE public.{PROCEDURE}(IN p_execution_tag character varying)" in schema
    script = (repo_root / "database" / "maintenance" / "database_procs.sql").read_text("utf-8")
    assert re.search(rf"^CREATE OR REPLACE PROCEDURE {PROCEDURE}\(", script, re.M)
    assert not re.search(r"^\s*CALL\s", script, re.M)
