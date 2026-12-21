"""The SHA-256 of the files from the activation to the database.

* an execution in EC2 mode (in this process, on the files of ``resources/data``) writes ``FileHash`` in each
  ``FILE_TRANSFER`` record: the hash of the bytes on disk, the one of the manifest ``database/file_hashes.csv``;
* the import writes it to ``file.file_hash_code``; a log without ``FileHash`` (before release 1.1) takes it from the
  manifest, by file name and path;
* a file in neither stops its activation, and a hash other than the recorded one stops the import with nothing
  written: both end with code 1;
* ``file.file_hash_code`` is ``NOT NULL`` in the database of ``database_creation.sql`` and in the final dump.
"""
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

from import_helpers import EC2_TAG, TABLES, fingerprint, query, run_import

pytestmark = pytest.mark.pg

INPUTS = ("ORTHOMCL1", "ORTHOMCL256")
FILE_TRANSFER = re.compile(r"FILE_TRANSFER (RequestId: .*)$")
SHA256 = re.compile(r"[0-9a-f]{64}")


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
