"""The Monitor and the runner: the run metadata file is complete from the start, a failure is recorded under the
tag of its execution with the error message, and the executions recorded before it stay.

The workflow is replaced by a fake ``execute``, so nothing is invoked.
"""
import json

import pytest

from denethor import constants as const
from denethor.executor.execution_plan import available_inputs, build_execution_plan
from denethor.executor.input_selection import select_inputs
from denethor.executor.plan_runner import run_execution_plan
from denethor.executor.workflow_executor import WorkflowExecutionError
from denethor.monitor.execution_monitor import ExecutionMonitor
from denethor.utils import utils as du
from denethor.utils.workflow_spec import load_workflow_spec

RUN_DETAILS = ["run_start_time", "run_end_time", "run_duration", "workflow_name", "provider", "memory_list",
               "set_active_steps"]
SELECTION = ["file_selection_mode", "file_count_list", "workflow_input_files_by_count"]
TOP_LEVEL = ["run_details", "provider_info", "workflow_info", "statistics_info", "env_properties", "executions"]
ENTRY = ["n_files", "memory", "workflow_start_time_ms", "workflow_end_time_ms", "workflow_runtime_data",
         "workflow_steps", "errors"]


@pytest.fixture
def spec(repo_root):
    return load_workflow_spec(str(repo_root / "conf" / "workflow_spec.json"))


@pytest.fixture
def make_plan(spec, repo_root, tmp_path):
    env = {"denethor": {"log.path": str(tmp_path / "logs" / "[provider_tag]")}}

    def _make(input_sets=(("ORTHOMCL1", "ORTHOMCL256"),), **options):
        options.setdefault("memories", [128, 256, 512])
        return build_execution_plan(spec, env, provider=const.AWS_LAMBDA, input_sets=input_sets,
                                    project_root=str(repo_root), **options)
    return _make


def fake_execute(fail_on=(), crash_on=()):
    """Executes nothing; the n-th call (from 1) fails in maf_database_creator if n is in ``fail_on``."""
    calls = []

    def execute(steps, env, start_time_ms):
        calls.append(start_time_ms)
        tag = du.generate_execution_tag(start_time_ms)
        if len(calls) in fail_on:
            raise WorkflowExecutionError(tag, start_time_ms, start_time_ms + 5, "maf_database_creator",
                                         {"input_files": [{"data": "ORTHOMCL1"}]}, RuntimeError("boom"))
        if len(calls) in crash_on:
            raise KeyError("no such step")
        return tag, start_time_ms, start_time_ms + 10, {"input_files": [{"data": "ORTHOMCL1"}], "final": []}
    return execute


def read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def test_a_failure_is_recorded_and_the_executions_before_it_stay(make_plan, tmp_path):
    plan = make_plan()
    monitor = ExecutionMonitor(plan)
    path = monitor.start()
    outcomes = run_execution_plan(plan, monitor, execute=fake_execute(fail_on={2}))
    monitor.finish()

    document = read(path)
    assert list(document) == TOP_LEVEL
    assert list(document["run_details"]) == RUN_DETAILS
    assert document["run_details"]["run_end_time"] is not None
    assert [o.ok for o in outcomes] == [True, False, True]

    tags = [o.execution_tag for o in outcomes]
    assert list(document["executions"]) == tags
    for tag in tags:
        assert tag == du.generate_execution_tag(document["executions"][tag]["workflow_start_time_ms"])
    first, failed, third = (document["executions"][tag] for tag in tags)
    assert list(first) == ENTRY and first["errors"] == [] and third["errors"] == []
    assert list(failed) == ENTRY + ["failed_activity"]
    assert failed["errors"] == ["maf_database_creator: RuntimeError: boom"]
    assert failed["failed_activity"] == "maf_database_creator"
    assert failed["workflow_runtime_data"] == {"input_files": [{"data": "ORTHOMCL1"}]}
    assert [e["memory"] for e in document["executions"].values()] == [128, 256, 512]
    assert not list((tmp_path / "logs").rglob("*.tmp"))


def test_an_error_outside_the_steps_is_recorded_too(make_plan):
    plan = make_plan(memories=[128])
    monitor = ExecutionMonitor(plan)
    path = monitor.start()
    (outcome,) = run_execution_plan(plan, monitor, execute=fake_execute(crash_on={1}))
    entry = read(path)["executions"][outcome.execution_tag]
    assert entry["errors"] == ["KeyError: 'no such step'"]
    assert entry["workflow_runtime_data"] is None and "failed_activity" not in entry


def test_the_file_is_complete_when_each_execution_is_imported(make_plan):
    plan = make_plan()
    seen = []

    def importer(path, document, tag):
        on_disk = read(path)
        assert on_disk == document and tag in on_disk["executions"]
        seen.append(tag)
        if len(seen) == 2:
            raise ConnectionError("database down")
        return "imported"

    monitor = ExecutionMonitor(plan, importer=importer)
    monitor.start()
    outcomes = run_execution_plan(plan, monitor, execute=fake_execute(fail_on={3}))
    # Every execution is imported, the failed one too; a failed import does not stop the run.
    assert seen == [o.execution_tag for o in outcomes]
    assert monitor.imported == [seen[0], seen[2]]
    assert monitor.import_failures == [(seen[1], "ConnectionError: database down")]


def test_the_monitor_does_not_know_how_the_inputs_were_chosen(make_plan):
    """Without run details from the caller, the run details carry only what the Monitor knows."""
    details = read(ExecutionMonitor(make_plan()).start())["run_details"]
    assert list(details) == RUN_DETAILS
    assert details["run_end_time"] is None


def test_the_run_details_of_the_caller_are_recorded_as_they_are(spec, repo_root, make_plan):
    """The run scripts give the input selection, a random draw with its seed, as in the archived runs."""
    selection = select_inputs(["random:3"], available_inputs(spec, str(repo_root)), seed=11)
    monitor = ExecutionMonitor(make_plan(input_sets=selection.sets), run_details=selection.run_details())
    details = read(monitor.start())["run_details"]
    assert list(details) == RUN_DETAILS + SELECTION + ["seed"]
    assert details["seed"] == 11 and details["file_selection_mode"] == "random"
    assert details["workflow_input_files_by_count"] == {"3": list(selection.sets[0])}
    with pytest.raises(ValueError, match="provider"):
        ExecutionMonitor(make_plan(), run_details={"provider": "other"})


def test_the_file_name_and_a_file_that_exists(make_plan, monkeypatch):
    monkeypatch.setattr(du, "now_str", lambda: "2026-12-19T10:00:00+00:00")
    plan = make_plan()
    path = ExecutionMonitor(plan).start()
    assert path.endswith("/aws_lambda/run_metadata_2026-12-19T10_00_00UTC.json")
    with pytest.raises(FileExistsError):
        ExecutionMonitor(plan).start()


def test_a_tag_already_recorded_moves_the_start_time(make_plan):
    plan = make_plan()
    monitor = ExecutionMonitor(plan)
    monitor.start()
    monitor.record("wetag_1000", plan.executions[0], 1000, 1010, {}, [])
    assert monitor.free_start_time(1000) == 1001
    assert monitor.free_start_time(2000) == 2000
