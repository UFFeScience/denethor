"""The network guards of ``conftest.py``: a boto3 call, a socket to another machine and a name lookup are refused
before they leave the machine, during the tests and while the test modules are being collected."""
from __future__ import annotations

import shutil
import socket
import subprocess
import sys
from pathlib import Path

import boto3
import pytest

TESTS_DIR = Path(__file__).resolve().parent


@pytest.fixture
def outgoing(monkeypatch):
    """Records every name lookup and socket connection; none must happen."""
    attempts = []

    def record_lookup(host, *args, **kwargs):
        attempts.append(("getaddrinfo", host))
        raise OSError("blocked by the test")

    def record_connect(self, address):
        attempts.append(("connect", address))
        raise OSError("blocked by the test")

    monkeypatch.setattr(socket, "getaddrinfo", record_lookup)
    monkeypatch.setattr(socket.socket, "connect", record_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", record_connect)
    return attempts


@pytest.mark.parametrize("service, operation, params", [
    ("s3", "list_objects_v2", {"Bucket": "example-bucket", "Prefix": "tree"}),
    ("logs", "start_query", {"logGroupName": "/aws/lambda/example", "startTime": 0, "endTime": 1,
                             "queryString": "fields @message"}),
    ("lambda", "invoke", {"FunctionName": "example"}),
])
def test_a_boto3_call_is_refused_without_leaving_the_machine(outgoing, service, operation, params):
    client = boto3.client(service, region_name="us-east-1")
    with pytest.raises(AssertionError, match="unexpected request to AWS"):
        getattr(client, operation)(**params)
    assert outgoing == []


def test_a_socket_to_another_machine_is_refused():
    with pytest.raises(AssertionError, match="unexpected name lookup"):
        socket.getaddrinfo("s3.amazonaws.com", 443)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        with pytest.raises(AssertionError, match="unexpected network connection"):
            sock.connect(("192.0.2.1", 443))  # TEST-NET-1 (RFC 5737)


def test_a_name_lookup_with_gethostbyname_is_refused():
    with pytest.raises(AssertionError, match="unexpected name lookup"):
        socket.gethostbyname("s3.amazonaws.com")


def test_a_name_lookup_with_gethostbyname_ex_is_refused():
    with pytest.raises(AssertionError, match="unexpected name lookup"):
        socket.gethostbyname_ex("s3.amazonaws.com")


def test_a_datagram_to_another_machine_is_refused():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        with pytest.raises(AssertionError, match="unexpected network connection"):
            sock.sendto(b"x", ("192.0.2.1", 53))  # TEST-NET-1 (RFC 5737)


def test_a_call_at_module_level_fails_the_collection(tmp_path):
    """The V1.0 failure: a test module that calls AWS when it is imported. The guard must already hold then.

    The client points at the discard port of this machine, so that the request does not leave it even if the guard
    is broken."""
    shutil.copy(TESTS_DIR / "conftest.py", tmp_path / "conftest.py")
    shutil.copytree(TESTS_DIR / "support", tmp_path / "support", ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_calls_aws_on_import.py").write_text(
        "import boto3\n"
        "boto3.client('s3', region_name='us-east-1', endpoint_url='http://127.0.0.1:9')"
        ".list_objects_v2(Bucket='example-bucket')\n"
        "\n"
        "def test_nothing():\n"
        "    pass\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--collect-only", str(tmp_path)],
        cwd=tmp_path, capture_output=True, text=True, timeout=120,
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "unexpected request to AWS during the tests: GET http://127.0.0.1:9/example-bucket" in output, output
    assert "1 error" in output, output
