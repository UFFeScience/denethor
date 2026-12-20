"""Runs an execution plan, one workflow execution after the other, and hands each one to the Monitor.

Each execution gets its tag when it starts (``wetag_<start time in ms>``). One that fails is recorded under its
tag with the error message, the activity where it stopped and what it had produced, and the run goes on with the
next planned execution.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from denethor.executor import workflow_executor as dexec
from denethor.utils import utils as du


@dataclass
class ExecutionOutcome:
    """What happened to one planned execution."""

    index: int
    execution_tag: str
    errors: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def run_execution_plan(plan, monitor, execute=None) -> list[ExecutionOutcome]:
    """Run the executions of ``plan`` in order; ``monitor`` records each one (and imports it, with an importer).

    ``execute`` replaces ``workflow_executor.execute_workflow`` (tests).
    """
    execute = execute or dexec.execute_workflow
    outcomes = []
    for planned in plan.executions:
        start_time_ms = monitor.free_start_time(int(time.time() * 1000))
        execution_tag = du.generate_execution_tag(start_time_ms)
        print(f"\n>>> Execution {planned.index}/{len(plan.executions)}: {execution_tag} | {planned.n_files} input "
              f"files | {planned.memory} MB")

        failed_activity = None
        try:
            tag, start_time_ms, end_time_ms, runtime_data = execute(
                planned.workflow_steps, plan.env_properties, start_time_ms
            )
            errors = []
        except dexec.WorkflowExecutionError as error:
            tag, end_time_ms, runtime_data = error.execution_tag, error.end_time_ms, error.runtime_data
            failed_activity = error.activity
            errors = [error.message]
        except Exception as error:
            tag, end_time_ms, runtime_data = execution_tag, int(time.time() * 1000), None
            errors = [f"{type(error).__name__}: {error}"]

        if errors:
            print(f">>> Execution {tag} failed: {errors[0]}")
        monitor.record(tag, planned, start_time_ms, end_time_ms, runtime_data, errors, failed_activity)
        outcomes.append(ExecutionOutcome(planned.index, tag, errors))
    return outcomes
