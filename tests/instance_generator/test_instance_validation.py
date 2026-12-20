"""Validation of instance files: the published instances, an instance written by the generator, and rule V7.2."""
from __future__ import annotations

from pathlib import Path

import pytest

from denethor.instance_generator import InstanceValidator, validate_file, write
from denethor.instance_generator.instance_io import InstanceParser
from denethor.instance_generator.validation import collect_files, build_report

from test_instance_generator import Generator, database

def consistent_database():
    """The rows of the generator test, with times that satisfy the rules of the matrix (V5.1 to V5.3)."""
    tables = database()
    row = type(tables["time_cost"][0])
    cpu = {(10, 1): 0.4, (10, 2): 0.2, (11, 1): 0.4, (11, 2): 0.2, (12, 1): 2.0, (12, 2): 1.0}
    read = {10: 0.1, 11: 0.2, 12: 0.11}  # sum of read_time_avg of the inputs
    write = {10: 0.03, 11: 0.04, 12: 0.02}  # sum of write_time_avg of the outputs
    tables["time_cost"] = [
        row(c.task_id, c.activity_id, c.conf_id, c.task_cost, cpu[c.task_id, c.conf_id] + read[c.task_id] + write[c.task_id],
            c.task_time_init, cpu[c.task_id, c.conf_id], read[c.task_id], write[c.task_id], c.task_count)
        for c in tables["time_cost"]
    ]
    return tables


PUBLISHED = Path(__file__).resolve().parents[2] / "resources" / "data" / "instance_files" / "phylotreeminer"


def codes(result, severity=None):
    return [(i["severity"], i["code"]) for i in result["issues"] if severity in (None, i["severity"])]


@pytest.fixture
def written(tmp_path):
    generator = Generator(consistent_database())
    (group,) = generator.groups([1, 2, 3])
    return write(generator.generate(group), tmp_path)  # I002_T3_C2_D5_VM1__fx1-2__vm3.txt


def renamed(path: Path, name: str) -> Path:
    target = path.with_name(name)
    path.rename(target)
    return target


# ---- published instances

def test_the_published_instances_have_no_errors_and_no_warnings():
    files = collect_files([PUBLISHED])
    assert len(files) == 38
    problems = {f.name: r["issues"] for f in files if (r := validate_file(f))["issues"]}
    assert problems == {}


def test_the_published_instances_are_checked_against_instances_csv():
    """The files carry no executions in their names: the origin comes from instances.csv."""
    (first, *_) = collect_files([PUBLISHED])
    assert "__fx" not in first.name
    result = validate_file(first)
    assert result["status"] == "ok"


def test_the_report_counts_files_errors_and_warnings(written):
    results = [validate_file(written)]
    report = build_report([written.parent], results)
    assert report["summary"] == {
        "file_count": 1, "invalid_file_count": 0, "total_error_count": 0, "total_warning_count": 0
    }
    assert report["status"] == "ok"


# ---- an instance written by the generator

def test_an_instance_written_by_the_generator_has_no_errors(written):
    assert written.name == "I002_T3_C2_D5_VM1__fx1-2__vm3.txt"
    assert validate_file(written)["issues"] == []


def test_the_validator_reports_a_broken_file(written):
    text = written.read_text(encoding="utf-8").replace("3\t2\t5\t1\t1\t1\t", "4\t2\t5\t1\t1\t1\t", 1)
    written.write_text(text, encoding="utf-8")
    result = validate_file(written)
    assert result["status"] == "invalid"
    assert ("ERROR", "V1.1") in codes(result) and ("ERROR", "V7.1") in codes(result)


def test_a_read_time_of_a_file_that_no_task_reads_is_only_a_warning(tmp_path):
    """V3.5: the final output (data 5) is read by no task; a read time there is never used by the schedule."""
    tables = consistent_database()
    tables["data"] = [d._replace(read_time_avg=0.07) if d.data_id == 5 else d for d in tables["data"]]
    generator = Generator(tables)
    (group,) = generator.groups([1, 2, 3])
    result = validate_file(write(generator.generate(group), tmp_path))
    assert codes(result) == [("WARNING", "V3.5")]
    assert result["status"] == "warning" and result["error_count"] == 0


def test_a_file_read_by_a_task_without_a_read_time_is_an_error(tmp_path):
    tables = consistent_database()
    tables["data"] = [d._replace(read_time_avg=None) if d.data_id == 3 else d for d in tables["data"]]
    generator = Generator(tables)
    (group,) = generator.groups([1, 2, 3])
    result = validate_file(write(generator.generate(group), tmp_path))
    assert ("ERROR", "V3.5") in codes(result)


def test_a_file_that_cannot_be_read_is_a_parse_error(tmp_path):
    path = tmp_path / "broken.txt"
    path.write_text("#<#tasks> nothing else\n", encoding="utf-8")
    assert codes(validate_file(path)) == [("ERROR", "PARSE")]


# ---- V7.2: where the instance came from

def test_the_ids_of_the_name_are_read(written):
    renamed(written, "I002_T3_C2_D5_VM1__fx1+7__vm3-5.txt")  # two function executions (= #config), several VM
    assert validate_file(written.with_name("I002_T3_C2_D5_VM1__fx1+7__vm3-5.txt"))["issues"] == []


@pytest.mark.parametrize(
    "name",
    [
        "I002_T3_C2_D5_VM1__fx1-2__vm.txt",  # no VM execution
        "I002_T3_C2_D5_VM1__fx__vm3.txt",  # no function execution
        "I002_T3_C2_D5_VM1__fx2-1__vm3.txt",  # range in descending order
        "I002_T3_C2_D5_VM1__fx2+1__vm3.txt",  # not in order
        "I002_T3_C2_D5_VM1__fx1-2+2__vm3.txt",  # repeated
        "I002_T3_C2_D5_VM1__fx1,2__vm3.txt",
        "I002_T3_C2_D5_VM1__fxa-b__vm3.txt",
        "I002_T3_C2_D5_VM1__fx1-2.txt",  # no vm part
        "I002_T3_C2_D5_VM1__fx1-2__vm1.txt",  # the same execution on function and on VM
    ],
)
def test_malformed_ids_in_the_name_are_an_error(written, name):
    path = renamed(written, name)
    assert ("ERROR", "V7.2") in codes(validate_file(path))


def test_a_count_of_function_executions_that_differs_from_the_configurations_is_a_warning(written):
    path = renamed(written, "I002_T3_C2_D5_VM1__fx1-3__vm4.txt")
    result = validate_file(path)
    assert codes(result) == [("WARNING", "V7.2")]
    assert "3 function execution(s) but #config=2" in result["issues"][0]["message"]


def test_a_short_name_without_instances_csv_is_only_a_warning(written):
    path = renamed(written, "I002_T3_C2_D5_VM1.txt")
    result = validate_file(path)
    assert codes(result) == [("WARNING", "V7.2")]
    assert result["status"] == "warning" and "no instances.csv" in result["issues"][0]["message"]


def write_csv(folder: Path, *rows: str) -> None:
    header = "instance;input_files;execution_group;input_selection;function_executions;vm_execution;generator;sha256"
    (folder / "instances.csv").write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")


def test_the_row_of_instances_csv_gives_the_executions(written):
    path = renamed(written, "I002_T3_C2_D5_VM1.txt")
    write_csv(path.parent, "I002_T3_C2_D5_VM1.txt;2;1;first;68-69;124;identical;0")
    assert validate_file(path)["issues"] == []


@pytest.mark.parametrize(
    "fx, vm",
    [("68-x", "124"), ("", "124"), ("68-69", ""), ("68-68", "124"), ("68-69", "68")],
)
def test_malformed_ids_in_instances_csv_are_an_error(written, fx, vm):
    path = renamed(written, "I002_T3_C2_D5_VM1.txt")
    write_csv(path.parent, f"I002_T3_C2_D5_VM1.txt;2;1;first;{fx};{vm};identical;0")
    assert ("ERROR", "V7.2") in codes(validate_file(path))


def test_a_count_mismatch_in_instances_csv_is_a_warning(written):
    path = renamed(written, "I002_T3_C2_D5_VM1.txt")
    write_csv(path.parent, "I002_T3_C2_D5_VM1.txt;2;1;first;68-69-70;124;identical;0")
    assert codes(validate_file(path)) == [("WARNING", "V7.2")]


def test_a_file_that_is_not_in_instances_csv_is_a_warning(written):
    path = renamed(written, "I002_T3_C2_D5_VM1.txt")
    write_csv(path.parent, "I005_T16_C5_D35_VM5.txt;5;1;first;73-74-75-76-77;125;identical;0")
    result = validate_file(path)
    assert codes(result) == [("WARNING", "V7.2")] and "not in instances.csv" in result["issues"][0]["message"]


def test_the_validator_object_is_reusable(written):
    validator = InstanceValidator()
    parsed = InstanceParser.parse_file(written)
    assert validator.validate(parsed) == validator.validate(parsed) == []
