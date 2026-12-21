from dataclasses import dataclass, field
from typing import List, Dict, Optional
import time
from denethor.utils import utils as du
from denethor import constants as const
from denethor.core.model import *
from denethor.core.repository import *
from denethor.core.service import *
from . import log_retriever_manager as lrm
from . import log_analyzer as lam
from .file_hashes import FileHashError


@dataclass
class ImportReport:
    """What an import did with one workflow execution."""

    execution_tag: str
    #: True when this import created the workflow execution row, False when it was already recorded.
    execution_created: bool = False
    #: Activations written by this import, by activity.
    imported: Dict[str, int] = field(default_factory=dict)
    #: Activations found in the logs and already recorded, by activity (left as they were).
    present: Dict[str, int] = field(default_factory=dict)
    #: For an execution recorded as failed, the text written to workflow_execution.info.
    failure: Optional[str] = None
    #: Activations recorded before this import whose consumed_files_count + produced_files_count differs from their
    #: rows of execution_file (recorded in part by an earlier release, or with duplicated rows); not completed.
    incomplete: int = 0

    @property
    def total_imported(self) -> int:
        return sum(self.imported.values())

    @property
    def total_present(self) -> int:
        return sum(self.present.values())

    def summary(self) -> str:
        state = "new" if self.execution_created else "already recorded"
        failed = f"; failed ({self.failure})" if self.failure else ""
        return (f"{self.execution_tag}: execution {state}; activations imported: {self.total_imported}, "
                f"already recorded: {self.total_present}{failed}")


def failure_info(errors: Optional[List[str]]) -> Optional[str]:
    """The ``workflow_execution.info`` of an execution recorded with ``errors``: ``FAILED: <errors>``."""
    if not errors:
        return None
    return f"{const.FAILED_EXECUTION_CODE}: " + "; ".join(str(error) for error in errors)


def steps_to_import(workflow_steps: List[Dict], errors: Optional[List[str]], failed_activity: Optional[str]):
    """``(step, required)`` of the active steps whose logs the import reads.

    For a completed execution every active step is required. For a failed one the steps after
    ``failed_activity`` never ran and are left out, the steps before it are required, and the failed step (or every
    step, when the activity is not known) is read if it has logs: the error may have come before any log line.
    """
    active = [step for step in workflow_steps if step.get("active") is not False]
    if not errors:
        return [(step, True) for step in active]
    names = [step.get("activity") for step in active]
    if failed_activity not in names:
        return [(step, False) for step in active]
    position = names.index(failed_activity)
    return [(step, i < position) for i, step in enumerate(active[: position + 1])]


def check_that_every_file_has_a_hash() -> None:
    """Raise ``FileHashError`` when a file of the database has no ``file_hash_code``.

    Release 1.1 compares the hash of each file with the one recorded for it, so it imports only into a database where
    every file has one. The hashes are not filled in here: the message says how.
    """
    missing = session.query(File).filter(File.file_hash_code.is_(None)).count()
    if missing:
        session.rollback()
        files = "1 file of the database has" if missing == 1 else f"{missing} files of the database have"
        raise FileHashError(
            f"{files} no file_hash_code: nothing was imported, and no hash was filled in or changed. Release 1.1 "
            "compares the SHA-256 of each file with the one recorded for it, so it imports only into a database "
            "where every file has one. If the database is the dump of 2025-06-29 (database/backup_29-06-2025/), "
            "apply the adjustments to it first (database/adjustments/README.md; adjustment 03 fills in the hashes). "
            "If it was imported with a release older than 1.1, fill in the hashes of those files (the sha256 of "
            "their bytes) before importing.")


def import_provenance_from_aws(
    execution_tag: str,
    start_time_ms: int,
    end_time_ms: int,
    runtime_data: dict,
    provider_info: dict,
    workflow_info: dict,
    workflow_steps: List[Dict],
    statistics_info: dict,
    env_properties: Dict[str, str],
    errors: Optional[List[str]] = None,
    failed_activity: Optional[str] = None,
) -> ImportReport:
    """
    Import the provenance of one workflow execution from its logs.

    An execution recorded with ``errors`` (in the run metadata) is imported as well: ``workflow_execution.info``
    gets ``FAILED: <errors>``, and the logs are read up to ``failed_activity`` (see :func:`steps_to_import`). The
    error lines of an activation in its logs go to ``service_execution.error_message``. In ``failed_activity``, when
    it is recorded, an activation without its END record (on a VM or locally the activities run in the process, so
    the one that raised stops before END) is recorded with the end of the execution as end_time, the duration from
    its start to it, and the error of the execution in error_message when its log has none; one whose START comes
    after the end of the execution is refused. An activation without END anywhere else is an error (a truncated
    log).

    What is already recorded is kept as it is, so importing the same execution again writes nothing:

    * the provider is looked up by tag, a configuration by provider and memory size, the workflow by name, an
      activity by workflow and name, a statistic by name; only the missing ones are created;
    * the workflow execution is looked up by ``execution_tag``; a recorded one is not changed;
    * an activation is looked up by its request id within the execution; a recorded one is skipped, with its
      transfers and statistics, and the activations of the logs that are missing are imported. A recorded
      activation is not completed either: one written in part by an import of an earlier release stays so, and
      is counted in ``ImportReport.incomplete`` (its file counts differ from its rows of execution_file).

    The registrations of the first point are committed together, then the workflow execution, then each new
    activation in a transaction of its own. Before the first write, a database with a file without
    ``file_hash_code`` stops the import (:func:`check_that_every_file_has_a_hash`); in offline mode the log file of
    every active step is checked too, so a missing file stops the import with nothing written for this execution.

    Returns:
        ImportReport: whether the execution was created, and the activations imported and already recorded.
    """

    report = ImportReport(execution_tag, failure=failure_info(errors))
    steps = steps_to_import(workflow_steps, errors, failed_activity)

    check_that_every_file_has_a_hash()

    if const.is_offline():
        required = [step for step, needed in steps if needed]
        missing = lrm.missing_saved_log_files(execution_tag, required, env_properties)
        if missing:
            raise FileNotFoundError(
                f"Offline mode: execution {execution_tag} not imported, log files not found:\n  "
                + "\n  ".join(missing)
            )

    prov_start_time_ms = int(time.time() * 1000)

    print(
        f"\n>>> Execution Tag: {execution_tag} | Provenance import start time is: {prov_start_time_ms} ms | {du.convert_ms_to_str(prov_start_time_ms)}"
    )

    try:
        # Save or Retrieve Workflow Basic Information: Provider, Workflow, Activities, Statistics, Configurations
        provider_service.get_or_create(provider_info)
        workflow_service.get_or_create(workflow_info)
        statistics_service.get_or_create(statistics_info)
        session.commit()

        workflow = workflow_service.get_by_name(workflow_info.get("workflow_name"))

        workflow_execution, report.execution_created = workflow_execution_service.get_or_create(
            workflow,
            execution_tag,
            start_time_ms,
            end_time_ms,
            runtime_data,
            info=report.failure,
        )
        session.commit()
    except BaseException:
        session.rollback()
        raise

    print(
        f"\n>>> {'Saving' if report.execution_created else 'Already recorded, kept as it is'}: Workflow Execution {workflow_execution}"
    )
    recorded_before = (
        set() if report.execution_created else service_execution_repo.request_ids_of_execution(workflow_execution.we_id)
    )

    for step in workflow_steps:
        if step.get("active") is False:
            print(f"\n>>> Activity: {step.get('activity')} is inactive. Skipping...")

    if errors:
        print(f"\n>>> The execution failed: {report.failure}")
        left_out = [step.get("activity") for step in workflow_steps if step.get("active") is not False
                    and step not in [s for s, _ in steps]]
        if left_out:
            print(f">>> Not run, so not imported: {', '.join(left_out)}")

    # For each step whose logs are read
    for step, required in steps:

        activity_name = step.get("activity")

        memory = step.get("memory")
        provider_tag = step.get("provider")
        provider = provider_service.get_by_tag(provider_tag)

        print(
            f"Importing provenance:\n Execution Tag: {execution_tag}\n Activity: {activity_name}\n Memory: {memory}\n Start Time: {start_time_ms}\n End Time: {end_time_ms}"
        )

        # Retrieve logs from AWS or EC2 VMs (offline: read the saved log file)
        try:
            log_data = lrm.load_log_events(
                provider,
                workflow_execution,
                activity_name,
                memory,
                env_properties,
            )
        except (FileNotFoundError, ValueError) as error:
            if required:
                raise
            print(f">>> No logs of {activity_name}, where the execution failed: {error}")
            continue

        # Extract and persist log data into the database. In failed_activity, the step where a failed execution
        # stopped, the activation that raised may have no END record (on a VM): it gets the end of the execution and
        # its error. Anywhere else, and when failed_activity is not recorded, an activation without END is an error.
        unfinished = {} if not errors or activity_name != failed_activity else {
            "unfinished_end_time_ms": end_time_ms, "unfinished_error": "; ".join(str(e) for e in errors)}
        imported, present = lam.extract_and_persist_log_data(
            provider,
            workflow_execution,
            activity_name,
            memory,
            log_data,
            statistics_info,
            **unfinished,
        )
        report.imported[activity_name] = report.imported.get(activity_name, 0) + imported
        report.present[activity_name] = report.present.get(activity_name, 0) + present

    report.incomplete = service_execution_repo.transfer_count_mismatches(workflow_execution.we_id, recorded_before)

    print(f"Finished importing provenance | {report.summary()}")

    prov_end_time_ms = int(time.time() * 1000)

    print(
        f">>> Provenance import start time: {du.convert_ms_to_str(prov_start_time_ms)}"
    )

    print(f">>> Provenance import end time: {du.convert_ms_to_str(prov_end_time_ms)}")

    print(f">>> Provenance import duration: {prov_end_time_ms - prov_start_time_ms} ms")

    return report
