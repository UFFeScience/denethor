"""The input selection of the run scripts: the files of each input set, and what the run details record about how
they were chosen.

What is tested: the default (the first two files), the seed of the random draws, the named files, the input sets
of an earlier run, the selections that are refused, and that the layers below (the plan, the Monitor, the
executor and the importer) do not depend on this one.
"""
import ast
import json
from pathlib import Path

import pytest

from denethor.executor.execution_plan import available_inputs
from denethor.executor.input_selection import (
    DEFAULT_INPUTS,
    SelectedInputs,
    SelectionError,
    inputs_of_run,
    parse_input_selection,
    select_inputs,
)
from denethor.utils.workflow_spec import load_workflow_spec

FIXTURES = Path(__file__).parents[1] / "importer" / "fixtures"


@pytest.fixture
def dataset(repo_root):
    spec = load_workflow_spec(str(repo_root / "conf" / "workflow_spec.json"))
    return available_inputs(spec, str(repo_root))


def test_the_default_is_the_first_two_files_of_the_folder(dataset):
    selection = select_inputs(None, dataset)
    assert DEFAULT_INPUTS == ("first:2",)
    # The first two files of the folder in natural order, as in the archived runs of first:N
    assert selection.sets == (("ORTHOMCL1", "ORTHOMCL256"),)
    assert (selection.mode, selection.seed) == ("first", None)


def test_the_same_seed_repeats_the_draw_and_distinct_seeds_give_distinct_draws(dataset):
    def draw(seed):
        selection = select_inputs(["random:5", "random:10"], dataset, seed)
        assert selection.seed == seed and selection.mode == "random"
        return selection.sets

    first = draw(1)
    assert draw(1) == first
    assert len({draw(seed) for seed in range(1, 6)}) == 5
    for files in first:
        assert len(set(files)) == len(files) and set(files) <= set(dataset)
    assert list(first[0]) != dataset[:5]


def test_a_random_draw_without_seed_draws_one_and_records_it(dataset):
    selection = select_inputs(["random:4"], dataset)
    assert isinstance(selection.seed, int)
    assert select_inputs(["random:4"], dataset, selection.seed).sets == selection.sets
    assert selection.run_details()["seed"] == selection.seed


def test_named_inputs_are_checked_and_kept_in_the_order_of_the_folder(dataset):
    selection = select_inputs(["ORTHOMCL256,ORTHOMCL1"], dataset)
    assert selection.sets == (("ORTHOMCL1", "ORTHOMCL256"),) and selection.mode == "names"
    with pytest.raises(SelectionError, match="ORTHOMCL_NOPE"):
        select_inputs(["ORTHOMCL1,ORTHOMCL_NOPE"], dataset)


@pytest.mark.parametrize("texts, seed, message", [
    (["first:2", "first:2"], None, "two input sets with 2 files"),
    (["first:2", "random:3"], None, "one kind of input selection"),
    (["first:2"], 3, "--seed applies to random"),
    (["first:0"], None, "at least 1"),
    (["last:2"], None, "unknown input selection"),
    (["first:9999"], None, "the input folder has"),
    (["ORTHOMCL1,ORTHOMCL1"], None, "more than once"),
])
def test_selections_that_the_run_details_could_not_record_are_refused(dataset, texts, seed, message):
    with pytest.raises(SelectionError, match=message):
        select_inputs(texts, dataset, seed)


def test_the_run_details_record_the_selection_in_the_order_of_the_archived_runs(dataset):
    details = select_inputs(["first:2", "first:5"], dataset).run_details()
    assert list(details) == ["file_selection_mode", "file_count_list", "workflow_input_files_by_count"]
    assert details["file_count_list"] == [2, 5]
    assert details["workflow_input_files_by_count"] == {"2": dataset[:2], "5": dataset[:5]}
    assert list(select_inputs(["random:2"], dataset, 9).run_details()) == list(details) + ["seed"]


def test_the_input_sets_of_an_earlier_run_are_repeated(tmp_path):
    source = FIXTURES / "lambda" / "run_metadata_two_executions.json"
    earlier = json.loads(source.read_text("utf-8"))["run_details"]
    selection, activities = inputs_of_run(str(source))

    assert selection.sets == tuple(tuple(files) for files in earlier["workflow_input_files_by_count"].values())
    assert [len(files) for files in selection.sets] == [60, 70]
    assert selection.mode == "from: run_metadata_two_executions.json" and selection.seed is None
    assert activities is None

    no_run = tmp_path / "wetag_1_002_files__0128_memory.json"
    no_run.write_text(json.dumps({"execution_tag": "wetag_1"}), "utf-8")
    with pytest.raises(SelectionError, match="workflow_input_files_by_count"):
        inputs_of_run(str(no_run))


def test_parse_input_selection():
    assert parse_input_selection("first:3").count == 3
    assert parse_input_selection("random:2").kind == "random"
    names = parse_input_selection(" A , B ")
    assert (names.kind, names.names, names.count) == ("names", ("A", "B"), 2)


def test_a_selection_of_two_sets_of_the_same_size_cannot_be_made():
    with pytest.raises(SelectionError, match="two input sets with 1 files"):
        SelectedInputs((("A",), ("B",)), "names")


SELECTION_KEYS = {"file_selection_mode", "file_count_list", "workflow_input_files_by_count", "seed"}
LAYERS_BELOW = ["src/denethor/executor/execution_plan.py", "src/denethor/executor/plan_runner.py",
                "src/denethor/executor/workflow_executor.py", "src/denethor/monitor/execution_monitor.py",
                "src/denethor/provenance/provenance_importer.py", "src/denethor/provenance/run_metadata.py"]


def _imports_and_words(path):
    """The modules imported and the names, attributes and strings of the code (docstrings left out)."""
    tree = ast.parse(path.read_text("utf-8"))
    docstrings = {
        id(node.body[0].value) for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)
    }
    imports, words = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.add(node.module or "")
        elif isinstance(node, ast.Name):
            words.add(node.id)
        elif isinstance(node, ast.Attribute):
            words.add(node.attr)
        elif isinstance(node, ast.arg):
            words.add(node.arg)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            words.add(node.value)
    return imports, words


@pytest.mark.parametrize("path", LAYERS_BELOW)
def test_the_layers_below_do_not_depend_on_the_input_selection(repo_root, path):
    """The plan, the runner, the executor, the Monitor and the importer take the input sets as they are."""
    imports, words = _imports_and_words(repo_root / path)
    assert not [name for name in imports if "input_selection" in name]
    assert not words & SELECTION_KEYS
