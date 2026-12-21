"""The Lambda client of the run scripts: it waits longer than any function timeout for the response and sends each
request once, so that an activation is never invoked twice.

No request leaves the machine: a ``before-send`` handler answers in place of AWS, or fails as a read timeout does.
"""
import json
from types import SimpleNamespace

import boto3
import botocore.awsrequest
import botocore.exceptions
import pytest

from denethor import constants as const
from denethor.executor import execution_manager, invoker_lambda


@pytest.fixture
def aws(monkeypatch, tmp_path):
    """The Lambda clients ``invoker_lambda`` creates, with fake credentials, no configuration file of the user, and
    ``aws.answer(request)`` in place of AWS. ``aws.sent`` has the URL of each request sent."""
    for name in ("AWS_PROFILE", "AWS_RETRY_MODE", "AWS_MAX_ATTEMPTS", "AWS_ENDPOINT_URL", "AWS_ENDPOINT_URL_LAMBDA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "credentials"))
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")

    state = SimpleNamespace(clients=[], sent=[], answer=None)
    real_client = boto3.client

    def before_send(request, **kwargs):
        state.sent.append(request.url)
        return state.answer(request)

    def client(*args, **kwargs):
        created = real_client(*args, **kwargs)
        created.meta.events.register("before-send.lambda.Invoke", before_send)
        state.clients.append(created)
        return created

    monkeypatch.setattr(boto3, "client", client)
    return state


def _invoke():
    """Calls ``invoker_lambda.invoke`` as the run scripts do."""
    return invoker_lambda.invoke(function_name="tree_constructor", memory=128, timeout=invoker_lambda.READ_TIMEOUT_S,
                                 async_invoke=False, payload={"input_data": ["ORTHOMCL1"], "index_data": None})


def test_the_client_waits_longer_than_the_lambda_maximum_and_sends_the_request_once(aws):
    body = json.dumps({"request_id": "uuid_1", "produced_data": ["tree_ORTHOMCL1.nexus"]}).encode()
    aws.answer = lambda request: botocore.awsrequest.AWSResponse(
        request.url, 200, {"Content-Type": "application/json", "Content-Length": str(len(body))}, _RawBody(body))

    assert _invoke() == {"request_id": "uuid_1", "produced_data": ["tree_ORTHOMCL1.nexus"]}
    assert len(aws.sent) == 1 and aws.sent[0].endswith("/functions/tree_constructor_128/invocations")
    config = aws.clients[-1].meta.config
    assert invoker_lambda.LAMBDA_MAX_TIMEOUT_S == 900
    assert config.read_timeout == invoker_lambda.READ_TIMEOUT_S > invoker_lambda.LAMBDA_MAX_TIMEOUT_S
    assert config.retries["total_max_attempts"] == 1


def test_after_a_read_timeout_the_request_is_not_sent_again(aws):
    def timed_out(request):
        raise botocore.exceptions.ReadTimeoutError(endpoint_url=request.url)

    aws.answer = timed_out
    with pytest.raises(botocore.exceptions.ReadTimeoutError):
        _invoke()
    # with the default retry settings of boto3, the request is sent five times: five invocations of the function
    assert len(aws.sent) == 1


def test_the_execution_manager_gives_the_lambda_client_the_read_timeout(monkeypatch):
    calls = []
    monkeypatch.setattr(invoker_lambda, "invoke", lambda **kwargs: calls.append(kwargs) or {"produced_data": []})

    execution_manager.execute_by_provider("wetag_1", const.AWS_LAMBDA, "tree_constructor", None, 128,
                                          ["ORTHOMCL1"], 0, {const.AWS_LAMBDA: {}})

    assert len(calls) == 1
    assert calls[0]["timeout"] == invoker_lambda.READ_TIMEOUT_S
    assert (calls[0]["function_name"], calls[0]["memory"], calls[0]["async_invoke"]) == ("tree_constructor", 128, False)


class _RawBody:
    """The raw body of a response, as urllib3 gives it to botocore."""

    def __init__(self, data):
        self._data = data

    def stream(self, *args, **kwargs):
        yield self.read()

    def read(self, *args, **kwargs):
        data, self._data = self._data, b""
        return data
