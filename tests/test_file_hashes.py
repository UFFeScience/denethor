"""The SHA-256 of the files: the files of ``resources/data``, the manifest ``database/file_hashes.csv`` and adjustment
03 hold the same 1,437 values, and the function that the activations use gives them.

The manifest is what the provenance import reads for the logs that have no ``FileHash`` (written before release
1.1); adjustment 03 writes the same values into the database restored from the dump of 2025-06-29. A manifest with a
line that is not ``file_name;file_path;sha256`` (three columns, 64 lowercase hexadecimal digits, a pair seen once) is
refused with the line, and a file is looked up in it by its name and its path together.
"""
import hashlib
import random
import re
import subprocess
import sys
from collections import Counter
from types import SimpleNamespace

import pytest

from denethor.provenance.file_hashes import MANIFEST, FileHashError, ManifestError, fill_from_manifest, load_manifest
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
    """Without ``--regenerate-mafdb`` (about 30 minutes), which compares the regenerated mafdb with resources/data."""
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


def test_sha256_of_file_reads_every_block(tmp_path):
    """A file of more than two blocks of 1 MiB whose size is not a multiple of the block."""
    data = random.Random(7).randbytes(2 * (1 << 20) + 12345)
    path = tmp_path / "large"
    path.write_bytes(data)
    assert sha256_of_file(str(path)) == hashlib.sha256(data).hexdigest()


HEADER = "file_name;file_path;sha256"
SHA = "0123456789abcdef" * 4


@pytest.mark.parametrize("lines, error", [
    (["file_name;file_path", f"a;tree/a;{SHA}"], "line 1: the header is 'file_name;file_path', not "
                                                 "'file_name;file_path;sha256'"),
    ([HEADER, "a;tree/a"], "line 2: 2 columns, not 3: 'a;tree/a'"),
    ([HEADER, f"a;tree/a;{SHA};x"], f"line 2: 4 columns, not 3: 'a;tree/a;{SHA};x'"),
    ([HEADER, f"a;tree/a;{SHA}", f"b;tree/b;{SHA.upper()}"], f"line 3: the sha256 '{SHA.upper()}' is not 64 lowercase"),
    ([HEADER, f"a;tree/a;{SHA[:63]}"], f"line 2: the sha256 '{SHA[:63]}' is not 64 lowercase"),
    ([HEADER, f"a;tree/a;{SHA}0"], f"line 2: the sha256 '{SHA}0' is not 64 lowercase"),
    ([HEADER, "a;tree/a;"], "line 2: the sha256 '' is not 64 lowercase"),
    ([HEADER, f"a;tree/a;{SHA}", f"a;tree/a;{SHA[::-1]}"], f"line 3: file a (path tree/a) appears twice: "
                                                          f"'a;tree/a;{SHA[::-1]}'"),
], ids=["header", "2 columns", "4 columns", "uppercase", "63 digits", "65 digits", "empty", "repeated pair"])
def test_a_malformed_manifest_is_refused_with_its_line(tmp_path, lines, error):
    path = tmp_path / "file_hashes.csv"
    path.write_text("\n".join(lines) + "\n", "utf-8")
    with pytest.raises(ManifestError, match=re.escape(f"{path}, {error}")):
        load_manifest(path)


def test_the_same_name_in_another_path_is_another_file_of_the_manifest(tmp_path):
    path = tmp_path / "file_hashes.csv"
    path.write_text("\n".join([HEADER, f"a;tree/a;{SHA}", f"a;subtree/a;{SHA}"]) + "\n", "utf-8")
    assert load_manifest(path) == {("a", "tree/a"): SHA, ("a", "subtree/a"): SHA}


def _transfer(name, path):
    """A transfer read from a log without ``FileHash``, with the attributes of ``ExecutionFile`` that the lookup reads
    (the model classes would configure the SQLAlchemy mappers in this process)."""
    return SimpleNamespace(file=SimpleNamespace(file_name=name, file_bucket="denethor", file_path=path,
                                                file_hash_code=None))


def test_the_manifest_is_looked_up_by_the_name_and_the_path_together(tmp_path):
    """Two lines with one name in two paths and two with one path for two names: each file gets the hash of its own
    line, and a file whose name or path is in the manifest only together with another path or name is refused."""
    hashes = {key: hashlib.sha256(repr(key).encode()).hexdigest()
              for key in [("a", "tree/a"), ("a", "subtree/a"), ("b", "mafdb/x"), ("c", "mafdb/x")]}
    path = tmp_path / "file_hashes.csv"
    path.write_text("\n".join([HEADER] + [f"{name};{file_path};{sha}" for (name, file_path), sha in hashes.items()])
                    + "\n", "utf-8")
    manifest = load_manifest(path)

    transfers = [_transfer(name, file_path) for name, file_path in hashes]
    fill_from_manifest(transfers, "activation", manifest)
    assert {(t.file.file_name, t.file.file_path): t.file.file_hash_code for t in transfers} == hashes

    for name, file_path in [("a", "mafdb/a"), ("d", "mafdb/x")]:
        with pytest.raises(FileHashError, match=re.escape(f"{name} (path {file_path}) has no FileHash and the file is "
                                                          "not in the manifest")):
            fill_from_manifest([_transfer(name, file_path)], "activation", manifest)
