"""The execution plan: built from ready input sets before anything runs, with no provider and no database.

What is tested: the default memory sizes, the order of the executions (input sets varying slowest), a copy of the
steps for each execution, the input sets taken as they are (two of the same size included), the options that
are refused, and the text of ``--dry-run``. How the input sets are chosen is tested in test_input_selection.py.
"""
import copy

import pytest

from denethor import constants as const
from denethor.executor.execution_plan import (
    PlanError,
    available_inputs,
    build_execution_plan,
    format_plan,
    invocations,
)
from denethor.utils.workflow_spec import WorkflowSpec, load_workflow_spec

ENV = {"denethor": {"log.path": "resources/logs/[provider_tag]",
                    "log.file": "log_[execution_tag]_[activity_name].log"}}
TWO = ("ORTHOMCL1", "ORTHOMCL256")


@pytest.fixture
def spec(repo_root):
    return load_workflow_spec(str(repo_root / "conf" / "workflow_spec.json"))


@pytest.fixture
def dataset(spec, repo_root):
    return available_inputs(spec, str(repo_root))


@pytest.fixture
def plan(spec, repo_root):
    def _plan(provider=const.AWS_LAMBDA, input_sets=(TWO,), **options):
        return build_execution_plan(spec, ENV, provider=provider, input_sets=input_sets,
                                    project_root=str(repo_root), **options)
    return _plan


def test_the_specification_is_one_object_that_still_unpacks(spec):
    assert isinstance(spec, WorkflowSpec)
    workflow_info, steps, statistics_info, provider_info = spec
    assert spec.workflow_name == workflow_info["workflow_name"]
    assert spec.activity_names == [s["activity"] for s in steps]
    assert spec.memories(const.AWS_LAMBDA) == [128, 256, 512, 1024, 2048]
    assert spec.memories(const.LOCAL) == []
    assert spec.input_folder() == "resources/data/full_dataset"


def test_the_default_memory_size_depends_on_the_provider(plan):
    assert [(e.n_files, e.memory) for e in plan().executions] == [(2, 128)]
    assert [e.memory for e in plan(const.AWS_EC2).executions] == [1024]
    assert [e.memory for e in plan(const.LOCAL).executions] == [1024]


def test_input_sets_vary_slowest_and_every_execution_has_its_own_steps(plan, spec, dataset):
    steps_before = copy.deepcopy(spec.workflow_steps)
    five = tuple(dataset[:5])
    result = plan(input_sets=[list(TWO), five], memories=[128, 512])

    assert result.input_sets == (TWO, five)
    assert [(e.index, e.n_files, e.memory) for e in result.executions] == [
        (1, 2, 128), (2, 2, 512), (3, 5, 128), (4, 5, 512)]
    for planned in result.executions:
        for step in planned.workflow_steps:
            assert step["provider"] == const.AWS_LAMBDA and step["memory"] == planned.memory
        assert planned.workflow_steps[0]["data_params"]["input_files_list"] == list(planned.input_files)
        assert all("input_files_list" not in s["data_params"] for s in planned.workflow_steps[1:])
    # The specification is not changed, and changing the steps of one execution leaves the others alone.
    assert spec.workflow_steps == steps_before
    result.executions[0].workflow_steps[0]["memory"] = 9999
    assert result.executions[1].workflow_steps[0]["memory"] == 512


def test_the_input_sets_are_taken_as_they_are(plan, dataset):
    """The plan keeps the order given, and two sets of the same size are fine: only the run details of the
    example workflow key the sets by their size."""
    a, b = (dataset[3], dataset[0]), (dataset[1], dataset[2])
    result = plan(input_sets=[a, b])
    assert [e.input_files for e in result.executions] == [a, b]


@pytest.mark.parametrize("options, message", [
    ({"input_sets": []}, "no input set"),
    ({"input_sets": "ORTHOMCL1"}, "no input set"),
    ({"input_sets": ["ORTHOMCL1"]}, "a list of file names"),
    ({"input_sets": [[]]}, "empty input set"),
    ({"input_sets": [["ORTHOMCL1", "ORTHOMCL1"]]}, "more than once in an input set"),
    ({"input_sets": [["ORTHOMCL1", "ORTHOMCL_NOPE"]]}, "not found in resources/data/full_dataset: ORTHOMCL_NOPE"),
    ({"memories": [300]}, "without a configuration of aws_lambda"),
    ({"memories": [128, 128]}, "more than once"),
    ({"memories": [0]}, "positive integers"),
    ({"activities": "tree_constructor,nope"}, "unknown activities: nope"),
    ({"provider": "gcp"}, "unknown provider"),
])
def test_options_that_do_not_describe_a_run_are_refused(plan, options, message):
    with pytest.raises(PlanError, match=message):
        plan(**options)


def test_activities_set_the_active_flags(plan):
    result = plan(activities="tree_constructor,subtree_constructor")
    assert result.active_steps == ["tree_constructor", "subtree_constructor"]
    assert [(s["activity"], s["active"]) for s in result.executions[0].workflow_steps] == [
        ("tree_constructor", True), ("subtree_constructor", True),
        ("maf_database_creator", False), ("maf_database_aggregator", False)]
    assert [a for a, _ in invocations(result.executions[0])] == ["tree_constructor", "subtree_constructor"]


def test_the_dry_run_text_lists_every_execution(plan, dataset):
    text = format_plan(plan(input_sets=[TWO, dataset[:3]], memories=[128, 512]))
    assert "Execution plan: 4 workflow executions on aws_lambda" in text
    assert "input sets:         2, from resources/data/full_dataset" in text
    assert "resources/logs/aws_lambda/run_metadata_<start time>.json" in text
    assert "tree_constructor             2 (one per input file)" in text
    assert "maf_database_aggregator      1" in text
    assert all(f"\n    {i}  " in text for i in range(1, 5))
    assert "seed" not in text and "selection" not in text
