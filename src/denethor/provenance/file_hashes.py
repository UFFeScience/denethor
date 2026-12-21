"""The SHA-256 of the files, in the provenance import.

Since release 1.1 each ``FILE_TRANSFER`` record carries ``FileHash``, the SHA-256 of the bytes of the file, computed by
the activation outside the measured transfer. The logs written before it have none: for them the hash comes from
``database/file_hashes.csv``, the manifest of the 1,437 files of the published executions (``file_name;file_path;
sha256``, the values of adjustment 03, written by ``database/adjustments/03_generate_file_hash_code.py``), looked up
by file name and path. The manifest applies only to a record without the field: a ``FileHash`` that is present must
be 64 lowercase hexadecimal digits (an empty one included, it is an error). A file with neither is refused, and so is
a file already recorded with another hash
(:meth:`denethor.core.service.FileService.FileService.process_files_in_batch`).
"""
import csv
import re
from functools import lru_cache
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[3] / "database" / "file_hashes.csv"
MANIFEST_COLUMNS = ["file_name", "file_path", "sha256"]
SHA256 = re.compile(r"[0-9a-f]{64}")


class FileHashError(ValueError):
    """A refusal of the import because of the hash of a file, which importing again does not get past: a
    ``FileHash`` that is not a SHA-256, a file without ``FileHash`` outside the manifest, a database with files
    without a hash, a hash other than the one recorded for the file, or one file with two hashes in an activation."""


class ManifestError(ValueError):
    pass


@lru_cache(maxsize=None)
def load_manifest(path: Path = MANIFEST) -> dict:
    """``{(file_name, file_path): sha256}`` of the manifest.

    Raises ``ManifestError``, with the line, for a header other than ``file_name;file_path;sha256``, a line without
    three columns, a sha256 that is not 64 lowercase hexadecimal digits, or a (file_name, file_path) seen before.
    """
    manifest = {}
    with open(path, newline="", encoding="utf-8") as f:
        for line, row in enumerate(csv.reader(f, delimiter=";"), start=1):
            if line == 1:
                if row != MANIFEST_COLUMNS:
                    raise ManifestError(f"{path}, line 1: the header is {';'.join(row)!r}, not "
                                        f"{';'.join(MANIFEST_COLUMNS)!r}")
                continue
            if len(row) != 3:
                raise ManifestError(f"{path}, line {line}: {len(row)} columns, not 3: {';'.join(row)!r}")
            file_name, file_path, sha256 = row
            if not SHA256.fullmatch(sha256):
                raise ManifestError(f"{path}, line {line}: the sha256 {sha256!r} is not 64 lowercase hexadecimal "
                                    f"digits: {';'.join(row)!r}")
            if (file_name, file_path) in manifest:
                raise ManifestError(f"{path}, line {line}: file {file_name} (path {file_path}) appears twice: "
                                    f"{';'.join(row)!r}")
            manifest[(file_name, file_path)] = sha256
    return manifest


def fill_from_manifest(execution_files: list, activation: str, manifest: dict = None) -> None:
    """Check the ``FileHash`` of each file and give the files without it the hash of the manifest.

    Raises ``FileHashError`` for a ``FileHash`` that is present and is not a SHA-256 (empty included), and for a
    file without ``FileHash`` that is not in the manifest.
    """
    for execution_file in execution_files:
        file = execution_file.file
        value = file.file_hash_code
        if value is not None:
            if not SHA256.fullmatch(value):
                kind = "an empty FileHash" if value == "" else f"FileHash {value!r}"
                raise FileHashError(
                    f"{activation}: the FILE_TRANSFER record of {file.file_name} (bucket {file.file_bucket}, path "
                    f"{file.file_path}) has {kind}, which is not a SHA-256 (64 lowercase hexadecimal digits); the "
                    "manifest is used only for a record without the field: the activation is not imported")
            continue
        if manifest is None:
            manifest = load_manifest()
        file.file_hash_code = manifest.get((file.file_name, file.file_path))
        if file.file_hash_code is None:
            raise FileHashError(
                f"{activation}: the FILE_TRANSFER record of {file.file_name} (path {file.file_path}) has no FileHash "
                f"and the file is not in the manifest {MANIFEST.relative_to(MANIFEST.parents[1])}; the activation "
                "is not imported")
