"""Importing again writes nothing, and a failed import, repeated, ends as a single import.

The rules under test (``denethor.provenance.provenance_importer``):

* a workflow execution is looked up by ``execution_tag`` and an activation by its request id within the execution;
  what is recorded is not rewritten, and the activations of the logs that are missing are imported;
* a configuration is looked up by provider and memory size, the provider by tag, the workflow by name, an activity
  by workflow and name, a statistic by name: a different timeout, vCPU, name or description creates no row;
* each activation is written whole or not at all, and an offline import checks the log files of an execution
  before its first write.
"""
import json
import shutil

import pytest

from import_helpers import EC2_TAG, LAMBDA_TAGS, content, counts, execute, fingerprint, query

pytestmark = pytest.mark.pg


def _files(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


def _write_metadata(folder, tags):
    """A run metadata file in ``folder`` with the executions ``tags`` of the Lambda fixture."""
    metadata = json.loads((folder / "run_metadata_two_executions.json").read_text("utf-8"))
    metadata["executions"] = {tag: metadata["executions"][tag] for tag in tags}
    target = folder / "run_metadata_test.json"
    target.write_text(json.dumps(metadata, indent=4), "utf-8")
    return target


def test_importing_twice_writes_nothing_the_second_time(provdb, importer, logs):
    before = _files(logs)
    first = importer(provdb, logs / "lambda", logs / "ec2")
    assert first.returncode == 0, first.stdout[-3000:] + first.stderr

    after_first = fingerprint(provdb)
    rows = counts(provdb)
    assert rows["workflow_execution"] == 3
    assert rows["service_execution"] > 0 and rows["execution_file"] > 0 and rows["execution_statistics"] > 0
    # Each logging record appears twice in the Lambda logs; each transfer is recorded once.
    assert query(provdb, """SELECT count(*) FROM (SELECT se_id, file_id, transfer_type FROM execution_file
                            GROUP BY 1, 2, 3 HAVING count(*) > 1) q""") == [(0,)]
    assert "activations imported: 0" not in first.stdout

    second = importer(provdb, logs / "lambda", logs / "ec2")
    assert second.returncode == 0, second.stdout[-3000:] + second.stderr
    assert fingerprint(provdb) == after_first
    for tag in (*LAMBDA_TAGS, EC2_TAG):
        assert f"{tag}: execution already recorded; activations imported: 0" in second.stdout
    # An offline import only reads: no JSON copy of the EC2 logs, nothing else written next to the logs.
    assert _files(logs) == before


def test_values_changed_after_the_import_are_kept_and_create_no_row(provdb, importer, logs):
    result = importer(provdb, logs / "lambda", logs / "ec2")
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr

    # What the adjustments of the published database change, and descriptions a later spec could change
    execute(provdb, """
        UPDATE workflow_execution SET duration = duration + 1000;
        UPDATE service_execution SET duration = duration * 2, billed_duration = billed_duration + 1;
        UPDATE execution_file SET transfer_duration = transfer_duration + 5;
        UPDATE provider_configuration SET timeout = timeout + 7, vcpu = vcpu + 1;
        UPDATE provider SET provider_name = provider_name || ' (renamed)';
        UPDATE workflow SET workflow_description = 'changed';
        UPDATE workflow_activity SET activity_description = 'changed';
        UPDATE statistics SET statistics_description = 'changed';
    """)
    adjusted = fingerprint(provdb)

    again = importer(provdb, logs / "lambda", logs / "ec2")
    assert again.returncode == 0, again.stdout[-3000:] + again.stderr
    assert fingerprint(provdb) == adjusted


def test_a_metadata_file_with_one_more_execution_imports_only_that_one(provdb, other_db, importer, logs):
    first_tag, second_tag = LAMBDA_TAGS
    metadata = _write_metadata(logs / "lambda", [first_tag])
    result = importer(provdb, metadata)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    first_execution = query(provdb, "SELECT * FROM workflow_execution")
    first_activations = query(provdb, "SELECT * FROM service_execution ORDER BY se_id")

    _write_metadata(logs / "lambda", [first_tag, second_tag])
    result = importer(provdb, metadata)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    assert f"{first_tag}: execution already recorded; activations imported: 0" in result.stdout
    assert f"{second_tag}: execution new" in result.stdout
    assert query(provdb, "SELECT * FROM workflow_execution WHERE execution_tag = %s", (first_tag,)) == first_execution
    assert query(provdb, "SELECT s.* FROM service_execution s JOIN workflow_execution w USING (we_id) "
                         "WHERE w.execution_tag = %s ORDER BY se_id", (first_tag,)) == first_activations

    # The same rows, ids included, as importing the file with both executions at once
    reference = importer(other_db, logs / "lambda" / "run_metadata_two_executions.json")
    assert reference.returncode == 0, reference.stderr
    assert fingerprint(provdb) == fingerprint(other_db)


def test_an_import_stopped_by_a_missing_log_and_repeated_equals_a_single_import(provdb, other_db, importer, logs,
                                                                                  tmp_path):
    first_tag, second_tag = LAMBDA_TAGS
    metadata = logs / "lambda" / "run_metadata_two_executions.json"
    missing = logs / "lambda" / f"log_{second_tag}_maf_database_creator_1024.log"
    kept = tmp_path / missing.name
    shutil.move(missing, kept)

    failed = importer(provdb, metadata)
    assert failed.returncode == 1
    assert missing.name in failed.stderr
    # The first execution is complete; nothing of the second was written, its catalog rows included.
    assert query(provdb, "SELECT execution_tag FROM workflow_execution") == [(first_tag,)]
    assert f"{first_tag}: execution new" in failed.stdout

    shutil.move(kept, missing)
    repeated = importer(provdb, metadata)
    assert repeated.returncode == 0, repeated.stdout[-3000:] + repeated.stderr

    reference = importer(other_db, metadata)
    assert reference.returncode == 0, reference.stderr
    assert fingerprint(provdb) == fingerprint(other_db)


def test_an_activation_that_fails_while_written_leaves_no_row_and_is_imported_next_time(provdb, other_db, importer,
                                                                                        logs):
    first_tag, second_tag = LAMBDA_TAGS
    metadata = logs / "lambda" / "run_metadata_two_executions.json"
    log_file = logs / "lambda" / f"log_{second_tag}_tree_constructor_1024.log"
    original = log_file.read_text("utf-8")
    events = json.loads(original)
    # The second tree_constructor activation loses the duration of its produced transfer: the activation row and
    # its files are written, then the transfer (transfer_duration NOT NULL) fails.
    request_ids = list(dict.fromkeys(e["message"].split("RequestId: ")[1].split()[0] for e in events
                                     if "RequestId: " in e["message"]))
    broken = request_ids[1]
    for event in events:
        message = event["message"]
        if message.startswith("FILE_TRANSFER") and broken in message and "TransferType: produced" in message:
            event["message"] = message.replace("TransferDuration:", "Elapsed:")
            break
    else:
        pytest.fail("no produced FILE_TRANSFER line in the fixture")
    log_file.write_text(json.dumps(events, indent=4), "utf-8")

    failed = importer(provdb, metadata)
    assert failed.returncode == 1
    assert "transfer_duration" in failed.stdout + failed.stderr
    recorded = {r for (r,) in query(provdb, "SELECT request_id FROM service_execution")}
    assert request_ids[0] in recorded
    assert broken not in recorded

    log_file.write_text(original, "utf-8")
    repeated = importer(provdb, metadata)
    assert repeated.returncode == 0, repeated.stdout[-3000:] + repeated.stderr
    assert f"{second_tag}: execution already recorded" in repeated.stdout

    reference = importer(other_db, metadata)
    assert reference.returncode == 0, reference.stderr
    # The failed activation used ids that the rollback did not give back, so the rows are compared by natural key.
    assert content(provdb) == content(other_db)


def test_an_activation_without_its_report_record_is_named_in_the_error(provdb, importer, logs):
    """The error names the activation by request id and activity, not with the braces of an unformatted string."""
    log_file = logs / "lambda" / f"log_{LAMBDA_TAGS[0]}_tree_constructor_512.log"
    events = json.loads(log_file.read_text("utf-8"))
    (report, *_) = [e for e in events if e["message"].startswith("REPORT RequestId:")]
    request_id = report["message"].split()[2]
    log_file.write_text(json.dumps([e for e in events if e is not report], indent=4), "utf-8")

    result = importer(provdb, _write_metadata(logs / "lambda", LAMBDA_TAGS[:1]))
    assert result.returncode == 1
    output = result.stdout + result.stderr
    assert f"ServiceExecution is missing duration for: request_id {request_id} of activity tree_constructor" in output
    assert "{service_execution}" not in output


def test_an_activation_recorded_in_part_is_reported_and_left_as_it_is(provdb, importer, logs):
    """An activation recorded without some of its transfers (an import of V1.0 that stopped) is not completed: the
    import warns, by execution, writes nothing and ends with code 0."""
    first = importer(provdb, logs / "ec2")
    assert first.returncode == 0, first.stdout[-3000:] + first.stderr
    again = importer(provdb, logs / "ec2")
    assert again.returncode == 0 and "warning:" not in again.stderr

    (se_id,) = query(provdb, """SELECT min(se_id) FROM execution_file WHERE transfer_type = 'produced'""")[0]
    execute(provdb, f"DELETE FROM execution_file WHERE se_id = {se_id} AND transfer_type = 'produced'")
    before = fingerprint(provdb)

    result = importer(provdb, logs / "ec2")
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr
    assert fingerprint(provdb) == before
    assert f"warning: {EC2_TAG}: activations already recorded whose consumed_files_count" in result.stderr
    assert "differs from their rows of execution_file: 1 (" in result.stderr
    assert f"CALL delete_execution_data('{EC2_TAG}')" in result.stderr
