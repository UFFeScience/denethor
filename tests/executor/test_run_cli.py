"""The command line of the run entry points: ``--dry-run`` reaches no provider, no database and writes nothing;
a run writes its run metadata file; ``--import`` imports each execution, the failed ones too.

The workflow and the import are replaced by fakes; AWS and the database are refused.
"""
import json

import boto3
import psycopg2
import pytest
import sqlalchemy

from denethor import constants as const
from denethor.executor import run_cli
from denethor.utils import utils as du


@pytest.fixture
def env_file(repo_root, tmp_path):
    """``conf/env.properties`` with the logs in ``tmp_path/logs``."""
    text = (repo_root / "conf" / "env.properties").read_text("utf-8")
    text = text.replace("log.path=resources/logs/[provider_tag]", f"log.path={tmp_path}/logs/[provider_tag]")
    path = tmp_path / "env.properties"
    path.write_text(text, "utf-8")
    return path


@pytest.fixture
def no_aws_no_db(monkeypatch, repo_root):
    def refuse(*args, **kwargs):
        raise AssertionError("AWS or the database was reached")

    monkeypatch.setattr(boto3, "client", refuse)
    monkeypatch.setattr(boto3.session.Session, "client", refuse)
    monkeypatch.setattr(psycopg2, "connect", refuse)
    monkeypatch.setattr(sqlalchemy, "create_engine", refuse)
    monkeypatch.chdir(repo_root)  # main() changes to the root of the repository; this restores the folder after


def fake_execute(fail=False):
    def execute(steps, env, start_time_ms):
        tag = du.generate_execution_tag(start_time_ms)
        if fail:
            from denethor.executor.workflow_executor import WorkflowExecutionError
            raise WorkflowExecutionError(tag, start_time_ms, start_time_ms + 1, "tree_constructor", {},
                                         RuntimeError("no credentials"))
        return tag, start_time_ms, start_time_ms + 10, {"input_files": []}
    return execute


def run_metadata_files(tmp_path):
    return sorted((tmp_path / "logs").rglob("run_metadata_*.json"))


def test_dry_run_prints_the_plan_and_touches_nothing(no_aws_no_db, env_file, tmp_path, capsys):
    code = run_cli.main(["--dry-run", "--env", str(env_file), "--memory", "128", "512", "--inputs", "random:3",
                         "--seed", "5"], provider=const.AWS_LAMBDA)
    out = capsys.readouterr().out
    assert code == 0
    assert ">>> Options: provider=aws_lambda" in out and "seed=5" in out
    assert "Input selection: random, seed 5 (1 input sets of 3 files)" in out
    assert "Execution plan: 2 workflow executions on aws_lambda" in out
    assert not (tmp_path / "logs").exists()


def test_the_defaults_are_printed(no_aws_no_db, env_file, capsys):
    assert run_cli.main(["--dry-run", "--env", str(env_file)], provider=const.AWS_EC2) == 0
    out = capsys.readouterr().out
    assert "memory=[1024] inputs=['first:2']" in out
    assert "Execution plan: 1 workflow executions on aws_ec2" in out


def test_a_run_writes_its_run_metadata(no_aws_no_db, env_file, tmp_path):
    assert run_cli.main(["--env", str(env_file), "--memory", "128", "256"], provider=const.AWS_LAMBDA,
                        execute=fake_execute()) == 0
    (path,) = run_metadata_files(tmp_path)
    document = json.loads(path.read_text("utf-8"))
    assert path.parent.name == "aws_lambda"
    assert [e["memory"] for e in document["executions"].values()] == [128, 256]
    details = document["run_details"]
    assert details["run_duration"] is not None
    # The input selection of the run scripts, in the keys of the archived runs
    assert (details["file_selection_mode"], details["file_count_list"]) == ("first", [2])
    assert details["workflow_input_files_by_count"] == {"2": ["ORTHOMCL1", "ORTHOMCL256"]}


def test_a_failed_run_ends_with_code_1_and_keeps_the_error(no_aws_no_db, env_file, tmp_path, capsys):
    assert run_cli.main(["--env", str(env_file)], provider=const.AWS_LAMBDA, execute=fake_execute(fail=True)) == 1
    (path,) = run_metadata_files(tmp_path)
    (entry,) = json.loads(path.read_text("utf-8"))["executions"].values()
    assert entry["errors"] == ["tree_constructor: RuntimeError: no credentials"]
    assert "0 executions completed, 1 failed" in capsys.readouterr().out


def test_import_imports_every_execution_after_it_is_recorded(no_aws_no_db, env_file, tmp_path):
    imported = []

    def importer(path, document, tag):
        imported.append((tag, document["executions"][tag]["errors"]))
        return "ok"

    assert run_cli.main(["--env", str(env_file), "--import"], provider=const.AWS_LAMBDA,
                        execute=fake_execute(fail=True), importer=importer) == 1
    assert len(imported) == 1 and imported[0][1] == ["tree_constructor: RuntimeError: no credentials"]


def test_options_that_cannot_run_end_with_code_2(no_aws_no_db, env_file, capsys):
    assert run_cli.main(["--env", str(env_file), "--import"], provider=const.LOCAL) == 2
    assert run_cli.main(["--env", str(env_file), "--inputs", "first:2", "--inputs", "first:2"],
                        provider=const.AWS_LAMBDA) == 2
    assert run_cli.main(["--env", str(env_file), "--inputs", "first:2", "--inputs-from", "x.json"],
                        provider=const.AWS_LAMBDA) == 2
    err = capsys.readouterr().err
    assert "two input sets with 2 files" in err and "either --inputs or --inputs-from" in err
