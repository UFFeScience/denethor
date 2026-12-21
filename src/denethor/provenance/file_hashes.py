"""The SHA-256 of the files, in the provenance import.

Since release 1.1 each ``FILE_TRANSFER`` record carries ``FileHash``, the SHA-256 of the bytes of the file, computed by
the activation outside the measured transfer. The logs written before it have none: for them the hash comes from
``database/file_hashes.csv``, the manifest of the 1,437 files of the published executions (``file_name;file_path;
sha256``, the values of adjustment 03, written by ``database/adjustments/03_generate_file_hash_code.py``), looked up
by file name and path. A file with neither is refused, and so is a file already recorded with another hash
(:meth:`denethor.core.service.FileService.FileService.process_files_in_batch`).
"""
import csv
from functools import lru_cache
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[3] / "database" / "file_hashes.csv"


class FileHashError(ValueError):
    pass


@lru_cache(maxsize=None)
def load_manifest(path: Path = MANIFEST) -> dict:
    """``{(file_name, file_path): sha256}`` of the manifest."""
    with open(path, newline="", encoding="utf-8") as f:
        return {(row["file_name"], row["file_path"]): row["sha256"] for row in csv.DictReader(f, delimiter=";")}


def fill_from_manifest(execution_files: list, activation: str, manifest: dict = None) -> None:
    """Give the files without ``FileHash`` the hash of the manifest; raise ``FileHashError`` for one not in it."""
    for execution_file in execution_files:
        file = execution_file.file
        if file.file_hash_code:
            continue
        if manifest is None:
            manifest = load_manifest()
        file.file_hash_code = manifest.get((file.file_name, file.file_path))
        if file.file_hash_code is None:
            raise FileHashError(
                f"{activation}: the FILE_TRANSFER record of {file.file_name} (path {file.file_path}) has no FileHash "
                f"and the file is not in the manifest {MANIFEST.relative_to(MANIFEST.parents[1])}; the activation "
                "is not imported")
