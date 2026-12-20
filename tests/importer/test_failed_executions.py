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


# ---- on a VM, the activation that raised has no END record

VM_ERROR = "maf_database_creator: PermissionError: [Errno 13] Permission denied: '/nonexistent'"


def _cut_after_second_start(log_file):
    """Keep the first activation of a plain-text VM log whole and the second up to its START line (it raised)."""
    lines = log_file.read_text("utf-8").splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if " START RequestId: " in line]
    log_file.write_text("".join(lines[: starts[1] + 1]), "utf-8")
    return lines[starts[1]].split("RequestId: ")[1].split()[0]


def _ec2_metadata(folder):
    path = next(folder.glob("wetag_*.json"))
    return path, json.loads(path.read_text("utf-8"))


@pytest.mark.pg
def test_on_a_vm_the_activation_that_raised_is_recorded_with_the_end_of_the_execution(provdb, importer, logs):
    folder = logs / "ec2"
    (folder / f"log_{EC2_TAG}_maf_database_aggregator.log").unlink()  # never ran
    unfinished = _cut_after_second_start(folder / f"log_{EC2_TAG}_maf_database_creator.log")
    path, metadata = _ec2_metadata(folder)
    metadata["errors"], metadata["failed_activity"] = [VM_ERROR], "maf_database_creator"
    path.write_text(json.dumps(metadata, indent=4), "utf-8")

    result = importer(provdb, path)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    assert query(provdb, "SELECT info FROM workflow_execution") == [(f"FAILED: {VM_ERROR}",)]
    rows = query(provdb, """SELECT se.request_id, se.end_time = we.end_time, se.duration, se.error_message
                            FROM service_execution se JOIN workflow_execution we USING (we_id)
                            JOIN workflow_activity a USING (activity_id)
                            WHERE a.activity_name = 'maf_database_creator' ORDER BY se.start_time""")
    (complete, raised) = rows
    # The complete activation of the same activity is imported as usual; the one that raised ends with the execution.
    assert complete[1] is False and complete[3] is None
    assert raised[0] == unfinished and raised[1] is True and raised[3] == VM_ERROR
    assert 100 < raised[2] < 140  # from its START (22:03:29.978) to the end of the execution (22:03:30.098), in ms

    before = fingerprint(provdb)
    again = importer(provdb, path)
    assert again.returncode == 0, again.stdout[-3000:] + again.stderr
    assert fingerprint(provdb) == before and "warning:" not in again.stderr


@pytest.mark.pg
def test_a_completed_execution_with_an_activation_without_end_is_an_error(provdb, importer, logs):
    folder = logs / "ec2"
    unfinished = _cut_after_second_start(folder / f"log_{EC2_TAG}_maf_database_creator.log")
    path, _ = _ec2_metadata(folder)
    result = importer(provdb, path)
    assert result.returncode == 1
    assert (f"ServiceExecution is missing end_time for: request_id {unfinished} of activity maf_database_creator "
            "(no END record: a truncated log)") in result.stdout + result.stderr


@pytest.mark.pg
def test_a_failed_execution_between_two_completed_ones_lets_the_three_be_imported(provdb, importer, logs):
    """One run metadata file, three executions on a VM; the second failed in maf_database_creator."""
    source = logs / "ec2"
    _, base = _ec2_metadata(source)
    folder = logs / "three"
    folder.mkdir()
    tags = [EC2_TAG, "wetag_1745013809115", "wetag_1745013809116"]
    for tag in tags:
        for log in source.glob(f"log_{EC2_TAG}_*.log"):
            (folder / log.name.replace(EC2_TAG, tag)).write_text(log.read_text("utf-8"), "utf-8")
    (folder / f"log_{tags[1]}_maf_database_aggregator.log").unlink()
    _cut_after_second_start(folder / f"log_{tags[1]}_maf_database_creator.log")

    def entry(errors):
        return {"n_files": 2, "memory": 1024, "workflow_start_time_ms": base["workflow_start_time_ms"],
                "workflow_end_time_ms": base["workflow_end_time_ms"], "workflow_runtime_data": base["runtime_data"],
                "workflow_steps": base["workflow_steps"], "errors": errors,
                **({"failed_activity": "maf_database_creator"} if errors else {})}

    metadata = folder / "run_metadata_three.json"
    metadata.write_text(json.dumps({
        "env_properties": base["env_properties"],
        "executions": {tags[0]: entry([]), tags[1]: entry([VM_ERROR]), tags[2]: entry([])},
    }, indent=4), "utf-8")

    result = importer(provdb, metadata)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    assert query(provdb, "SELECT execution_tag, info FROM workflow_execution ORDER BY 1") == [
        (tags[0], None), (tags[1], f"FAILED: {VM_ERROR}"), (tags[2], None)]
    by_execution = dict(query(provdb, """SELECT we.execution_tag, count(*) FROM service_execution
                                         JOIN workflow_execution we USING (we_id) GROUP BY 1"""))
    assert by_execution[tags[0]] == by_execution[tags[2]] == by_execution[tags[1]] + 1  # no aggregator in the 2nd

    before = fingerprint(provdb)
    again = importer(provdb, metadata)
    assert again.returncode == 0, again.stdout[-3000:] + again.stderr
    assert fingerprint(provdb) == before


def _fail_at_the_creator(folder, cut="maf_database_creator", failed_activity="maf_database_creator", **times):
    """The EC2 fixture as an execution that failed: the log of ``cut`` ends at the START of its second activation."""
    aggregator = folder / f"log_{EC2_TAG}_maf_database_aggregator.log"
    if aggregator.exists():
        aggregator.unlink()
    unfinished = _cut_after_second_start(folder / f"log_{EC2_TAG}_{cut}.log")
    path, metadata = _ec2_metadata(folder)
    metadata["errors"] = [VM_ERROR]
    if failed_activity:
        metadata["failed_activity"] = failed_activity
    metadata.update(times)
    path.write_text(json.dumps(metadata, indent=4), "utf-8")
    return path, unfinished


@pytest.mark.pg
def test_an_activation_without_end_before_the_failed_activity_is_an_error(provdb, importer, logs):
    path, unfinished = _fail_at_the_creator(logs / "ec2", cut="subtree_constructor")
    result = importer(provdb, path)
    assert result.returncode == 1
    assert (f"ServiceExecution is missing end_time for: request_id {unfinished} of activity subtree_constructor "
            "(no END record: a truncated log)") in result.stdout + result.stderr


@pytest.mark.pg
def test_without_failed_activity_an_activation_without_end_is_an_error(provdb, importer, logs):
    path, unfinished = _fail_at_the_creator(logs / "ec2", failed_activity=None)
    result = importer(provdb, path)
    assert result.returncode == 1
    assert (f"ServiceExecution is missing end_time for: request_id {unfinished} of activity maf_database_creator "
            "(no END record: a truncated log)") in result.stdout + result.stderr


@pytest.mark.pg
def test_an_activation_without_end_that_starts_after_the_end_of_the_execution_is_refused(provdb, importer, logs):
    # its START is at 22:03:29.978; the execution ends 100 ms before
    path, unfinished = _fail_at_the_creator(logs / "ec2", workflow_end_time_ms=1745013809878)
    result = importer(provdb, path)
    assert result.returncode == 1
    output = result.stdout + result.stderr
    assert (f"ServiceExecution has no END record and starts after the end of the execution: request_id {unfinished} "
            "of activity maf_database_creator started at 2025-04-18T22:03:29.978000+00:00, the execution ended at "
            "2025-04-18T22:03:29.878000+00:00") in output
    assert query(provdb, "SELECT count(*) FROM service_execution WHERE request_id = %s", (unfinished,)) == [(0,)]


@pytest.mark.pg
def test_an_activation_without_end_that_starts_at_the_end_of_the_execution_has_zero_duration(provdb, importer, logs):
    # its START (22:03:29.978) is the end of the execution: the common case of a real failure on a VM
    path, unfinished = _fail_at_the_creator(logs / "ec2", workflow_end_time_ms=1745013809978)
    result = importer(provdb, path)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    assert query(provdb, """SELECT se.duration, se.end_time = we.end_time, se.error_message
                            FROM service_execution se JOIN workflow_execution we USING (we_id)
                            WHERE se.request_id = %s""", (unfinished,)) == [(0, True, VM_ERROR)]


@pytest.mark.pg
def test_the_error_line_of_the_log_comes_before_the_error_of_the_run_metadata(provdb, importer, logs):
    folder = logs / "ec2"
    path, unfinished = _fail_at_the_creator(folder)
    log_error = "PermissionError: [Errno 13] Permission denied: '/from_the_log'"
    with open(folder / f"log_{EC2_TAG}_maf_database_creator.log", "a", encoding="utf-8") as log:
        log.write(f"[ERROR] 2025-04-18T22:03:29.990Z {log_error}\n")
    result = importer(provdb, path)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    assert query(provdb, "SELECT error_message FROM service_execution WHERE request_id = %s",
                 (unfinished,)) == [(log_error,)]
