"""Writes an instance in the instance file format.

The file is read by programs, so its numbers do not follow the locale of the database server or of the
machine: decimal point, no thousands separator, no scientific notation, and None for a time that was not
measured. Columns are separated by a tab and each section starts with a comment line naming them.

Two layouts exist among the instances already published, and both can be written:

full   times with every digit of the measured value, costs with the 15 significant digits of a double, and a
       blank line after each section;
fixed  times with 10 decimal places, costs with 14, and no blank line after the last section.

The header and the VM and storage price sections are the same in both: limits with 4 (time) and 10 (cost)
decimal places, VM values as the catalog holds them and storage prices per byte with 28 decimal places.
"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from denethor.instance_generator.generator import Instance

HEADER = "#<#tasks> <#config> <#data> <#vms> <#buckets> <#bucket_ranges> <max_running_time> <max_financial_cost>"
TASKS = (
    "#<task_id> <activity_id> <task_type__0-VM__1-VM_FX> <vm_cpu_time> "
    "<n_input> [<id_input>...] <n_output> [<id_output>...]"
)
DATA = "#<data_id> <data_size> <read_time_avg> <write_time_avg> <is_static> <n_source_devices> [<device_id>...]"
VMS = "#<vm_id> <cpu_slowdown> <cost_per_second> <storage_bytes> <bandwidth_mbps>"
TIME_COST = (
    "#<task_id> <activity_id> <conf_id> <task_cost> <task_time_duration> <task_time_init> "
    "<task_time_cpu> <task_time_read> <task_time_write> <task_count>"
)
BUCKET_RANGES = "#<bucket_range_id> <size1_bytes> <size2_bytes> <cost_per_byte>"

LAYOUTS = ("full", "fixed")
SIGNIFICANT_DIGITS = 15  # what a double holds
TIME_DECIMALS, COST_DECIMALS = 10, 14  # fixed layout
TIME_LIMIT_DECIMALS, COST_LIMIT_DECIMALS = 4, 10  # header
STORAGE_PRICE_DECIMALS = 28


def number(value) -> str:
    """A value as it is: the shortest text that reads back to the same number."""
    if value is None:
        return "None"
    if isinstance(value, float):
        return format(Decimal(repr(value)), "f")
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def cost(value) -> str:
    """A computed cost, rounded to the significant digits of a double, without trailing zeros."""
    if value is None:
        return "None"
    if isinstance(value, float):
        decimals = max(0, SIGNIFICANT_DIGITS - len(str(int(abs(value)))))
        value_text = f"{value:.{decimals}f}"
    else:
        value_text = format(Decimal(value), "f")
    if "." in value_text:
        value_text = value_text.rstrip("0").rstrip(".")
    return value_text


def fixed(value, decimals: int) -> str:
    return "None" if value is None else f"{float(value):.{decimals}f}"


def _list(items) -> str:
    return "[" + ",".join(str(item) for item in items) + "]"


def _section(comment: str, rows) -> str:
    lines = [comment] + ["\t".join(row) for row in rows]
    return "\n".join(lines) + "\n"


def render(instance: Instance, layout: str = "full") -> str:
    """The text of the instance file."""
    if layout not in LAYOUTS:
        raise ValueError(f"unknown layout: {layout!r}")
    if layout == "full":
        time, task_cost = number, cost
    else:
        time = lambda value: fixed(value, TIME_DECIMALS)  # noqa: E731
        task_cost = lambda value: fixed(value, COST_DECIMALS)  # noqa: E731
    header = instance.header
    sections = [
        _section(
            HEADER,
            [
                [
                    str(header.num_tasks),
                    str(header.num_configs),
                    str(header.num_data),
                    str(header.num_vms),
                    str(header.num_buckets),
                    str(header.num_bucket_ranges),
                    fixed(header.max_running_time, TIME_LIMIT_DECIMALS),
                    fixed(header.max_financial_cost, COST_LIMIT_DECIMALS),
                ]
            ],
        ),
        _section(
            TASKS,
            [
                [
                    task.task_id,
                    str(task.activity_id),
                    str(task.task_type),
                    time(task.vm_cpu_time),
                    str(task.n_input),
                    _list(task.input_ids),
                    str(task.n_output),
                    _list(task.output_ids),
                ]
                for task in instance.tasks
            ],
        ),
        _section(
            DATA,
            [
                [
                    data.data_id,
                    str(data.data_size_bytes),
                    time(data.read_time_avg),
                    time(data.write_time_avg),
                    str(data.is_static),
                    str(data.n_source_devices),
                    _list(data.device_ids),
                ]
                for data in instance.data
            ],
        ),
        _section(
            VMS,
            [
                [
                    vm.vm_id,
                    number(vm.cpu_slowdown),
                    number(vm.cost_per_second),
                    str(vm.storage_bytes),
                    number(vm.bandwidth_mbps),
                ]
                for vm in instance.vms
            ],
        ),
        _section(
            TIME_COST,
            [
                [
                    config.task_id,
                    str(config.activity_id),
                    str(config.conf_id),
                    task_cost(config.task_cost),
                    time(config.task_time_duration),
                    time(config.task_time_init),
                    time(config.task_time_cpu),
                    time(config.task_time_read),
                    time(config.task_time_write),
                    str(config.task_count),
                ]
                for config in instance.configs
            ],
        ),
        _section(
            BUCKET_RANGES,
            [
                [
                    bucket_range.bucket_range_id,
                    str(bucket_range.size1_bytes),
                    str(bucket_range.size2_bytes),
                    fixed(bucket_range.cost_per_byte, STORAGE_PRICE_DECIMALS),
                ]
                for bucket_range in instance.bucket_ranges
            ],
        ),
    ]
    return "\n".join(sections) + ("\n" if layout == "full" else "")


def _span(we_ids) -> str:
    """Workflow execution ids in a compact form: (68, 69, 70, 72) -> '68-70+72'."""
    spans, start, last = [], None, None
    for we_id in sorted(we_ids):
        if start is None:
            start = last = we_id
        elif we_id == last + 1:
            last = we_id
        else:
            spans.append((start, last))
            start = last = we_id
    if start is not None:
        spans.append((start, last))
    return "+".join(str(a) if a == b else f"{a}-{b}" for a, b in spans)


def file_name(instance: Instance) -> str:
    """I<inputs>_T<tasks>_C<configurations>_D<data>_VM<vm types>__fx<executions>__vm<executions>.txt"""
    header, group = instance.header, instance.group
    return (
        f"I{group.input_count:03d}_T{header.num_tasks}_C{header.num_configs}_D{header.num_data}"
        f"_VM{header.num_vms}__fx{_span(group.we_ids_fx)}__vm{_span(group.we_ids_vm)}.txt"
    )


def write(instance: Instance, output_dir, layout: str = "full") -> Path:
    """Writes the instance file in output_dir and returns its path."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / file_name(instance)
    path.write_text(render(instance, layout), encoding="utf-8", newline="\n")
    return path
