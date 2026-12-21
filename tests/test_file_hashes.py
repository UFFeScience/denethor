"""The SHA-256 of the files: the files of ``resources/data``, the manifest ``database/file_hashes.csv`` and adjustment
03 hold the same 1,437 values, and the function that the activations use gives them.

The manifest is what the provenance import reads for the logs that have no ``FileHash`` (written before release
1.1); adjustment 03 writes the same values into the database restored from the dump of 2025-06-29.
"""
import re
import subprocess
import sys
from collections import Counter

from denethor.provenance.file_hashes import MANIFEST, load_manifest
from denethor.utils.file_utils import sha256_of_file

# Folder of resources/data of each group of files (the folder of file_path in the bucket)
DATA_FOLDERS = {"data/full_dataset": "full_dataset", "tree": "tree_files", "subtree": "subtree_files",
                "mafdb": "mafdb_files"}


def local_path(repo_root, file_path):
    group, name = file_path.rsplit("/", 1)
    return repo_root / "resources" / "data" / DATA_FOLDERS[group] / name


def test_the_manifest_has_the_1437_files_of_the_final_state(repo_root):
    manifest = load_manifest()
    groups = Counter(path.rsplit("/", 1)[0] for _name, path in manifest)
    assert groups == {"data/full_dataset": 201, "tree": 201, "subtree": 795, "mafdb": 240}
    assert all(path.endswith("/" + name) for name, path in manifest)
    assert len(set(manifest.values())) == 1234  # distinct contents: some files have the same bytes


def test_the_hash_of_each_file_of_resources_data_is_the_one_of_the_manifest(repo_root):
    manifest = load_manifest()
    different = [path for (_name, path), sha256 in manifest.items()
                 if sha256_of_file(str(local_path(repo_root, path))) != sha256]
    assert different == []
    # and resources/data has no other file in these folders (but the guide tree, .dnd, that ClustalW writes next to an
    # input during a local execution and that .gitignore leaves out)
    on_disk = {f"{group}/{p.name}" for group, folder in DATA_FOLDERS.items()
               for p in (repo_root / "resources" / "data" / folder).iterdir() if p.suffix != ".dnd"}
    assert on_disk == {path for _name, path in manifest}


def test_the_manifest_and_adjustment_03_have_the_same_values(repo_root):
    sql = (repo_root / "database" / "adjustments" / "03_fill_file_hash_code.sql").read_text("utf-8")
    rows = re.findall(r"^    \((\d+), '([^']+)', '([^']+)', (\d+), (\d+), '([0-9a-f]{64})'\)", sql, re.M)
    adjustment = {(name, f"{group}/{name}"): sha256 for _id, name, group, _dump, _local, sha256 in rows}
    assert len(rows) == 1437 and adjustment == load_manifest()
    assert MANIFEST == repo_root / "database" / "file_hashes.csv"


def test_the_generator_of_adjustment_03_writes_the_committed_sql_and_manifest(repo_root, tmp_path):
    """Without ``--regenerate-mafdb`` (about 21 minutes), which compares the regenerated mafdb with resources/data."""
    script = repo_root / "database" / "adjustments" / "03_generate_file_hash_code.py"
    result = subprocess.run([sys.executable, "-B", str(script), "--out", str(tmp_path / "03.sql"),
                             "--manifest", str(tmp_path / "file_hashes.csv")],
                            cwd=repo_root, capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path / "03.sql").read_bytes() == \
        (repo_root / "database" / "adjustments" / "03_fill_file_hash_code.sql").read_bytes()
    assert (tmp_path / "file_hashes.csv").read_bytes() == MANIFEST.read_bytes()


def test_a_copy_with_crlf_line_endings_has_another_hash(repo_root, tmp_path):
    """The Lambda executions read the inputs from a CRLF copy on S3; the hash of the database is the LF one."""
    original = repo_root / "resources" / "data" / "full_dataset" / "ORTHOMCL1"
    data = original.read_bytes()
    assert b"\r" not in data
    copy = tmp_path / "ORTHOMCL1"
    copy.write_bytes(data.replace(b"\n", b"\r\n"))
    expected = load_manifest()[("ORTHOMCL1", "data/full_dataset/ORTHOMCL1")]
    assert sha256_of_file(str(original)) == expected
    assert sha256_of_file(str(copy)) != expected
    # The size in a Lambda log is the one of the CRLF copy
    log = (repo_root / "tests" / "importer" / "fixtures" / "lambda"
           / "log_wetag_1745600458735_tree_constructor_512.log").read_text("utf-8")
    assert set(re.findall(r"FileName: ORTHOMCL1\\t .*?FileSize: (\d+) bytes", log)) == {str(copy.stat().st_size)}
    # The checkout keeps the bytes of resources/data: no line ending conversion
    assert "resources/data/** -text" in (repo_root / ".gitattributes").read_text("utf-8").splitlines()
