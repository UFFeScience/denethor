"""Shared test set-up.

Three guarantees hold for every test, whatever it imports:

* the database variables of the environment are removed and the AWS credentials are dummies;
* a request to AWS, an SSH connection, a socket to another machine (``connect``, ``connect_ex`` and, for UDP,
  ``sendto``) or a name lookup of another machine (``getaddrinfo``, ``gethostbyname``, ``gethostbyname_ex``) fails
  immediately, from the moment this file is imported: a call left at module level in a test file fails during
  collection, before it leaves the machine;
* a database connection that does not go to the scratch server started for the tests is forced read-only.

Two things stay outside the network guards: a subprocess, which does not inherit them (a child Python has them only
if it imports this file again), and the class ``_socket.socket``, whose methods are not the ones patched on
``socket.socket``.

Fixtures
    ``pg_server``  a scratch PostgreSQL server (``initdb`` in a temporary folder, Unix socket only), one per session;
    ``provdb``     DSN of a fresh database (provenance schema, no rows) on that server;
    ``repo_root``  root folder of the repository.
"""
from __future__ import annotations

import os
import socket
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


# ---- network guards: installed at import time, so they also hold while the test modules are collected --------
_LOOPBACK_HOSTS = {None, "", "localhost", "127.0.0.1", "::1"}


def _refuse_aws(self, request, *args, **kwargs):
    raise AssertionError(f"unexpected request to AWS during the tests: {request.method} {request.url}")


def _refuse_ssh(self, hostname, *args, **kwargs):
    raise AssertionError(f"unexpected SSH connection during the tests: {hostname}")


def _is_loopback(host) -> bool:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    return host in _LOOPBACK_HOSTS or (isinstance(host, str) and host.startswith("127."))


def _checked_address(sock, address):
    if sock.family in (socket.AF_INET, socket.AF_INET6) and not _is_loopback(address[0]):
        raise AssertionError(f"unexpected network connection during the tests: {address!r}")


_real_socket_connect = socket.socket.connect
_real_socket_connect_ex = socket.socket.connect_ex
_real_socket_sendto = socket.socket.sendto
_real_getaddrinfo = socket.getaddrinfo
_real_gethostbyname = socket.gethostbyname
_real_gethostbyname_ex = socket.gethostbyname_ex


def _guarded_socket_connect(self, address):
    _checked_address(self, address)
    return _real_socket_connect(self, address)


def _guarded_socket_connect_ex(self, address):
    _checked_address(self, address)
    return _real_socket_connect_ex(self, address)


def _guarded_socket_sendto(self, data, *args):
    _checked_address(self, args[-1])  # sendto(data, address) or sendto(data, flags, address)
    return _real_socket_sendto(self, data, *args)


def _checked_lookup(host):
    if not _is_loopback(host):
        raise AssertionError(f"unexpected name lookup during the tests: {host!r}")


def _guarded_getaddrinfo(host, *args, **kwargs):
    _checked_lookup(host)
    return _real_getaddrinfo(host, *args, **kwargs)


def _guarded_gethostbyname(host):
    _checked_lookup(host)
    return _real_gethostbyname(host)


def _guarded_gethostbyname_ex(host):
    _checked_lookup(host)
    return _real_gethostbyname_ex(host)


socket.socket.connect = _guarded_socket_connect
socket.socket.connect_ex = _guarded_socket_connect_ex
socket.socket.sendto = _guarded_socket_sendto
socket.getaddrinfo = _guarded_getaddrinfo
socket.gethostbyname = _guarded_gethostbyname
socket.gethostbyname_ex = _guarded_gethostbyname_ex

try:
    import botocore.httpsession

    botocore.httpsession.URLLib3Session.send = _refuse_aws
except ImportError:
    pass
try:
    import paramiko

    paramiko.SSHClient.connect = _refuse_ssh
except ImportError:
    pass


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
