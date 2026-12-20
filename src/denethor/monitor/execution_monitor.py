"""The Monitor: records a run and each of its workflow executions in the run metadata file.

The file is ``<log.path>/run_metadata_<start time>.json`` (``log.path`` of ``conf/env.properties``, with the
provider in it). Its layout is the one of the archived runs, which the import script reads:

* ``run_details``: start and end of the run, workflow, provider, memory sizes and active activities, followed by
  the keys that the caller gives in ``run_details`` and that the Monitor records as they are (the run scripts of
  the example workflow record there how they chose the input sets: ``file_selection_mode``, ``file_count_list``,
  ``workflow_input_files_by_count`` and ``seed``, :mod:`denethor.executor.input_selection`);
* ``provider_info``, ``workflow_info``, ``statistics_info`` and ``env_properties``;
* ``executions[<execution tag>]``: ``n_files``, ``memory``, ``workflow_start_time_ms``, ``workflow_end_time_ms``,
  ``workflow_runtime_data``, ``workflow_steps`` and ``errors`` (a list of strings, empty when the execution
  completed); ``failed_activity`` is added for an execution that failed in an activity.

The whole document is written when the run starts and written again after each execution, to a temporary file
that replaces the previous one (``os.replace``): the file is always complete JSON, a failure is recorded with its
message, and the executions recorded before it stay. So the provenance of the executions already recorded can be
imported while the run goes on.

With an importer (``--import``), each execution is imported right after it is recorded, in the same thread: the
next execution starts when the import ends. An import that fails is reported and the run goes on; the file stays
valid, so the import script can be run on it later.
"""
from __future__ import annotations

import json
import os
import time
from typing import Callable, Optional

from denethor.utils import utils as du

# importer(run metadata file, document, execution tag) -> report with a summary() method
Importer = Callable[[str, dict, str], object]


RUN_DETAILS = ("run_start_time", "run_end_time", "run_duration", "workflow_name", "provider", "memory_list",
               "set_active_steps")


class ExecutionMonitor:
    """Records the run of an execution plan (see the module docstring)."""

    def __init__(self, plan, importer: Optional[Importer] = None, log_dir: Optional[str] = None,
                 run_details: Optional[dict] = None):
        clash = sorted(set(run_details or {}) & set(RUN_DETAILS))
        if clash:
            raise ValueError(f"run_details given by the caller repeat keys of the Monitor: {clash}")
        self.plan = plan
        self.importer = importer
        self.extra_run_details = dict(run_details or {})
        log_path = plan.env_properties["denethor"]["log.path"]
        self.log_dir = log_dir or log_path.replace("[provider_tag]", plan.provider)
        self.path: Optional[str] = None
        self.document: Optional[dict] = None
        self.imported: list = []
        self.import_failures: list = []
        self._started_at: Optional[float] = None

    # ---- the run

    def start(self) -> str:
        """Create the run metadata file with the run details and no execution; returns its path."""
        run_start_time = du.now_str()
        self._started_at = time.monotonic()
        os.makedirs(self.log_dir, exist_ok=True)
        suffix = du.sanitize(run_start_time.replace("+00:00", "UTC"))
        path = os.path.join(self.log_dir, f"run_metadata_{suffix}.json")
        if os.path.exists(path):
            raise FileExistsError(f"run metadata file already exists: {path}")
        self.path = path
        self.document = {
            "run_details": self._run_details(run_start_time),
            "provider_info": self.plan.spec.provider_info,
            "workflow_info": self.plan.spec.workflow_info,
            "statistics_info": self.plan.spec.statistics_info,
            "env_properties": self.plan.env_properties,
            "executions": {},
        }
        self._write()
        return path

    def finish(self) -> None:
        """Record the end and the duration (in seconds) of the run."""
        details = self.document["run_details"]
        details["run_end_time"] = du.now_str()
        details["run_duration"] = time.monotonic() - self._started_at
        self._write()

    def _run_details(self, run_start_time: str) -> dict:
        plan = self.plan
        details = {
            "run_start_time": run_start_time,
            "run_end_time": None,
            "run_duration": None,
            "workflow_name": plan.workflow_name,
            "provider": plan.provider,
            "memory_list": list(plan.memories),
            "set_active_steps": plan.active_steps,
        }
        details.update(self.extra_run_details)
        return details

    # ---- the executions

    def free_start_time(self, start_time_ms: int) -> int:
        """``start_time_ms``, moved forward by 1 ms while its tag is already recorded in this run."""
        while du.generate_execution_tag(start_time_ms) in self.document["executions"]:
            start_time_ms += 1
        return start_time_ms

    def record(
        self,
        execution_tag: str,
        planned,
        start_time_ms: int,
        end_time_ms: int,
        runtime_data: Optional[dict],
        errors: list,
        failed_activity: Optional[str] = None,
    ) -> None:
        """Record one execution, completed (``errors`` empty) or failed, and import it when there is an importer."""
        entry = {
            "n_files": planned.n_files,
            "memory": planned.memory,
            "workflow_start_time_ms": start_time_ms,
            "workflow_end_time_ms": end_time_ms,
            "workflow_runtime_data": runtime_data,
            "workflow_steps": planned.workflow_steps,
            "errors": [str(error) for error in errors],
        }
        if failed_activity:
            entry["failed_activity"] = failed_activity
        self.document["executions"][execution_tag] = entry
        self._write()

        if self.importer is not None:
            self._import(execution_tag)

    def _import(self, execution_tag: str) -> None:
        print(f"\n>>> Importing the provenance of {execution_tag}")
        try:
            report = self.importer(self.path, self.document, execution_tag)
        except Exception as error:
            self.import_failures.append((execution_tag, f"{type(error).__name__}: {error}"))
            print(f">>> Import of {execution_tag} failed: {type(error).__name__}: {error}. The run goes on; import "
                  f"it later with: python src/import_provenance.py {self.path}")
            return
        self.imported.append(execution_tag)
        summary = report.summary() if hasattr(report, "summary") else report
        print(f">>> Imported: {summary}")

    # ---- the file

    def _write(self) -> None:
        temporary = f"{self.path}.tmp"
        with open(temporary, "w", encoding="utf-8") as f:
            json.dump(self.document, f, indent=4)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, self.path)
