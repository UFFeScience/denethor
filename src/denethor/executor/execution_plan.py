"""The execution plan: the workflow executions of a run, decided before anything runs.

A run executes the workflow once for each input set and each memory size, input sets varying slowest. The input
sets come ready, as lists of file names: the plan does not know how they were chosen (the run scripts of the
example workflow choose them in :mod:`denethor.executor.input_selection`). The plan holds, for each planned
execution, its own copy of the workflow steps with the provider, the memory size, the input files and the active
activities applied; the executor runs those steps as they are. Building a plan reads only the specification and
the folder of input files: it calls no provider and no database, so ``--dry-run`` prints it and stops.

The execution tag is not part of the plan: it belongs to each execution and is given when the execution starts
(``wetag_<start time in ms>``), so running the same plan again gives new tags.
"""
from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from typing import Optional, Sequence

from denethor import constants as const
from denethor.utils import file_utils as dfu
from denethor.utils.workflow_spec import WorkflowSpec

PROVIDERS = (const.AWS_LAMBDA, const.AWS_EC2, const.LOCAL)

# The default memory size of a run, by provider.
DEFAULT_MEMORIES = {const.AWS_LAMBDA: (128,), const.AWS_EC2: (1024,), const.LOCAL: (1024,)}

DISPLAYED_INPUTS = 6


class PlanError(ValueError):
    """The options do not describe a valid run."""


@dataclass(frozen=True)
class PlannedExecution:
    """One workflow execution of the plan. The tag is given when it starts, not here."""

    index: int
    memory: int
    input_files: tuple[str, ...]
    workflow_steps: list = field(compare=False)

    @property
    def n_files(self) -> int:
        return len(self.input_files)


@dataclass(frozen=True)
class ExecutionPlan:
    """The executions of a run, with the specification and the environment they run under."""

    provider: str
    memories: tuple[int, ...]
    active_steps: Optional[list]
    input_sets: tuple[tuple[str, ...], ...]
    executions: tuple[PlannedExecution, ...]
    spec: WorkflowSpec = field(compare=False)
    env_properties: dict = field(compare=False)
    input_dir: str = ""

    @property
    def workflow_name(self) -> Optional[str]:
        return self.spec.workflow_name


def parse_activities(value) -> Optional[list]:
    """``"a,b"`` or a list -> ``["a", "b"]``; ``None`` keeps the active flags of the specification."""
    if value is None:
        return None
    names = value.split(",") if isinstance(value, str) else list(value)
    names = [name.strip() for name in names if name.strip()]
    if not names:
        raise PlanError("--activities needs at least one activity")
    return names


def input_folder(spec: WorkflowSpec) -> str:
    """The folder of the input files of the workflow (``data_params.input_files_path``)."""
    folder = spec.input_folder()
    if not folder:
        raise PlanError("no step of the specification reads input files (data_params.input_files_path)")
    return folder


def available_inputs(spec: WorkflowSpec, project_root: str = ".") -> list[str]:
    """The files of the input folder of the workflow, in natural order."""
    folder = input_folder(spec)
    return dfu.list_files(folder if os.path.isabs(folder) else os.path.join(project_root, folder), None)


def build_execution_plan(
    spec: WorkflowSpec,
    env_properties: dict,
    *,
    provider: str,
    input_sets: Sequence[Sequence[str]],
    memories: Optional[Sequence[int]] = None,
    activities=None,
    project_root: str = ".",
) -> ExecutionPlan:
    """Build the plan of a run: each input set (a list of file names of the input folder) once per memory size.

    ``memories`` defaults to ``DEFAULT_MEMORIES[provider]``. The specification given is not changed: every planned
    execution gets its own copy of the steps.
    """
    if provider not in PROVIDERS:
        raise PlanError(f"unknown provider {provider!r}: use one of {', '.join(PROVIDERS)}")

    memory_list = _memories(provider, memories, spec)
    active_steps = parse_activities(activities)
    if active_steps is not None:
        unknown = [name for name in active_steps if name not in spec.activity_names]
        if unknown:
            raise PlanError(f"unknown activities: {', '.join(unknown)} "
                            f"(the workflow has {', '.join(spec.activity_names)})")

    folder = input_folder(spec)
    sets = _check_input_sets(input_sets, available_inputs(spec, project_root), folder)

    executions = []
    for files in sets:
        for memory in memory_list:
            steps = copy.deepcopy(spec.workflow_steps)
            for step in steps:
                step["provider"] = provider
                step["memory"] = memory
                data_params = step.get("data_params") or {}
                if data_params.get("input_files_path"):
                    data_params["input_files_list"] = list(files)
                if active_steps is not None:
                    step["active"] = step["activity"] in active_steps
            executions.append(PlannedExecution(len(executions) + 1, memory, files, steps))

    return ExecutionPlan(
        provider=provider,
        memories=tuple(memory_list),
        active_steps=active_steps,
        input_sets=sets,
        executions=tuple(executions),
        spec=spec,
        env_properties=env_properties,
        input_dir=folder,
    )


def _memories(provider, memories, spec: WorkflowSpec) -> list[int]:
    memory_list = list(memories) if memories else list(DEFAULT_MEMORIES[provider])
    for memory in memory_list:
        if isinstance(memory, bool) or not isinstance(memory, int) or memory <= 0:
            raise PlanError(f"memory sizes are positive integers in MB, got {memory!r}")
    duplicates = sorted({m for m in memory_list if memory_list.count(m) > 1})
    if duplicates:
        raise PlanError(f"memory sizes given more than once: {duplicates}")
    configured = spec.memories(provider)
    if configured:
        unknown = [m for m in memory_list if m not in configured]
        if unknown:
            raise PlanError(f"memory sizes without a configuration of {provider} in the specification: {unknown} "
                            f"(configured: {configured})")
    return memory_list


def _check_input_sets(input_sets, available, folder) -> tuple[tuple[str, ...], ...]:
    if isinstance(input_sets, str) or not input_sets:
        raise PlanError("no input set: give at least one list of input files")
    known = set(available)
    sets = []
    for files in input_sets:
        if isinstance(files, str):
            raise PlanError(f"an input set is a list of file names, got {files!r}")
        files = tuple(files)
        if not files:
            raise PlanError("empty input set")
        repeated = sorted({name for name in files if files.count(name) > 1})
        if repeated:
            raise PlanError(f"files given more than once in an input set: {', '.join(repeated)}")
        missing = [name for name in files if name not in known]
        if missing:
            raise PlanError(f"input files not found in {folder}: {', '.join(missing)}")
        sets.append(files)
    return tuple(sets)


def invocations(planned: PlannedExecution) -> list[tuple[str, str]]:
    """``(activity, invocations)`` of the active steps of a planned execution.

    A step that runs once for each item of its input (``for_each_input``) has as many invocations as items: known
    before the run for the input files, known only at run time for the files that an earlier step produces.
    """
    rows = []
    for step in planned.workflow_steps:
        if step.get("active") is False:
            continue
        data_params = step.get("data_params") or {}
        if step.get("strategy") == const.FOR_ALL_INPUTS:
            count = "1"
        elif data_params.get("input_files_path"):
            count = f"{planned.n_files} (one per input file)"
        else:
            count = f"one per item of {data_params.get('param_in')}"
        rows.append((step["activity"], count))
    return rows


def format_plan(plan: ExecutionPlan) -> str:
    """The plan as ``--dry-run`` prints it."""
    log_dir = plan.env_properties.get("denethor", {}).get("log.path", "").replace("[provider_tag]", plan.provider)
    active = plan.active_steps if plan.active_steps is not None else "as in the specification"
    lines = [
        f"Execution plan: {len(plan.executions)} workflow executions on {plan.provider}",
        f"  memory sizes (MB):  {', '.join(map(str, plan.memories))}",
        f"  input sets:         {len(plan.input_sets)}, from {plan.input_dir}",
        f"  active activities:  {active}",
        f"  run metadata file:  {os.path.join(log_dir, 'run_metadata_<start time>.json')}",
        "",
        "    #  files  memory  input files",
    ]
    for planned in plan.executions:
        files = list(planned.input_files)
        shown = ", ".join(files[:DISPLAYED_INPUTS])
        if len(files) > DISPLAYED_INPUTS:
            shown += f", ... (+{len(files) - DISPLAYED_INPUTS})"
        lines.append(f"  {planned.index:>3}  {planned.n_files:>5}  {planned.memory:>6}  {shown}")
    if plan.executions:
        first = plan.executions[0]
        lines += ["", f"  invocations of execution 1 ({first.n_files} input files):"]
        for activity, count in invocations(first):
            lines.append(f"    {activity:<28} {count}")
        lines.append(f"  logs: {_log_location(plan, log_dir)}")
    return "\n".join(lines)


def _log_location(plan: ExecutionPlan, log_dir: str) -> str:
    if plan.provider == const.AWS_LAMBDA:
        return ("CloudWatch, log group /aws/lambda/<activity>_<memory>; saved by the import in "
                f"{log_dir}/")
    log_file = plan.env_properties.get("denethor", {}).get("log.file", "log_[execution_tag]_[activity_name].log")
    log_file = log_file.replace("[execution_tag]", "<tag>").replace("[activity_name]", "<activity>")
    return os.path.join(log_dir, log_file)
