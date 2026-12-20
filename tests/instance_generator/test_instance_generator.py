"""Instance Generator without a database: the queries are replaced by rows written here.

What is tested is what the generator does outside SQL: the grouping of the executions by input set, the totals of
the header, the checks that stop an incomplete instance, and the instance file (one number format, whatever the
locale; a file that the instance reader reads back to the same values).
"""
from __future__ import annotations

from collections import namedtuple
from decimal import Decimal

import pytest

from denethor.instance_generator import InstanceGenerator, InstanceGeneratorError, file_name, render, write
from denethor.instance_generator.instance_io import InstanceParser
from denethor.instance_generator.limits import _not_dominated
from denethor.instance_generator.writer import _span, cost, fixed, number


def rows(fields: str, *values):
    row = namedtuple("Row", fields)
    return [row(*value) for value in values]


def database():
    """Two input files, run on functions with two configurations (we 1 and 2) and on a VM (we 3)."""
    return {
        "executions": rows(
            "we_id execution_tag input_count input_list info provider_tag activation_count",
            (1, "wetag_1", 2, '["A", "B"]', None, "aws_lambda", 3),
            (2, "wetag_2", 2, '["A", "B"]', None, "aws_lambda", 3),
            (3, "wetag_3", 2, '["A", "B"]', None, "aws_ec2", 3),
            (4, "wetag_4", 1, '["A"]', None, "aws_lambda", 1),
        ),
        "tasks": rows(
            "task_id activity_id task_type vm_cpu_time input_count input_list output_count output_list",
            (10, 1, 1, 0.5, 1, "1", 1, "3"),
            (11, 1, 1, 0.00002, 1, "2", 1, "4"),
            (12, 2, 1, 1.25, 2, "3,4", 1, "5"),
        ),
        "data": rows(
            "data_id data_size_bytes read_time_avg write_time_avg is_static",
            (1, 1000, 0.1, None, True),
            (2, 2000, 0.2, None, True),
            (3, 500, 0.05, 0.03, False),
            (4, 600, 0.06, 0.04, False),
            (5, 400, None, 0.02, False),
        ),
        "vms": rows(
            "vm_id cpu_slowdown cost_per_second storage_bytes bandwidth_mbps",
            (1, Decimal("1.00000"), Decimal("0.0000051670"), 8589934592, 1250),
        ),
        "time_cost": rows(
            "task_id activity_id conf_id task_cost task_time_duration task_time_init task_time_cpu "
            "task_time_read task_time_write task_count",
            (10, 1, 1, 0.00000221500403, 0.9672, 0.7, 0.4, 0.44, 0.11, 1),
            (10, 1, 2, 0.00000207925376, 0.45, 0.8, 0.2, 0.17, 0.06, 1),
            (11, 1, 1, 0.0000022, 0.96, 0.0, 0.4, 0.44, 0.11, 1),
            (11, 1, 2, 0.0000021, 0.45, 0.0, 0.2, 0.17, 0.06, 1),
            (12, 2, 1, 0.0000052, 2.5, 0.0, 2.0, 0.4, 0.1, 1),
            (12, 2, 2, 0.0000049, 1.2, 0.0, 1.0, 0.2, 0.05, 1),
        ),
        "bucket_ranges": rows(
            "bucket_range_id size1_bytes size2_bytes cost_per_byte",
            (1, Decimal("0"), Decimal("54975581388800"), Decimal("0.0000000000377185642719268799")),
        ),
        "buckets": rows("file_bucket", ("bucket",)),
        "limits": rows(
            "we_id conf_id running_time financial_cost activation_count",
            (1, 1, 5.1272, 0.0000096, 3),
            (2, 2, 2.9, 0.0000091, 3),
            (3, 6, 7.5, 0.5, 3),
        ),
    }


class Generator(InstanceGenerator):
    def __init__(self, tables):
        super().__init__(conn=None)
        self.tables = tables

    def _query(self, name, **params):
        if name == "executions":
            return [row for row in self.tables[name] if row.we_id in params["we_ids"]]
        return self.tables[name]


@pytest.fixture
def generator():
    return Generator(database())


@pytest.fixture
def instance(generator):
    (group,) = generator.groups([1, 2, 3])
    return generator.generate(group)


# ---- executions

def test_executions_are_split_by_input_set_and_provider(generator):
    one_input, two_inputs = sorted(generator.groups([1, 2, 3, 4]), key=lambda group: group.input_count)
    assert (two_inputs.we_ids_fx, two_inputs.we_ids_vm) == ((1, 2), (3,))
    assert (one_input.we_ids_fx, one_input.we_ids_vm) == ((4,), ())


def test_an_execution_that_does_not_exist_is_an_error_unless_it_comes_from_a_range(generator):
    with pytest.raises(InstanceGeneratorError, match=r"\[9\]"):
        generator.groups([1, 9])
    assert len(generator.groups([1, 9], optional=[9])) == 1


FAILED = "FAILED: maf_database_creator: Exception: boom"


def test_a_failed_execution_given_alone_is_an_error(generator):
    generator.tables["executions"][1] = generator.tables["executions"][1]._replace(info=FAILED)
    with pytest.raises(InstanceGeneratorError, match=r"2: FAILED: maf_database_creator: Exception: boom"):
        generator.groups([1, 2, 3])


def test_a_failed_execution_in_a_range_is_left_out(generator):
    generator.tables["executions"][1] = generator.tables["executions"][1]._replace(info=FAILED)
    (group,) = generator.groups([1, 2, 3], optional=[1, 2, 3])
    assert (group.we_ids_fx, group.we_ids_vm) == ((1,), (3,))
    assert generator.left_out == [(2, FAILED)]
    instance = generator.generate(group)  # built from the others
    assert instance.group.we_ids == (1, 3)
    generator.groups([1, 3])
    assert generator.left_out == []


def test_a_blank_info_does_not_mark_an_execution(generator):
    generator.tables["executions"][1] = generator.tables["executions"][1]._replace(info="  ")
    (group,) = generator.groups([1, 2, 3])
    assert group.we_ids_fx == (1, 2)


def test_an_input_set_needs_function_and_vm_executions(generator):
    (only_functions,) = generator.groups([4])
    with pytest.raises(InstanceGeneratorError, match="No VM execution"):
        generator.generate(only_functions)
    (only_vm,) = generator.groups([3])
    with pytest.raises(InstanceGeneratorError, match="No function execution"):
        generator.generate(only_vm)


# ---- header

def test_header_totals_come_from_the_sections(instance):
    header = instance.header
    assert (header.num_tasks, header.num_configs, header.num_data) == (3, 2, 5)
    assert (header.num_vms, header.num_buckets, header.num_bucket_ranges) == (1, 1, 1)


def test_rational_limits(instance):
    """Durations in whole periods, component by component (functions read and write in parallel).

    task 10: 128 MB = 1 + ceil(0.7 + 0.4) + 1 = 4 s, 256 MB = 1 + ceil(0.8 + 0.2) + 1 = 3 s
    task 11: 3 s in both configurations
    task 12: 128 MB = 1 + ceil(2.0) + 1 = 4 s, 256 MB = 3 s; it starts when 10 and 11 have ended

    Time: tasks on their slowest configuration, 4 + 4 = 8 s, plus 25%.
    Cost: the second configuration is faster and cheaper than the first and than the VM in the three tasks.
    """
    assert instance.header.max_running_time == 10.0
    assert instance.header.max_financial_cost == pytest.approx((0.00000207925376 + 0.0000021 + 0.0000049) * 1.25)


def test_a_dearer_resource_counts_only_when_it_is_faster():
    function, fast_vm, same_speed_dearer_vm = (3.0, 0.000002), (1.0, 0.00068), (3.0, 0.00001)
    assert _not_dominated([function, fast_vm, same_speed_dearer_vm]) == [function, fast_vm]


def test_sequential_limits_are_the_measured_ones(generator):
    (group,) = generator.groups([1, 2, 3])
    header = generator.generate(group, limits="sequential").header
    assert header.max_running_time == 7.5  # the VM execution is the longest
    assert header.max_financial_cost == 0.0000096  # function cost: the VM execution does not count


def test_limits_can_be_given(generator):
    (group,) = generator.groups([1, 2, 3])
    header = generator.generate(group, max_running_time=10, max_financial_cost=0.001).header
    assert (header.max_running_time, header.max_financial_cost) == (10, 0.001)


# ---- checks

def test_a_task_without_vm_time_stops_the_generation(generator):
    task = generator.tables["tasks"][0]
    generator.tables["tasks"][0] = task._replace(vm_cpu_time=None)
    (group,) = generator.groups([1, 2, 3])
    with pytest.raises(InstanceGeneratorError, match="without computation time"):
        generator.generate(group)


def test_a_task_missing_in_a_configuration_stops_the_generation(generator):
    del generator.tables["time_cost"][1]
    (group,) = generator.groups([1, 2, 3])
    with pytest.raises(InstanceGeneratorError, match="not run in every configuration"):
        generator.generate(group)


def test_a_file_outside_the_data_section_stops_the_generation(generator):
    del generator.tables["data"][4]
    (group,) = generator.groups([1, 2, 3])
    with pytest.raises(InstanceGeneratorError, match="outside the data section"):
        generator.generate(group)


# ---- instance file

def test_numbers_do_not_follow_a_locale():
    assert number(0.00002) == "0.00002"  # no scientific notation
    assert number(11659.009624852195) == "11659.009624852195"
    assert number(None) == "None"
    assert number(Decimal("1.00000")) == "1.00000"
    assert cost(0.00000221500403) == "0.00000221500403"
    assert cost(0.1 + 0.2) == "0.3"  # rounded to the digits of a double
    assert fixed(0.0073007860000871005, 10) == "0.0073007860"
    assert fixed(None, 10) == "None"
    assert fixed(0.0405 / 2**30, 28) == "0.0000000000377185642719268811"


def test_full_layout(instance):
    text = render(instance)
    lines = text.split("\n")
    assert lines[1] == "3\t2\t5\t1\t1\t1\t10.0000\t0.0000113491"
    assert "10\t1\t1\t0.5\t1\t[1]\t1\t[3]" in lines
    assert "11\t1\t1\t0.00002\t1\t[2]\t1\t[4]" in lines
    assert "10\t1\t1\t0.00000221500403\t0.9672\t0.7\t0.4\t0.44\t0.11\t1" in lines
    assert "1\t1.00000\t0.0000051670\t8589934592\t1250" in lines
    assert "," not in text.replace("[3,4]", "") and "e-" not in text.lower()
    assert text.count("#<") == 6 and text.endswith("\n\n")


def test_fixed_layout(instance):
    text = render(instance, "fixed")
    lines = text.split("\n")
    assert lines[1] == "3\t2\t5\t1\t1\t1\t10.0000\t0.0000113491"
    assert "10\t1\t1\t0.5000000000\t1\t[1]\t1\t[3]" in lines
    assert "5\t400\tNone\t0.0200000000\t0\t0\t[denethor_bucket]" in lines
    assert "10\t1\t1\t0.00000221500403\t0.9672000000\t0.7000000000\t0.4000000000\t0.4400000000\t0.1100000000\t1" in lines
    assert text.endswith("\n") and not text.endswith("\n\n")


@pytest.mark.parametrize("layout", ["full", "fixed"])
def test_the_file_is_read_back(instance, tmp_path, layout):
    parsed = InstanceParser.parse_file(write(instance, tmp_path, layout))
    assert parsed.tasks == instance.tasks
    assert parsed.configs == instance.configs
    assert parsed.header.max_running_time == 10.0
    assert parsed.header.max_financial_cost == pytest.approx(instance.header.max_financial_cost, abs=1e-10)
    assert [data.read_time_avg for data in parsed.data] == [0.1, 0.2, 0.05, 0.06, None]
    assert [(data.is_static, data.n_source_devices) for data in parsed.data] == [(1, 1), (1, 1), (0, 0), (0, 0), (0, 0)]
    assert parsed.bucket_ranges[0].size2_bytes == 54975581388800


def test_file_name(instance):
    assert file_name(instance) == "I002_T3_C2_D5_VM1__fx1-2__vm3.txt"
    assert _span([68, 69, 70, 72, 80, 81]) == "68-70+72+80-81"
