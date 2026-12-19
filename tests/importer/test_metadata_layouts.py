"""The import script reads both layouts of run metadata, with no converter and no database."""
import json

import pytest

import import_provenace_using_metadata_file as script

ENV = {"denethor": {"log.path": "resources/logs/[provider_tag]", "log.file": "log_[execution_tag]_[activity_name].log"}}
STEPS = [{"activity": "tree_constructor", "provider": "aws_lambda", "memory": 128, "active": True}]
INPUTS = {"input_files": [{"data": "ORTHOMCL1"}]}


def _write(folder, name, data):
    path = folder / name
    path.write_text(json.dumps(data), "utf-8")
    return path


@pytest.fixture
def folder(tmp_path):
    times = {"workflow_start_time_ms": 1, "workflow_end_time_ms": 2, "workflow_steps": STEPS}
    _write(tmp_path, "run_metadata_group.json", {
        "provider_info": [{"provider_tag": "from_file"}], "workflow_info": {"workflow_name": "from_file"},
        "statistics_info": {"from": "file"}, "env_properties": ENV,
        "executions": {"wetag_1": {**times, "workflow_runtime_data": INPUTS},
                       "wetag_2": {**times, "runtime_data": INPUTS}}})
    # runs 1 and 2: one execution per file, runtime_data, none of the three blocks
    _write(tmp_path, "wetag_3_001_files__0128_memory.json",
           {"execution_tag": "wetag_3", **times, "runtime_data": INPUTS, "env_properties": ENV})
    # run 3: the blocks, and the input list sometimes under workflow_runtime_data
    _write(tmp_path, "wetag_4_001_files__0128_memory.json",
           {"execution_tag": "wetag_4", **times, "workflow_runtime_data": INPUTS, "env_properties": ENV,
            "provider_info": [{"provider_tag": "from_file"}], "workflow_info": {"workflow_name": "from_file"},
            "statistics_info": {"from": "file"}})
    # skipped in a folder: a summary of a run (no executions) and a log converted to JSON
    _write(tmp_path, "run_metadata_summary.json", {"run_start_time": 1, "metadata_file_list": []})
    _write(tmp_path, "log_wetag_1_tree_constructor.json", [{"message": "START"}])
    return tmp_path


def test_a_folder_gives_every_execution_of_both_layouts(folder, repo_root):
    executions = {e["execution_tag"]: e for e in script.collect_executions([folder], None, offline=True)}
    assert sorted(executions) == ["wetag_1", "wetag_2", "wetag_3", "wetag_4"]
    for execution in executions.values():
        assert execution["runtime_data"] == INPUTS
        assert execution["workflow_steps"] == STEPS
        assert execution["env_properties"]["denethor"]["log.path"] == str(folder.resolve())

    # the blocks a file does not carry come from conf/workflow_spec.json
    from denethor.utils.workflow_spec import load_workflow_spec
    workflow_info, _, statistics_info, provider_info = load_workflow_spec(str(repo_root / "conf/workflow_spec.json"))
    assert executions["wetag_3"]["provider_info"] == provider_info
    assert executions["wetag_3"]["workflow_info"] == workflow_info
    assert executions["wetag_3"]["statistics_info"] == statistics_info
    for tag in ("wetag_1", "wetag_2", "wetag_4"):
        assert executions[tag]["provider_info"] == [{"provider_tag": "from_file"}]
        assert executions[tag]["statistics_info"] == {"from": "file"}


def test_a_file_named_explicitly_must_describe_executions(folder):
    with pytest.raises(script.MetadataError, match="not a run metadata file"):
        script.collect_executions([folder / "run_metadata_summary.json"], None, offline=True)


def test_the_path_argument_is_required(capsys):
    with pytest.raises(SystemExit) as stop:
        script.main([])
    assert stop.value.code == 2
    assert "PATH" in capsys.readouterr().err


def test_without_offline_the_log_path_of_the_metadata_is_kept(folder):
    executions = script.collect_executions([folder / "wetag_3_001_files__0128_memory.json"], None, offline=False)
    assert executions[0]["env_properties"]["denethor"]["log.path"] == "resources/logs/[provider_tag]"
