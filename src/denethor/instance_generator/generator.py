"""Reads the provenance database and assembles scheduling instances.

The aggregation stays in SQL (the files of sql/, with bound parameters); what is computed here is what does
not belong to a query: the grouping of executions by input set, the totals of the header and the checks
that stop the generation when the executions do not describe a complete instance.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional, Sequence

from sqlalchemy import text
from sqlalchemy.engine import Connection

from denethor.instance_generator import limits as limit_rules
from denethor.instance_generator.instance_io import (
    BucketRangeRow,
    ConfigRow,
    DataRow,
    TaskRow,
    VmRow,
    WorkflowInstance,
)

SQL_PATH = Path(__file__).resolve().parent / "sql"

FUNCTION_PROVIDER = "aws_lambda"
VM_PROVIDER = "aws_ec2"

# Statistics that hold the computation time of each activity of the PhyloTreeMiner workflow.
PHYLOTREEMINER_CPU_STATISTICS = (
    "tree_duration",
    "subtree_duration",
    "maf_db_creator_duration",
    "maf_db_aggregator_duration",
)


class InstanceGeneratorError(Exception):
    """The executions given do not describe a complete instance."""


@dataclass(frozen=True)
class LambdaPricing:
    """AWS Lambda price: per GB-second of execution and per request, in USD."""

    gb_second: float = 0.0000166667
    request: float = 0.0000002


@dataclass(frozen=True)
class ExecutionGroup:
    """Executions of the workflow over the same input set."""

    input_count: int
    input_list: str
    we_ids_fx: tuple[int, ...]
    we_ids_vm: tuple[int, ...]

    @property
    def we_ids(self) -> tuple[int, ...]:
        return self.we_ids_fx + self.we_ids_vm


@dataclass
class Instance:
    """A scheduling instance: the six sections of the instance file and the executions it came from."""

    group: ExecutionGroup
    header: WorkflowInstance
    tasks: list[TaskRow]
    data: list[DataRow]
    vms: list[VmRow]
    configs: list[ConfigRow]
    bucket_ranges: list[BucketRangeRow]
    warnings: list[str] = field(default_factory=list)


class InstanceGenerator:
    """Builds instances from workflow executions recorded in the provenance database.

    conn            open SQLAlchemy connection to the database
    pricing         function price used in the cost of each task
    cpu_statistics  names of the statistics that hold the computation time of the activities in a VM
    device          name given to the storage device of the static files
    """

    def __init__(
        self,
        conn: Connection,
        pricing: LambdaPricing = LambdaPricing(),
        cpu_statistics: Sequence[str] = PHYLOTREEMINER_CPU_STATISTICS,
        device: str = "denethor_bucket",
    ):
        self.conn = conn
        self.pricing = pricing
        self.cpu_statistics = list(cpu_statistics)
        self.device = device
        self.left_out: list[tuple[int, str]] = []  # executions of the last groups() call left out, with their info

    # ---- executions

    def groups(self, we_ids: Iterable[int], optional: Iterable[int] = ()) -> list[ExecutionGroup]:
        """Splits the executions by input set and by where they ran (function or VM).

        Every identifier must be an execution with activations, except the ones in optional (the gaps of
        a range, for instance), which are left out when they are not.

        An execution marked in workflow_execution.info (a failed workflow, an import that did not complete) is
        not used: given alone it is an error; in optional it is left out and listed in left_out.
        """
        we_ids = sorted(set(we_ids))
        rows = self._query("executions", we_ids=we_ids)

        marked = {row.we_id: row.info.strip() for row in rows if row.info and row.info.strip()}
        unusable = sorted(set(marked) - set(optional))
        if unusable:
            raise InstanceGeneratorError(
                "Workflow executions marked as unusable in workflow_execution.info: "
                + "; ".join(f"{we_id}: {marked[we_id]}" for we_id in unusable)
            )
        self.left_out = sorted(marked.items())
        rows = [row for row in rows if row.we_id not in marked]

        missing = sorted(set(we_ids) - {row.we_id for row in rows} - set(optional))
        if missing:
            raise InstanceGeneratorError(f"Workflow executions not found, or without activations: {missing}")

        providers: dict[int, set[str]] = {}
        for row in rows:
            providers.setdefault(row.we_id, set()).add(row.provider_tag)
        mixed = sorted(we_id for we_id, tags in providers.items() if len(tags) > 1)
        if mixed:
            raise InstanceGeneratorError(f"Workflow executions that ran on more than one provider: {mixed}")
        unknown = sorted({row.provider_tag for row in rows} - {FUNCTION_PROVIDER, VM_PROVIDER})
        if unknown:
            raise InstanceGeneratorError(f"Providers the generator does not know: {unknown}")

        by_input: dict[tuple[int, str], dict[str, list[int]]] = {}
        for row in rows:
            key = (row.input_count, row.input_list)
            by_input.setdefault(key, {FUNCTION_PROVIDER: [], VM_PROVIDER: []})[row.provider_tag].append(row.we_id)

        return [
            ExecutionGroup(
                input_count=input_count,
                input_list=input_list,
                we_ids_fx=tuple(ids[FUNCTION_PROVIDER]),
                we_ids_vm=tuple(ids[VM_PROVIDER]),
            )
            for (input_count, input_list), ids in sorted(by_input.items(), key=lambda item: item[1][FUNCTION_PROVIDER] + item[1][VM_PROVIDER])
        ]

    # ---- one instance

    def generate(
        self,
        group: ExecutionGroup,
        limits: str = "rational",
        margin: float = limit_rules.DEFAULT_MARGIN,
        max_running_time: Optional[float] = None,
        max_financial_cost: Optional[float] = None,
    ) -> Instance:
        """Builds the instance of one input set.

        The limits of the header follow one of the rules of the limits module, "rational" (with its margin)
        or "sequential". Either limit can be replaced by the deadline and the budget the instance should carry.
        """
        if limits not in ("rational", "sequential"):
            raise InstanceGeneratorError(f"Unknown rule for the limits: {limits!r}")
        if not group.we_ids_fx:
            raise InstanceGeneratorError(f"No function execution for the input set of {group.we_ids_vm}")
        if not group.we_ids_vm:
            raise InstanceGeneratorError(f"No VM execution for the input set of {group.we_ids_fx}")

        fx, vm = list(group.we_ids_fx), list(group.we_ids_vm)
        prices = {"gb_second_price": self.pricing.gb_second, "request_price": self.pricing.request}

        tasks = [
            TaskRow(
                task_id=str(row.task_id),
                activity_id=row.activity_id,
                task_type=row.task_type,
                vm_cpu_time=row.vm_cpu_time,
                n_input=row.input_count,
                input_ids=_ids(row.input_list),
                n_output=row.output_count,
                output_ids=_ids(row.output_list),
            )
            for row in self._query("tasks", we_ids_fx=fx, we_ids_vm=vm, cpu_statistics=self.cpu_statistics)
        ]
        data = [
            DataRow(
                data_id=str(row.data_id),
                data_size_bytes=row.data_size_bytes,
                read_time_avg=row.read_time_avg,
                write_time_avg=row.write_time_avg,
                is_static=int(row.is_static),
                n_source_devices=int(row.is_static),
                device_ids=[self.device],
            )
            for row in self._query("data", we_ids_fx=fx)
        ]
        vms = [
            VmRow(
                vm_id=str(row.vm_id),
                cpu_slowdown=row.cpu_slowdown,
                cost_per_second=row.cost_per_second,
                storage_bytes=int(row.storage_bytes),
                bandwidth_mbps=row.bandwidth_mbps,
            )
            for row in self._query("vms")
        ]
        configs = [
            ConfigRow(
                task_id=str(row.task_id),
                activity_id=row.activity_id,
                conf_id=row.conf_id,
                task_cost=row.task_cost,
                task_time_duration=row.task_time_duration,
                task_time_init=row.task_time_init,
                task_time_cpu=row.task_time_cpu,
                task_time_read=row.task_time_read,
                task_time_write=row.task_time_write,
                task_count=row.task_count,
            )
            for row in self._query("time_cost", we_ids_fx=fx, **prices)
        ]
        bucket_ranges = [
            BucketRangeRow(
                bucket_range_id=str(row.bucket_range_id),
                size1_bytes=int(row.size1_bytes),
                size2_bytes=int(row.size2_bytes),
                cost_per_byte=row.cost_per_byte,
            )
            for row in self._query("bucket_ranges")
        ]
        buckets = self._query("buckets", we_ids=fx + vm)

        header = WorkflowInstance(
            num_tasks=len(tasks),
            num_configs=len({config.conf_id for config in configs}),
            num_data=len(data),
            num_vms=len(vms),
            num_buckets=len(buckets),
            num_bucket_ranges=len(bucket_ranges),
            max_running_time=0.0,
            max_financial_cost=0.0,
        )
        instance = Instance(group, header, tasks, data, vms, configs, bucket_ranges)
        self._check(instance)

        if limits == "rational":
            time_limit, cost_limit = limit_rules.rational(instance, margin)
        else:
            measured = self._query("limits", we_ids=fx + vm, **prices)
            time_limit = max(row.running_time for row in measured)
            cost_limit = max(row.financial_cost for row in measured if row.we_id in group.we_ids_fx)
        header.max_running_time = time_limit if max_running_time is None else max_running_time
        header.max_financial_cost = cost_limit if max_financial_cost is None else max_financial_cost
        return instance

    # ---- checks

    def _check(self, instance: Instance) -> None:
        """Stops when the sections do not agree with each other; uneven sampling becomes a warning."""
        errors = []
        if not instance.tasks:
            errors.append("no task found for the function executions")
        if not instance.vms:
            errors.append("the VM catalog (vm_configurations) is empty")
        if not instance.bucket_ranges:
            errors.append("the storage price ranges (bucket_ranges) are empty")

        without_vm_time = [task.task_id for task in instance.tasks if task.vm_cpu_time is None]
        if without_vm_time:
            errors.append(
                f"{len(without_vm_time)} task(s) without computation time in the VM executions "
                f"(statistics {self.cpu_statistics}), e.g. task {without_vm_time[0]}"
            )

        task_ids = [task.task_id for task in instance.tasks]
        if len(set(task_ids)) != len(task_ids):
            errors.append("a task appears more than once")

        data_ids = {data.data_id for data in instance.data}
        static_ids = {data.data_id for data in instance.data if data.is_static}
        for task in instance.tasks:
            if task.n_input != len(task.input_ids) or task.n_output != len(task.output_ids):
                errors.append(f"task {task.task_id}: file count differs from the file list")
            unknown = (set(task.input_ids) | set(task.output_ids)) - data_ids
            if unknown:
                errors.append(f"task {task.task_id}: files outside the data section: {sorted(unknown)[:5]}")
            if set(task.output_ids) & static_ids:
                errors.append(f"task {task.task_id}: writes a file marked as static")

        conf_ids = {config.conf_id for config in instance.configs}
        confs_of_task: dict[str, set[int]] = {}
        for config in instance.configs:
            confs_of_task.setdefault(config.task_id, set()).add(config.conf_id)
        if set(confs_of_task) != set(task_ids):
            errors.append("the time and cost matrix does not cover the same tasks as the task section")
        incomplete = [task_id for task_id, confs in confs_of_task.items() if confs != conf_ids]
        if incomplete:
            errors.append(
                f"{len(incomplete)} task(s) were not run in every configuration {sorted(conf_ids)}, "
                f"e.g. task {incomplete[0]}"
            )

        if errors:
            raise InstanceGeneratorError(
                f"Input set of {instance.group.input_count} file(s), executions {list(instance.group.we_ids)}: "
                + "; ".join(errors)
            )

        counts = {config.task_count for config in instance.configs}
        if len(counts) > 1:
            instance.warnings.append(
                f"tasks were averaged over different numbers of activations ({min(counts)} to {max(counts)})"
            )

    # ---- database

    def _query(self, name: str, **params):
        sql = (SQL_PATH / f"{name}.sql").read_text(encoding="utf-8")
        return self.conn.execute(text(sql), params).fetchall()


def _ids(file_list: Optional[str]) -> list[str]:
    """'1,2,3' -> ['1', '2', '3']"""
    return [item.strip() for item in (file_list or "").split(",") if item.strip()]
