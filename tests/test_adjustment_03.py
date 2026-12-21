"""Adjustment 03 (``database/adjustments/03_fill_file_hash_code.sql``) on the tables of the dump of 2025-06-29 that it
reads: it fills in the 1,437 hashes of the manifest, makes ``file.file_hash_code`` ``NOT NULL``, changes nothing when
it runs again, and is undone by its rollback block; with a file outside its values it stops with nothing done.

The tables are restored once (``file``, ``service_execution`` and ``execution_file``, with the primary key of
``file``, which ``file_original_values`` references, and the index that the check of the adjustment uses) and each
test works on a copy. The adjustment runs as the README of the folder says, through ``psql`` with ``ON_ERROR_STOP``.
"""
import os
import subprocess

import psycopg2
import pytest

from denethor.provenance.file_hashes import load_manifest

pytestmark = pytest.mark.pg

DUMP = ("database", "backup_29-06-2025", "pg_dump_29_06_2025.backup")
ADJUSTMENT = ("database", "adjustments", "03_fill_file_hash_code.sql")
# Entries of the table of contents of the dump that are restored
RESTORED = (
    [f" {kind} public {table} " for kind in ("TABLE", "TABLE DATA")
     for table in ("file", "service_execution", "execution_file")]
    + [" CONSTRAINT public file file_pkey ", " INDEX public idx_execution_file_se_id_transfer_type "]
)


def query(dsn: str, sql: str) -> list:
    connection = psycopg2.connect(dsn)
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql)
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


def client(pg_server, dsn: str, program: str, *arguments: str, **options) -> subprocess.CompletedProcess:
    parts = dict(part.split("=", 1) for part in dsn.split())
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    return subprocess.run([str(pg_server.binaries / program), "-h", parts["host"], "-U", parts["user"],
                           "-d", parts["dbname"], *arguments], env=env, capture_output=True, text=True,
                          timeout=300, **options)


def psql(pg_server, dsn: str, *arguments: str, **options) -> subprocess.CompletedProcess:
    return client(pg_server, dsn, "psql", "-X", "-A", "-v", "ON_ERROR_STOP=1", *arguments, **options)


def rollback_block(sql: str) -> str:
    """The rollback block commented out at the end of the adjustment, without the comment marks."""
    lines = sql.split("-- ---------- ROLLBACK", 1)[1].splitlines()[1:]
    statements = [line[len("-- "):] for line in lines if line.startswith("-- ")]
    assert statements[0] == "BEGIN;" and statements[-1] == "COMMIT;" and len(statements) == 6, statements
    return "\n".join(statements) + "\n"


def file_rows(dsn: str, with_xmin: bool = False) -> list:
    """The rows of ``file`` (and the transaction that wrote each one, to see whether a row was rewritten)."""
    return query(dsn, f"SELECT {'xmin::text, ' if with_xmin else ''}f.* FROM file f ORDER BY file_id")


def original_values(dsn: str, with_xmin: bool = False) -> list:
    columns = "xmin::text, *" if with_xmin else "file_id, file_size, reason"
    return query(dsn, f"SELECT {columns} FROM file_original_values ORDER BY file_id")


def nullable(dsn: str) -> str:
    (row,) = query(dsn, "SELECT is_nullable FROM information_schema.columns "
                        "WHERE table_name = 'file' AND column_name = 'file_hash_code'")
    return row[0]


@pytest.fixture(scope="module")
def dump_tables(pg_server, repo_root, tmp_path_factory):
    """The DSN of a database with the tables of the dump of 2025-06-29 that adjustment 03 reads."""
    dump = repo_root.joinpath(*DUMP)
    contents = subprocess.run([str(pg_server.binaries / "pg_restore"), "-l", str(dump)], capture_output=True,
                              text=True, check=True, timeout=60).stdout.splitlines()
    entries = [line for line in contents if not line.startswith(";") and any(e in line + " " for e in RESTORED)]
    assert len(entries) == len(RESTORED), entries
    listing = tmp_path_factory.mktemp("dump_29_06") / "entries.list"
    listing.write_text("\n".join(entries) + "\n", "utf-8")

    dsn = pg_server.new_empty_database()
    restored = client(pg_server, dsn, "pg_restore", "--no-owner", "--no-privileges", "-L", str(listing), str(dump))
    assert restored.returncode == 0, restored.stderr
    execute(dsn, "ANALYZE")
    yield dsn
    pg_server.drop_database(dsn)


@pytest.fixture
def database(pg_server, dump_tables):
    dsn = pg_server.copy_database(dump_tables)
    yield dsn
    pg_server.drop_database(dsn)


def test_adjustment_03_fills_the_hashes_of_the_manifest_and_makes_the_column_not_null(pg_server, database,
                                                                                         repo_root):
    sql_file = repo_root.joinpath(*ADJUSTMENT)
    dump = file_rows(database)
    assert len(dump) == 1437 and all(row[5] is None for row in dump) and nullable(database) == "YES"

    first = psql(pg_server, database, "-f", str(sql_file))
    assert first.returncode == 0, first.stdout[-2000:] + first.stderr
    assert {"INSERT 0 201", "UPDATE 1437", "DO", "ALTER TABLE", "COMMIT"} <= set(first.stdout.splitlines())
    assert query(database, "SELECT count(*) FROM file WHERE file_hash_code IS NULL") == [(0,)]
    assert nullable(database) == "NO"
    hashes = {(name, path): sha256 for name, path, sha256 in
              query(database, "SELECT file_name, file_path, file_hash_code FROM file")}
    assert hashes == load_manifest()
    adjusted, originals = file_rows(database, with_xmin=True), original_values(database, with_xmin=True)

    # Again: no row of file or file_original_values is written
    again = psql(pg_server, database, "-f", str(sql_file))
    assert again.returncode == 0, again.stdout[-2000:] + again.stderr
    assert {"INSERT 0 0", "UPDATE 0", "ALTER TABLE", "COMMIT"} <= set(again.stdout.splitlines())
    assert file_rows(database, with_xmin=True) == adjusted
    assert original_values(database, with_xmin=True) == originals

    # The rollback block of the file: the column nullable again, no hash, the sizes of the dump
    undone = psql(pg_server, database, input=rollback_block(sql_file.read_text("utf-8")))
    assert undone.returncode == 0, undone.stdout + undone.stderr
    assert nullable(database) == "YES" and file_rows(database) == dump and original_values(database) == []

    # and the adjustment once more gives file the same content
    reapplied = psql(pg_server, database, "-f", str(sql_file))
    assert reapplied.returncode == 0, reapplied.stdout[-2000:] + reapplied.stderr
    assert nullable(database) == "NO"
    assert file_rows(database) == [row[1:] for row in adjusted]
    assert original_values(database) == [row[1:4] for row in originals]


def test_adjustment_03_stops_with_nothing_done_when_a_file_is_left_without_a_hash(pg_server, database, repo_root):
    execute(database, "INSERT INTO file (file_id, file_name, file_bucket, file_path, file_size)"
                      " VALUES (999999, 'not_in_the_adjustment', 'denethor', 'tree/not_in_the_adjustment', 1)")
    before = file_rows(database)

    result = psql(pg_server, database, "-f", str(repo_root.joinpath(*ADJUSTMENT)))
    assert result.returncode != 0
    assert "1 files without file_hash_code: the column cannot become NOT NULL" in result.stderr
    # The transaction was rolled back: no hash, no size changed, the column nullable, no file_original_values
    assert file_rows(database) == before and all(row[5] is None for row in before)
    assert nullable(database) == "YES"
    assert query(database, "SELECT to_regclass('file_original_values')") == [(None,)]
