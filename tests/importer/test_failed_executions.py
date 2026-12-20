"""An execution recorded as failed is imported, with its error message, and the instance generator does not use it.

* ``workflow_execution.info`` gets ``FAILED: <errors of the run metadata>``;
* the logs are read up to the activity where the execution stopped; the activities after it never ran, and the one
  where it stopped may have no log;
* the error lines of an activation in its log go to ``service_execution.error_message``;
* importing again writes nothing, as for any execution.
"""
import json

import psycopg2
import pytest
from sqlalchemy import create_engine

from denethor.instance_generator import InstanceGenerator, InstanceGeneratorError
from denethor.utils import log_utils as dlu
from import_helpers import EC2_TAG, LAMBDA_TAGS, fingerprint, query

ERROR = "maf_database_creator: Exception: Function error: Unhandled, {\"errorMessage\": \"boom\"}"


def _failed_lambda_execution(folder, tag, failed_activity, error=ERROR):
    """A run metadata file in ``folder`` with the execution ``tag`` of the Lambda fixture, recorded as failed."""
    metadata = json.loads((folder / "run_metadata_two_executions.json").read_text("utf-8"))
    entry = metadata["executions"][tag]
    entry["errors"] = [error]
    entry["failed_activity"] = failed_activity
    metadata["executions"] = {tag: entry}
    target = folder / "run_metadata_failed.json"
    target.write_text(json.dumps(metadata, indent=4), "utf-8")
    return target


def _insert_before_end(log_file, message):
    """Add an event with ``message`` to the first activation of a saved CloudWatch log, before its END line."""
    events = json.loads(log_file.read_text("utf-8"))
    end = next(i for i, e in enumerate(events) if e["message"].startswith("END RequestId:"))
    events.insert(end, {**events[end], "message": message})
    log_file.write_text(json.dumps(events, indent=4), "utf-8")
    return dlu.get_request_id(events[end + 1]["message"])


@pytest.mark.pg
def test_a_failed_execution_is_imported_with_its_error(provdb, importer, logs):
    folder = logs / "lambda"
    tag = LAMBDA_TAGS[0]
    (folder / f"log_{tag}_maf_database_aggregator_512.log").unlink()  # never ran
    failing = _insert_before_end(folder / f"log_{tag}_maf_database_creator_512.log",
                                 "[ERROR] Exception: boom\nTraceback (most recent call last):\n  File \"x.py\"\n")
    metadata = _failed_lambda_execution(folder, tag, "maf_database_creator")

    result = importer(provdb, metadata)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    assert f"failed (FAILED: {ERROR})" in result.stdout
    assert query(provdb, "SELECT execution_tag, info FROM workflow_execution") == [(tag, f"FAILED: {ERROR}")]
    activations = dict(query(provdb, """SELECT a.activity_name, count(*) FROM service_execution se
                                        JOIN workflow_activity a USING (activity_id) GROUP BY 1"""))
    assert set(activations) == {"tree_constructor", "subtree_constructor", "maf_database_creator"}
    assert query(provdb, "SELECT request_id, error_message FROM service_execution WHERE error_message IS NOT NULL"
                 ) == [(failing, "Exception: boom")]

    before = fingerprint(provdb)
    again = importer(provdb, metadata)
    assert again.returncode == 0, again.stdout[-3000:] + again.stderr
    assert fingerprint(provdb) == before


@pytest.mark.pg
def test_the_step_where_the_execution_stopped_may_have_no_log(provdb, importer, logs):
    folder = logs / "ec2"
    (folder / f"log_{EC2_TAG}_maf_database_aggregator.log").unlink()
    metadata_file = next(folder.glob("wetag_*.json"))
    metadata = json.loads(metadata_file.read_text("utf-8"))
    metadata["errors"] = ["maf_database_aggregator: MemoryError: "]
    metadata["failed_activity"] = "maf_database_aggregator"
    metadata_file.write_text(json.dumps(metadata, indent=4), "utf-8")

    result = importer(provdb, metadata_file)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    assert query(provdb, "SELECT info FROM workflow_execution") == [("FAILED: maf_database_aggregator: MemoryError: ",)]
    names = {row[0] for row in query(provdb, """SELECT DISTINCT a.activity_name FROM service_execution se
                                                JOIN workflow_activity a USING (activity_id)""")}
    assert names == {"tree_constructor", "subtree_constructor", "maf_database_creator"}


@pytest.mark.pg
def test_a_completed_execution_still_needs_every_log(provdb, importer, logs):
    (logs / "ec2" / f"log_{EC2_TAG}_maf_database_aggregator.log").unlink()
    result = importer(provdb, next((logs / "ec2").glob("wetag_*.json")))
    assert result.returncode == 1
    assert "log files not found" in result.stdout + result.stderr
    assert query(provdb, "SELECT count(*) FROM workflow_execution") == [(0,)]


@pytest.mark.pg
def test_the_instance_generator_does_not_use_a_failed_execution(provdb, importer, logs):
    folder = logs / "lambda"
    tag = LAMBDA_TAGS[0]
    result = importer(provdb, _failed_lambda_execution(folder, tag, "maf_database_aggregator"))
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    ((we_id,),) = query(provdb, "SELECT we_id FROM workflow_execution")

    engine = create_engine("postgresql+psycopg2://", creator=lambda: psycopg2.connect(provdb))
    try:
        with engine.connect() as conn:
            generator = InstanceGenerator(conn)
            with pytest.raises(InstanceGeneratorError, match=f"{we_id}: FAILED: "):
                generator.groups([we_id])
            assert generator.groups([we_id], optional=[we_id]) == []
            assert generator.left_out == [(we_id, f"FAILED: {ERROR}")]
    finally:
        engine.dispose()


def test_error_lines_are_matched_to_their_activation():
    stream, other = "2025/04/25/[$LATEST]aaa", "2025/04/25/[$LATEST]bbb"
    first, second, third = (f"{n}" * 8 + "-1111-2222-3333-444444444444" for n in "123")
    logs = [
        {"logStreamName": stream, "message": f"START RequestId: {first} Version: $LATEST\n"},
        {"logStreamName": other, "message": f"START RequestId: {second} Version: $LATEST\n"},
        {"logStreamName": stream, "message": "[ERROR] ValueError: bad input\nTraceback (most recent call last):\n"},
        {"logStreamName": stream, "message": f"[ERROR]\t2025-04-25T17:02:18.669Z\t{first}\tS3 upload failed\n"},
        {"logStreamName": stream, "message": "[ERROR] 2025-04-25T17:02:18GMT S3 upload failed\n"},
        {"logStreamName": other, "message": f"2025-04-25T17:03:00.000Z {second} Task timed out after 3.00 seconds\n"},
        {"logStreamName": stream, "message": f"END RequestId: {first}\n"},
        {"logStreamName": stream, "message": "[ERROR] ValueError: outside any activation\n"},
        {"logStreamName": stream, "message": f"START RequestId: {third} Version: $LATEST\n"},
        {"logStreamName": stream, "message": "[INFO] 2025-04-25T17:02:18GMT all fine\n"},
        {"logStreamName": stream, "message": f"END RequestId: {third}\n"},
    ]
    assert dlu.error_messages_by_request(logs) == {
        first: ["ValueError: bad input", "S3 upload failed"],
        second: ["Task timed out after 3.00 seconds"],
    }
    # A VM log carries the level in logLevel, and request ids that are not UUIDs.
    vm = [
        {"logStreamName": "vm", "logLevel": "INFO", "message": "START RequestId: uuid_1 Activity: x"},
        {"logStreamName": "vm", "logLevel": "ERROR", "message": "transfer failed"},
        {"logStreamName": "vm", "logLevel": "INFO", "message": "END RequestId: uuid_1"},
    ]
    assert dlu.error_messages_by_request(vm) == {"uuid_1": ["transfer failed"]}
