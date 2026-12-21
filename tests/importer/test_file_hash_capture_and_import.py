"""The SHA-256 of the files from the activation to the database.

* an execution in EC2 mode (in this process, on the files of ``resources/data``) writes ``FileHash`` in each
  ``FILE_TRANSFER`` record: the hash of the bytes on disk, the one of the manifest ``database/file_hashes.csv``;
* the import writes it to ``file.file_hash_code``; a log without ``FileHash`` (before release 1.1) takes it from the
  manifest, by file name and path;
* a file in neither stops its activation, and a hash other than the recorded one stops the import with nothing
  written: both end with code 1;
* a ``FileHash`` that is present must be a SHA-256 (64 lowercase hexadecimal digits); an empty one is an error, and
  the manifest is not used for it;
* a database with a file without a hash is refused before the first write, and a refusal of a hash ends with a line
  that says that running the import again does not get past it;
* ``file.file_hash_code`` is ``NOT NULL`` in the database of ``database_creation.sql`` and in the final dump.
"""
import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path

import psycopg2
import pytest

from denethor import constants as const
from denethor.core.model.File import File
from denethor.executor import run_cli
from denethor.provenance.file_hashes import load_manifest
from denethor.utils.file_utils import sha256_of_file

from import_helpers import EC2_TAG, TABLES, content, execute, fingerprint, query, run_import

pytestmark = pytest.mark.pg

INPUTS = ("ORTHOMCL1", "ORTHOMCL256")
FILE_TRANSFER = re.compile(r"FILE_TRANSFER (RequestId: .*)$")
SHA256 = re.compile(r"[0-9a-f]{64}")
# The first activation of the EC2 fixture: it consumes ORTHOMCL1 and produces tree_ORTHOMCL1.nexus, which the
# subtree_constructor activation of ORTHOMCL1 consumes
FIRST_TREE = "uuid_0c469bc2_8b7a_47c3_ba95_4973b2f1dd63"
STOPS_AT_THE_SAME_POINT = ("Running the same command again stops at the same point: resolve the hash problem above "
                           "first.")
RUN_AGAIN = "Run the same command again to import what is missing."


def tree_log(logs: Path) -> Path:
    return logs / "ec2" / f"log_{EC2_TAG}_tree_constructor.log"


def change_transfer(log: Path, request_id: str, transfer_type: str, file_hash: str = None, rename: tuple = None):
    """Change the ``FILE_TRANSFER`` record of ``transfer_type`` of an activation of a plain-text log: append
    ``FileHash: file_hash`` and/or replace ``rename[0]`` by ``rename[1]``."""
    lines = log.read_text("utf-8").splitlines(keepends=True)
    changed = []
    for line in lines:
        if "FILE_TRANSFER" in line and request_id in line and f"TransferType: {transfer_type}" in line:
            if rename:
                line = line.replace(*rename)
            if file_hash is not None:
                line = line.rstrip("\n") + f"\t FileHash: {file_hash}\n"
        changed.append(line)
    assert changed != lines
    log.write_text("".join(changed), "utf-8")


def last_line(result) -> str:
    return result.stderr.rstrip("\n").rsplit("\n", 1)[-1]


def transfer_records(folder: Path) -> list[dict]:
    """The fields of the ``FILE_TRANSFER`` records of the logs of ``folder``, one dict per record, with the name of
    the log in ``_log``."""
    records = []
    for log in sorted(folder.rglob("log_*.log")):
        for line in log.read_text("utf-8").splitlines():
            match = FILE_TRANSFER.search(line)
            if match:
                record = dict(field.strip().split(": ", 1) for field in match.group(1).split("\t"))
                records.append({**record, "_log": log.name})
    return records


def run_in_ec2_mode(repo_root: Path, root: Path, *options: str) -> dict:
    """A run of ``src/run_on_aws_ec2.py`` with ``options``, in this process, with the logs and the work files in
    ``root`` (which may be on another file system than ``resources/data``)."""
    text = (repo_root / "conf" / "env.properties").read_text("utf-8")
    text = text.replace("log.path=resources/logs/[provider_tag]", f"log.path={root}/logs/[provider_tag]")
    text = text.replace("=.tmp", f"={root}/work")
    env = root / "env.properties"
    env.write_text(text, "utf-8")
    cwd = os.getcwd()
    try:
        assert run_cli.main(["--env", str(env), *options], provider=const.AWS_EC2) == 0
    finally:
        os.chdir(cwd)  # main() changes to the root of the repository
    (metadata,) = (root / "logs").rglob("run_metadata_*.json")
    return {"metadata": metadata, "transfers": transfer_records(root / "logs")}


def disk_path(record: dict, repo_root: Path) -> Path:
    """The file of a ``FILE_TRANSFER`` record on disk: ``FilePathLocal`` is the folder for a consumed file."""
    local = Path(record["FilePathLocal"])
    if record["TransferType"] == "consumed":
        local = local / record["FileName"]
    return local if local.is_absolute() else repo_root / local


@pytest.fixture(scope="module")
def ec2_run(repo_root, tmp_path_factory):
    """One execution in EC2 mode with ORTHOMCL1 and ORTHOMCL256 (the input set of a published execution)."""
    return run_in_ec2_mode(repo_root, tmp_path_factory.mktemp("ec2_run"), "--inputs", ",".join(INPUTS))


def test_an_execution_in_ec2_mode_writes_the_hash_of_each_file(ec2_run, repo_root):
    manifest = load_manifest()
    groups = set()
    for record in ec2_run["transfers"]:
        assert SHA256.fullmatch(record.get("FileHash", "")), record
        assert sha256_of_file(str(disk_path(record, repo_root))) == record["FileHash"], record
        assert manifest[(record["FileName"], record["FilePath"])] == record["FileHash"], record
        groups.add(record["FilePath"].rsplit("/", 1)[0])
    assert groups == {"data/full_dataset", "tree", "subtree", "mafdb"}
    assert {r["FileName"] for r in ec2_run["transfers"] if r["TransferType"] == "consumed"} >= set(INPUTS)


def test_the_import_of_that_execution_writes_the_hash_of_each_file(ec2_run, provdb, repo_root, tmp_path):
    result = run_import(provdb, ec2_run["metadata"], repo_root=repo_root, cwd=tmp_path)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    files = query(provdb, "SELECT file_name, file_path, file_hash_code FROM file")
    manifest = load_manifest()
    assert len(files) == len({(r["FileName"], r["FilePath"]) for r in ec2_run["transfers"]})
    assert [f for f in files if f[2] is None or manifest[(f[0], f[1])] != f[2]] == []


# Two executions drawn with seed 7, 10 and 5 inputs. Of the 97 files produced, 94 are in the manifest. Three are not:
# the two final MAF databases, since no published execution had these input sets, and the partial MAF database of
# ORTHOMCL1006, which, with ORTHOMCL1018, appears in no published mafdb (both only entered we_id 66, whose 201
# inputs ran the tree and subtree activities only).
RANDOM_RUN_INPUTS = (
    {"ORTHOMCL458", "ORTHOMCL525", "ORTHOMCL581", "ORTHOMCL665", "ORTHOMCL918", "ORTHOMCL988", "ORTHOMCL1006",
     "ORTHOMCL1316", "ORTHOMCL1408", "ORTHOMCL1770"},
    {"ORTHOMCL421", "ORTHOMCL508", "ORTHOMCL540", "ORTHOMCL768", "ORTHOMCL1136"},
)
RANDOM_RUN_PRODUCED = ({"tree": 10, "subtree": 41, "mafdb": 11}, {"tree": 5, "subtree": 24, "mafdb": 6})
RANDOM_RUN_OUTSIDE_THE_MANIFEST = {
    ("maf_database_creator", "mafdb_a240a0ea7bd40a1e73b683fe2b423db00e0b03c2d4ba0dbc94afeb0f71da0938.json"),
    ("maf_database_aggregator", "mafdb_eb0b03196e97d4ef978d76c1a88f787cb8a1ae23db5dd120544ad83e1aa23f92.json"),
    ("maf_database_aggregator", "mafdb_b88833487cf6691112822d4a9ea6345f4e37fe1e2b24fdfd3f5758b2b8d1acb3.json"),
}


@pytest.fixture(scope="module")
def ec2_random_run(repo_root, tmp_path_factory):
    """``--inputs random:10 --inputs random:5 --seed 7``: two executions, 15 inputs."""
    return run_in_ec2_mode(repo_root, tmp_path_factory.mktemp("ec2_random_run"),
                           "--inputs", "random:10", "--inputs", "random:5", "--seed", "7")


def test_a_file_produced_by_an_execution_has_the_hash_of_the_manifest_when_it_is_there(ec2_random_run, repo_root):
    transfers, manifest = ec2_random_run["transfers"], load_manifest()
    tags = sorted({record["_log"].split("_")[1] + "_" + record["_log"].split("_")[2] for record in transfers})
    assert len(tags) == 2
    for tag, inputs, produced in zip(tags, RANDOM_RUN_INPUTS, RANDOM_RUN_PRODUCED):
        records = [r for r in transfers if r["_log"].startswith(f"log_{tag}_")]
        assert {r["FileName"] for r in records if r["FilePath"].startswith("data/full_dataset/")} == inputs
        assert Counter(r["FilePath"].rsplit("/", 1)[0] for r in records if r["TransferType"] == "produced") == produced

    for record in transfers:
        assert sha256_of_file(str(disk_path(record, repo_root))) == record["FileHash"], record
    produced = {(r["FileName"], r["FilePath"]): r for r in transfers if r["TransferType"] == "produced"}
    assert len(produced) == 97
    in_manifest = {key for key in produced if key in manifest}
    assert len(in_manifest) == 94 and all(manifest[key] == produced[key]["FileHash"] for key in in_manifest)
    activity = re.compile(r"log_wetag_\d+_(\w+)\.log")
    assert {(activity.fullmatch(produced[key]["_log"]).group(1), key[0]) for key in produced.keys() - in_manifest} \
        == RANDOM_RUN_OUTSIDE_THE_MANIFEST
    # The consumed files in the manifest (inputs, trees, subtrees, partial mafdb) have its hash too
    assert all(manifest[(r["FileName"], r["FilePath"])] == r["FileHash"] for r in transfers
               if (r["FileName"], r["FilePath"]) in manifest)


def test_the_import_of_those_executions_takes_the_hash_of_the_log_for_the_files_outside_the_manifest(
        ec2_random_run, provdb, repo_root, tmp_path):
    result = run_import(provdb, ec2_random_run["metadata"], repo_root=repo_root, cwd=tmp_path)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    logged = {(r["FileName"], r["FilePath"]): r["FileHash"] for r in ec2_random_run["transfers"]}
    files = {(name, path): sha256 for name, path, sha256 in
             query(provdb, "SELECT file_name, file_path, file_hash_code FROM file")}
    assert len(files) == 97 + 15 and files == logged


def test_logs_without_filehash_take_the_hash_from_the_manifest(provdb, importer, logs):
    assert not any("FileHash" in log.read_text("utf-8") for log in logs.rglob("log_*.log"))
    result = importer(provdb, logs / "lambda", logs / "ec2")
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    files = query(provdb, "SELECT file_name, file_path, file_hash_code FROM file")
    manifest = load_manifest()
    assert files and [f for f in files if f[2] is None or manifest[(f[0], f[1])] != f[2]] == []


def test_a_file_without_filehash_and_outside_the_manifest_stops_its_activation(provdb, importer, logs):
    request_id = "uuid_0c469bc2_8b7a_47c3_ba95_4973b2f1dd63"
    log = logs / "ec2" / f"log_{EC2_TAG}_tree_constructor.log"
    lines = log.read_text("utf-8").splitlines(keepends=True)
    changed = [line.replace("tree_ORTHOMCL1.nexus", "tree_NOT_IN_THE_MANIFEST.nexus")
               if "FILE_TRANSFER" in line and request_id in line and "TransferType: produced" in line else line
               for line in lines]
    assert changed != lines
    log.write_text("".join(changed), "utf-8")

    result = importer(provdb, logs / "ec2")
    assert result.returncode == 1
    assert ("tree_NOT_IN_THE_MANIFEST.nexus (path tree/tree_NOT_IN_THE_MANIFEST.nexus) has no FileHash and the file "
            "is not in the manifest database/file_hashes.csv; the activation is not imported") in result.stderr
    assert query(provdb, "SELECT count(*) FROM service_execution WHERE request_id = %s", (request_id,)) == [(0,)]
    assert query(provdb, "SELECT count(*) FROM file WHERE file_name LIKE 'tree_NOT_IN%%'") == [(0,)]
    assert last_line(result).endswith(STOPS_AT_THE_SAME_POINT) and RUN_AGAIN not in result.stderr
    assert "Traceback" not in result.stderr


def test_a_hash_other_than_the_recorded_one_stops_the_import_with_nothing_written(provdb, importer, logs):
    request_id = "uuid_09a23a48_17df_4988_a841_1c8a8fc0b04d"
    log = logs / "ec2" / f"log_{EC2_TAG}_tree_constructor.log"
    full = log.read_text("utf-8").splitlines(keepends=True)
    # First import without that activation: tree_ORTHOMCL256.nexus is recorded by the subtree activations that
    # consume it, with the hash of the manifest.
    log.write_text("".join(line for line in full if request_id not in line), "utf-8")
    first = importer(provdb, logs / "ec2")
    assert first.returncode == 0, first.stdout[-3000:] + first.stderr
    recorded = load_manifest()[("tree_ORTHOMCL256.nexus", "tree/tree_ORTHOMCL256.nexus")]
    assert query(provdb, "SELECT file_hash_code FROM file WHERE file_name = 'tree_ORTHOMCL256.nexus'") == [(recorded,)]
    before = fingerprint(provdb)

    # Then the activation, whose log gives another hash for the file it produced
    other = "0" * 64
    log.write_text("".join(line.rstrip("\n") + f"\t FileHash: {other}\n"
                           if "FILE_TRANSFER" in line and request_id in line and "TransferType: produced" in line
                           else line for line in full), "utf-8")
    result = importer(provdb, logs / "ec2")
    assert result.returncode == 1
    assert "file tree_ORTHOMCL256.nexus (bucket denethor, path tree/tree_ORTHOMCL256.nexus)" in result.stderr
    assert f"recorded with file_hash_code {recorded}" in result.stderr and other in result.stderr
    assert fingerprint(provdb) == before


def _insert_without_hash(dsn: str) -> None:
    connection = psycopg2.connect(dsn)
    try:
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO file (file_id, file_name, file_bucket, file_path, file_size)"
                           " VALUES (999999, 'x', 'denethor', 'tree/x', 1)")
    finally:
        connection.close()


@pytest.fixture
def final_dump(pg_server, repo_root):
    """``restore(*options)``: the DSN of a new database with the final dump restored by ``pg_restore options``."""
    created = []

    def restore(*options):
        dsn = pg_server.new_empty_database()
        created.append(dsn)
        parts = dict(part.split("=", 1) for part in dsn.split())
        env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
        dump = repo_root / "database" / "final_state" / "pg_dump_final_state.backup"
        subprocess.run([str(pg_server.binaries / "pg_restore"), "-h", parts["host"], "-U", parts["user"],
                        "-d", parts["dbname"], "--no-owner", "--no-privileges", *options, str(dump)],
                       env=env, check=True, capture_output=True, timeout=120)
        return dsn

    yield restore
    for dsn in created:
        pg_server.drop_database(dsn)


def test_a_file_without_a_hash_is_refused_by_the_database(provdb, final_dump, repo_root):
    """In the database of ``database_creation.sql`` and in the final dump, as in the model and in schema.sql."""
    assert File.__table__.c.file_hash_code.nullable is False
    assert "    file_hash_code character varying NOT NULL\n" in (repo_root / "database" / "schema.sql").read_text("utf-8")
    with pytest.raises(psycopg2.errors.NotNullViolation, match="file_hash_code"):
        _insert_without_hash(provdb)

    restored = final_dump("-t", "file")
    assert query(restored, "SELECT count(*), count(file_hash_code), count(DISTINCT file_hash_code) FROM file") \
        == [(1437, 1437, 1234)]
    assert query(restored, "SELECT count(*) FROM file WHERE file_hash_code ~ '^[0-9a-f]{64}$'") == [(1437,)]
    with pytest.raises(psycopg2.errors.NotNullViolation, match="file_hash_code"):
        _insert_without_hash(restored)


def test_creation_model_and_final_dump_agree_on_the_nullable_columns(provdb, final_dump):
    """Every column of the model, of ``database_creation.sql`` and of the final dump (where the table exists in
    more than one of them) is nullable in all or in none."""
    sql = """SELECT c.table_name, c.column_name, c.is_nullable = 'YES' FROM information_schema.columns c
             JOIN information_schema.tables t USING (table_schema, table_name)
             WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE'"""
    creation = {(table, column): nullable for table, column, nullable in query(provdb, sql)}
    final = {(table, column): nullable for table, column, nullable in query(final_dump("--schema-only"), sql)}
    model = {(table.name, column.name): bool(column.nullable)
             for table in File.metadata.sorted_tables for column in table.columns}
    assert {table for table, _column in model} == set(TABLES) and set(model) <= set(creation)
    assert {key: (creation[key], final[key]) for key in creation.keys() & final.keys()
            if creation[key] != final[key]} == {}
    assert {key: (model[key], creation[key]) for key in model if model[key] != creation[key]} == {}
    assert creation[("file", "file_hash_code")] is False


TREE_ORTHOMCL1 = ("tree_ORTHOMCL1.nexus", "tree/tree_ORTHOMCL1.nexus")
NOT_A_SHA256 = {
    "abc": "abc",
    "uppercase": load_manifest()[TREE_ORTHOMCL1].upper(),
    "63 digits": load_manifest()[TREE_ORTHOMCL1][:63],
    "65 digits": load_manifest()[TREE_ORTHOMCL1] + "0",
    "empty": "",
}


@pytest.mark.parametrize("in_manifest", [True, False], ids=["in the manifest", "outside the manifest"])
@pytest.mark.parametrize("value", NOT_A_SHA256.values(), ids=NOT_A_SHA256.keys())
def test_a_filehash_that_is_not_a_sha256_stops_its_activation(provdb, importer, logs, value, in_manifest):
    name = TREE_ORTHOMCL1[0] if in_manifest else "tree_NOT_IN_THE_MANIFEST.nexus"
    change_transfer(tree_log(logs), FIRST_TREE, "produced", file_hash=value,
                    rename=None if in_manifest else (TREE_ORTHOMCL1[0], name))

    result = importer(provdb, logs / "ec2")
    assert result.returncode == 1, result.stdout[-3000:] + result.stderr
    read = "an empty FileHash" if value == "" else f"FileHash {value!r}"
    assert (f"request_id {FIRST_TREE} of activity tree_constructor: the FILE_TRANSFER record of {name} (bucket "
            f"denethor, path tree/{name}) has {read}, which is not a SHA-256 (64 lowercase hexadecimal digits); the "
            "manifest is used only for a record without the field: the activation is not imported") in result.stderr
    assert last_line(result).endswith(STOPS_AT_THE_SAME_POINT)
    # The activation, the first of the execution, wrote nothing
    assert counts_of(provdb, "service_execution", "execution_file", "file") == [(0, 0, 0)]


def counts_of(dsn: str, *tables: str) -> list:
    return query(dsn, "SELECT " + ", ".join(f"(SELECT count(*) FROM {table})" for table in tables))


def all_tables(dsn: str) -> dict:
    """``{table: (rows, md5 of the rows)}`` of every table of the database."""
    names = [name for (name,) in query(dsn, "SELECT table_name FROM information_schema.tables "
                                            "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'")]
    return {name: query(dsn, f"SELECT count(*), md5(coalesce(string_agg(t::text, E'\\n' ORDER BY t::text), ''))"
                             f" FROM {name} t")[0] for name in names}


def test_a_database_with_a_file_without_a_hash_is_refused_before_the_first_write(provdb, importer, logs):
    """As a database restored from the dump of 2025-06-29 without the adjustments, or imported before release 1.1."""
    execute(provdb, "ALTER TABLE file ALTER COLUMN file_hash_code DROP NOT NULL; INSERT INTO file"
                    " (file_name, file_bucket, file_path, file_size) VALUES ('x', 'denethor', 'tree/x', 1)")
    before = all_tables(provdb)
    assert len(before) > len(TABLES)

    result = importer(provdb, logs / "ec2")
    assert result.returncode == 1, result.stdout[-3000:] + result.stderr
    assert "1 file of the database has no file_hash_code: nothing was imported, and no hash was filled in or " \
           "changed." in result.stderr
    assert "apply the adjustments to it first (database/adjustments/README.md" in result.stderr
    assert "If it was imported with a release older than 1.1, fill in the hashes" in result.stderr
    assert last_line(result).endswith(STOPS_AT_THE_SAME_POINT)
    assert all_tables(provdb) == before


def readme_update(repo_root: Path, sha256: str) -> str:
    """The ``UPDATE`` of the README that fixes the row of file, with ``sha256``."""
    readme = (repo_root / "README.md").read_text("utf-8")
    (block,) = re.findall(r"```sql\n(UPDATE file SET file_hash_code = .*?)```", readme, re.S)
    assert "'<sha256 of the file>'" in block
    return block.replace("<sha256 of the file>", sha256)


def test_a_wrong_hash_recorded_first_is_refused_until_the_row_of_file_is_fixed(provdb, other_db, importer, logs,
                                                                               repo_root):
    """The hash of tree_ORTHOMCL1.nexus is changed in the record of the activation that produces it: the import
    records the wrong value and refuses the activation that consumes the file; with the log corrected it still
    refuses; after the UPDATE of the README it completes, with the content of an import of the correct log."""
    log = tree_log(logs)
    correct = log.read_text("utf-8")
    wrong = "1" * 64
    change_transfer(log, FIRST_TREE, "produced", file_hash=wrong)
    right = sha256_of_file(str(repo_root / "resources" / "data" / "tree_files" / TREE_ORTHOMCL1[0]))
    assert right == load_manifest()[TREE_ORTHOMCL1] != wrong
    refusal = (f"file {TREE_ORTHOMCL1[0]} (bucket denethor, path {TREE_ORTHOMCL1[1]}) is recorded with "
               f"file_hash_code {wrong}, and the log (or the manifest, for a log without FileHash) gives {right}: "
               "nothing of the activation was written, and the recorded value was not changed. Probable causes: a "
               "copy of the file with other line endings (CRLF), the same location rewritten with other content, "
               "or an altered log. Ways out: import the execution into another database; or check the bytes of the "
               "file (sha256sum) and, if the recorded value is the wrong one, fix the row of file (README.md, "
               "\"2. Import a run\").")
    recorded_hash = "SELECT file_hash_code FROM file WHERE file_name = 'tree_ORTHOMCL1.nexus'"
    consumers = ("SELECT count(*) FROM execution_file JOIN file USING (file_id) JOIN service_execution USING (se_id)"
                 " JOIN workflow_activity USING (activity_id)"
                 " WHERE file_name = 'tree_ORTHOMCL1.nexus' AND activity_name = 'subtree_constructor'")

    for attempt in ("wrong log", "corrected log"):
        result = importer(provdb, logs / "ec2")
        assert result.returncode == 1, (attempt, result.stdout[-3000:] + result.stderr)
        assert "of activity subtree_constructor: " + refusal in result.stderr, attempt
        assert last_line(result).endswith(STOPS_AT_THE_SAME_POINT), attempt
        assert query(provdb, recorded_hash) == [(wrong,)], attempt
        assert query(provdb, consumers) == [(0,)], attempt
        log.write_text(correct, "utf-8")

    execute(provdb, readme_update(repo_root, right))
    fixed = importer(provdb, logs / "ec2")
    assert fixed.returncode == 0, fixed.stdout[-3000:] + fixed.stderr
    reference = importer(other_db, logs / "ec2")
    assert reference.returncode == 0, reference.stdout[-3000:] + reference.stderr
    assert content(provdb) == content(other_db)


def test_the_last_line_says_whether_running_the_import_again_gets_past_the_error(provdb, importer, logs):
    aggregator = logs / "ec2" / f"log_{EC2_TAG}_maf_database_aggregator.log"
    saved = aggregator.read_bytes()
    aggregator.unlink()
    other_error = importer(provdb, logs / "ec2")
    assert other_error.returncode == 1 and "log files not found" in other_error.stderr
    assert last_line(other_error).endswith(RUN_AGAIN) and STOPS_AT_THE_SAME_POINT not in other_error.stderr
    aggregator.write_bytes(saved)

    change_transfer(tree_log(logs), FIRST_TREE, "produced", file_hash="abc")
    hash_error = importer(provdb, logs / "ec2")
    assert hash_error.returncode == 1 and "FileHash 'abc'" in hash_error.stderr
    assert last_line(hash_error).endswith(STOPS_AT_THE_SAME_POINT) and RUN_AGAIN not in hash_error.stderr


def test_a_file_with_two_hashes_in_one_activation_stops_it_with_nothing_written(provdb, importer, logs):
    """The activation consumes and produces the same location with different FileHash."""
    log = tree_log(logs)
    consumed = load_manifest()[("ORTHOMCL1", "data/full_dataset/ORTHOMCL1")]
    produced = "1" * 64
    change_transfer(log, FIRST_TREE, "consumed", file_hash=consumed)
    change_transfer(log, FIRST_TREE, "produced", file_hash=produced,
                    rename=("tree/tree_ORTHOMCL1.nexus", "data/full_dataset/ORTHOMCL1"))
    change_transfer(log, FIRST_TREE, "produced", rename=("FileName: tree_ORTHOMCL1.nexus", "FileName: ORTHOMCL1"))

    result = importer(provdb, logs / "ec2")
    assert result.returncode == 1, result.stdout[-3000:] + result.stderr
    assert (f"request_id {FIRST_TREE} of activity tree_constructor: file ORTHOMCL1 (bucket denethor, path "
            f"data/full_dataset/ORTHOMCL1) has two hashes: {consumed} and {produced}") in result.stderr
    assert counts_of(provdb, "service_execution", "execution_file", "file") == [(0, 0, 0)]
    assert last_line(result).endswith(STOPS_AT_THE_SAME_POINT) and RUN_AGAIN not in result.stderr
    assert "Traceback" not in result.stderr


def test_the_filehash_of_a_log_is_read_when_the_run_metadata_does_not_list_it(provdb, importer, logs):
    """The run metadata of ``lambda/`` (written before release 1.1) lists the FILE_TRANSFER fields without FileHash;
    a file outside the manifest with a FileHash in the log is imported with it."""
    metadata = json.loads((logs / "lambda" / "run_metadata_two_executions.json").read_text("utf-8"))
    fields = metadata["statistics_info"]["default_statistics"]["FILE_TRANSFER"]
    assert fields and all(field["searchKey"] != "FileHash" for field in fields)
    log = logs / "lambda" / "log_wetag_1745600458735_tree_constructor_512.log"
    events = json.loads(log.read_text("utf-8"))
    (event,) = [e for e in events
                if "TransferType: produced" in e["message"] and "tree_ORTHOMCL1.nexus" in e["message"]]
    event["message"] = event["message"].replace("tree_ORTHOMCL1.nexus", "tree_NOT_IN_THE_MANIFEST.nexus") \
        .rstrip("\n") + "\t FileHash: " + "2" * 64 + "\n"
    log.write_text(json.dumps(events), "utf-8")

    result = importer(provdb, logs / "lambda")
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    assert query(provdb, "SELECT file_hash_code FROM file WHERE file_name = 'tree_NOT_IN_THE_MANIFEST.nexus'") \
        == [("2" * 64,)]
