"""Shared test set-up.

Three guarantees hold for every test, whatever it imports:

* the database variables of the environment are removed and the AWS credentials are dummies;
* a request to AWS or an SSH connection fails immediately;
* a database connection that does not go to the scratch server started for the tests is forced read-only.

Fixtures
    ``pg_server``  a scratch PostgreSQL server (``initdb`` in a temporary folder, Unix socket only), one per session;
    ``provdb``     DSN of a fresh database (provenance schema, no rows) on that server;
    ``repo_root``  root folder of the repository.
"""
from __future__ import annotations

import os
from pathlib import Path

# ---- environment: must run before anything from denethor is imported -------------------------------------------
for _name in ("DENETHOR_DB_HOST", "DENETHOR_DB_PORT", "DENETHOR_DB_DATABASE", "DENETHOR_DB_USER",
              "DENETHOR_DB_PASSWORD", "AWS_PROFILE", "AWS_ACCOUNT_ID"):
    os.environ.pop(_name, None)
os.environ.update({
    "AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing", "AWS_SESSION_TOKEN": "testing",
    "AWS_SECURITY_TOKEN": "testing", "AWS_DEFAULT_REGION": "us-east-1", "AWS_REGION": "us-east-1",
    "AWS_EC2_METADATA_DISABLED": "true", "AWS_CONFIG_FILE": os.devnull, "AWS_SHARED_CREDENTIALS_FILE": os.devnull,
})

import psycopg2  # noqa: E402
import pytest  # noqa: E402

from support.pg import ScratchServer, find_binaries  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]

# ---- database guard --------------------------------------------------------------------------------------------
_scratch_socket_dirs: set[str] = set()
_real_connect = psycopg2.connect


def _guarded_connect(*args, **kwargs):
    connection = _real_connect(*args, **kwargs)
    if connection.info.host not in _scratch_socket_dirs:
        connection.set_session(readonly=True)
    return connection


psycopg2.connect = _guarded_connect


# ---- network guards --------------------------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse_aws(self, request, *args, **kwargs):
        raise AssertionError(f"unexpected request to AWS during a test: {request.method} {request.url}")

    def refuse_ssh(self, hostname, *args, **kwargs):
        raise AssertionError(f"unexpected SSH connection during a test: {hostname}")

    try:
        import botocore.httpsession

        monkeypatch.setattr(botocore.httpsession.URLLib3Session, "send", refuse_aws)
    except ImportError:
        pass
    try:
        import paramiko

        monkeypatch.setattr(paramiko.SSHClient, "connect", refuse_ssh)
    except ImportError:
        pass
    yield


# ---- fixtures --------------------------------------------------------------------------------------------------
@pytest.fixture(scope="session")
def repo_root() -> Path:
    return REPO_ROOT


@pytest.fixture(scope="session")
def pg_server():
    binaries = find_binaries()
    if binaries is None:
        pytest.skip("PostgreSQL server binaries (initdb, pg_ctl) not found; set DENETHOR_TEST_PG_BIN")
    server = ScratchServer(binaries)
    _scratch_socket_dirs.add(server.socket_dir)
    try:
        server.start()
        yield server
    finally:
        server.stop()
        _scratch_socket_dirs.discard(server.socket_dir)


@pytest.fixture
def provdb(pg_server) -> str:
    dsn = pg_server.new_database()
    yield dsn
    pg_server.drop_database(dsn)


def pytest_collection_modifyitems(items):
    for item in items:
        if "provdb" in getattr(item, "fixturenames", ()) or "pg_server" in getattr(item, "fixturenames", ()):
            item.add_marker(pytest.mark.pg)
