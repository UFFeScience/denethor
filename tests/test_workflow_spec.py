"""``load_workflow_spec`` over conf/workflow_spec.json and over small specifications written by the tests."""
import json

import pytest

from denethor.utils.workflow_spec import load_workflow_spec

ACTIVITIES = ["tree_constructor", "subtree_constructor", "maf_database_creator", "maf_database_aggregator"]


@pytest.fixture(scope="module")
def spec(repo_root):
    return load_workflow_spec(str(repo_root / "conf" / "workflow_spec.json"))


def test_the_workflow_and_its_four_activities_in_order(spec):
    workflow_info, workflow_steps, _, _ = spec
    assert workflow_info["workflow_name"] == "AWS Lambda Evaluation"       # the name in table workflow
    assert [a["activity_name"] for a in workflow_info["activities"]] == ACTIVITIES
    assert [s["activity"] for s in workflow_steps] == ACTIVITIES
    assert all(s["active"] for s in workflow_steps)


def test_the_parameters_chain_from_one_activity_to_the_next(spec):
    _, workflow_steps, _, _ = spec
    for previous, current in zip(workflow_steps, workflow_steps[1:]):
        assert previous["data_params"]["param_out"] == current["data_params"]["param_in"], current["activity"]
    assert workflow_steps[0]["data_params"]["param_in"] == "input_files"


def test_log_records_of_the_parser(spec):
    _, _, statistics_info, _ = spec
    default = statistics_info["default_statistics"]
    assert set(default) == {"START", "END", "REPORT", "FILE_TRANSFER", "CONSUMED_FILES_INFO", "PRODUCED_FILES_INFO"}
    assert all(fields[0]["fieldName"] == "request_id" for fields in default.values())
    assert {f["fieldName"] for f in default["REPORT"]} >= {"duration", "billed_duration", "memory_size",
                                                            "max_memory_used", "init_duration"}
    assert set(statistics_info["custom_statistics"]) == {a.upper() for a in ACTIVITIES}


def test_providers_are_the_configurations_of_the_database(spec):
    """The resource configurations of the published executions (table provider_configuration of the dump)."""
    _, _, _, providers = spec
    lambda_ = next(p for p in providers if p["provider_tag"] == "aws_lambda")
    assert [(c["memory_mb"], c["vcpu"], c["timeout"], c["storage_mb"]) for c in lambda_["configurations"]] == [
        (128, 0.072, 900, 512), (256, 0.145, 900, 512), (512, 0.289, 900, 512), (1024, 0.579, 900, 512),
        (2048, 1.158, 900, 512)]
    ec2 = next(p for p in providers if p["provider_tag"] == "aws_ec2")
    assert [(c["memory_mb"], c["vcpu"], c["timeout"], c["storage_mb"]) for c in ec2["configurations"]] == [
        (1024, 1, 0, 8192)]


def _write(tmp_path, spec) -> str:
    path = tmp_path / "workflow_spec.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    return str(path)


MINIMAL = {"workflow": {"name": "W"}, "activities": [
    {"activity": "a", "provider": "aws_lambda", "memory": 128, "strategy": "for_each_input",
     "data_params": {"param_in": "x", "param_out": "y"},
     "statistics": [{"log_key": "Duration", "attribute": "a_duration", "type": "float"}]}],
    "statistics": [{"log_key": "Duration", "attribute": "duration", "type": "float", "separator": " "}]}


def test_a_minimal_specification(tmp_path):
    workflow_info, workflow_steps, statistics_info, providers = load_workflow_spec(_write(tmp_path, MINIMAL))
    assert workflow_info == {"workflow_name": "W", "workflow_description": None,
                             "activities": [{"activity_name": "a", "activity_description": ""}]}
    assert workflow_steps[0]["active"] is True and providers == []
    assert statistics_info["default_separator"] == "\t"
    assert statistics_info["default_statistics"]["REPORT"][1] == {
        "searchKey": "Duration", "fieldName": "duration", "dataType": "float", "separator": " "}
    assert statistics_info["custom_statistics"]["A"][1] == {
        "searchKey": "Duration", "fieldName": "a_duration", "dataType": "float", "description": ""}


@pytest.mark.parametrize("change, message", [
    (lambda s: s.update(activities=[]), "non-empty"),
    (lambda s: s["statistics"][0].pop("attribute"), 'has no "attribute"'),
    (lambda s: s["statistics"][0].update(type="date"), "must be one of"),
    (lambda s: s["activities"][0]["statistics"][0].pop("log_key"), 'has no "log_key"')])
def test_invalid_specifications_are_refused(tmp_path, change, message):
    spec = json.loads(json.dumps(MINIMAL))
    change(spec)
    with pytest.raises(ValueError, match=message):
        load_workflow_spec(_write(tmp_path, spec))
