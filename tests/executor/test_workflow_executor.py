"""``execute_workflow``: the caller gives the start time, and a failed step comes back with what was produced.

The activities are replaced by a fake that returns one result per input item, so nothing is invoked.
"""
import pytest

from denethor import constants as const
from denethor.executor import workflow_executor as dexec
from denethor.utils.workflow_spec import load_workflow_spec

ENV = {"denethor": {}}


@pytest.fixture
def steps(repo_root, monkeypatch):
    monkeypatch.chdir(repo_root)
    _, workflow_steps, _, _ = load_workflow_spec(str(repo_root / "conf" / "workflow_spec.json"))
    for step in workflow_steps:
        step["provider"] = const.LOCAL
    workflow_steps[0]["data_params"]["input_files_list"] = ["ORTHOMCL1", "ORTHOMCL256"]
    return workflow_steps


def fake_activities(monkeypatch, fail_at=None):
    calls = []

    def execute_activity(tag, provider, strategy, activity, previous, memory, input_data, env):
        calls.append(activity)
        if activity == fail_at:
            raise RuntimeError("boom")
        items = input_data if strategy == const.FOR_EACH_INPUT else ["all"]
        return [{"request_id": f"{activity}_{i}", "data": f"{activity}_{i}.out"} for i, _ in enumerate(items)]

    monkeypatch.setattr(dexec.dem, "execute_activity", execute_activity)
    return calls


def test_the_tag_comes_from_the_start_time_given(steps, monkeypatch):
    calls = fake_activities(monkeypatch)
    tag, start, end, runtime_data = dexec.execute_workflow(steps, ENV, 1745600458735)
    assert (tag, start) == ("wetag_1745600458735", 1745600458735)
    assert end > start
    assert calls == ["tree_constructor", "subtree_constructor", "maf_database_creator", "maf_database_aggregator"]
    assert runtime_data["input_files"] == [{"data": "ORTHOMCL1"}, {"data": "ORTHOMCL256"}]


def test_the_start_time_is_required(steps, monkeypatch):
    fake_activities(monkeypatch)
    with pytest.raises(TypeError):
        dexec.execute_workflow(steps, ENV)
    for value in (None, 0, -5, "1745600458735", 1.5, True):
        with pytest.raises(ValueError, match="start_time_ms"):
            dexec.execute_workflow(steps, ENV, value)


def test_a_failed_step_comes_back_with_what_was_produced(steps, monkeypatch):
    fake_activities(monkeypatch, fail_at="maf_database_creator")
    with pytest.raises(dexec.WorkflowExecutionError) as caught:
        dexec.execute_workflow(steps, ENV, 1745600458735)

    error = caught.value
    assert (error.execution_tag, error.start_time_ms, error.activity) == (
        "wetag_1745600458735", 1745600458735, "maf_database_creator")
    assert error.end_time_ms >= error.start_time_ms
    assert error.message == "maf_database_creator: RuntimeError: boom"
    assert isinstance(error.__cause__, RuntimeError)
    assert sorted(error.runtime_data) == ["input_files", "subtree_files", "tree_files"]
