"""Fixtures of the tests of the provenance import script (``src/import_provenace_using_metadata_file.py``).

The script runs as the user runs it, in a subprocess, with ``--offline`` and the ``DENETHOR_DB_*`` variables pointed
at a scratch database. The logs in ``fixtures/`` are cut from the archived logs of ``resources/logs/``, line by line:

* ``lambda/``: two executions of run 4 on AWS Lambda (``wetag_1745600458735`` at 512 MB and ``wetag_1745601560556``
  at 1024 MB), in one run metadata file of the group layout. Each log keeps the first activations of its function
  (two of ``tree_constructor`` and ``subtree_constructor``, one of the other two) and, in ``maf_database_creator``
  and ``maf_database_aggregator``, only the first consumed ``FILE_TRANSFER`` records (``CONSUMED_FILES_INFO`` keeps
  the counts of the full activation). The records written through ``logging`` appear twice,
  as CloudWatch saved them; the input lists of the metadata are reduced to the inputs kept.
* ``ec2/``: one execution of run 1 on AWS EC2 (``wetag_1745013809114``, two input files), whole: the plain-text
  logs and the run metadata of the per-execution layout, which carries no ``provider_info``, ``workflow_info`` or
  ``statistics_info``.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from import_helpers import FIXTURES, run_import


@pytest.fixture
def logs(tmp_path) -> Path:
    """A copy of ``fixtures/`` that a test may change (``logs / "lambda"``, ``logs / "ec2"``)."""
    target = tmp_path / "logs"
    shutil.copytree(FIXTURES, target)
    return target


@pytest.fixture
def importer(repo_root, tmp_path):
    """``importer(dsn, *paths)``: the completed process of one run of the import script."""
    def _run(dsn, *paths):
        return run_import(dsn, *paths, repo_root=repo_root, cwd=tmp_path)
    return _run


@pytest.fixture
def other_db(pg_server):
    """A second empty scratch database, for a reference import."""
    dsn = pg_server.new_database()
    yield dsn
    pg_server.drop_database(dsn)
