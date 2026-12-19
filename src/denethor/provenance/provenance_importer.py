from dataclasses import dataclass, field
from typing import List, Dict
import time
from denethor.utils import utils as du
from denethor import constants as const
from denethor.core.model import *
from denethor.core.repository import *
from denethor.core.service import *
from . import log_retriever_manager as lrm
from . import log_analyzer as lam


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

    @property
    def total_imported(self) -> int:
        return sum(self.imported.values())

    @property
    def total_present(self) -> int:
        return sum(self.present.values())

    def summary(self) -> str:
        state = "new" if self.execution_created else "already recorded"
        return (f"{self.execution_tag}: execution {state}; activations imported: {self.total_imported}, "
                f"already recorded: {self.total_present}")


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
) -> ImportReport:
    """
    Import the provenance of one workflow execution from its logs.

    What is already recorded is kept as it is, so importing the same execution again writes nothing:

    * the provider is looked up by tag, a configuration by provider and memory size, the workflow by name, an
      activity by workflow and name, a statistic by name; only the missing ones are created;
    * the workflow execution is looked up by ``execution_tag``; a recorded one is not changed;
    * an activation is looked up by its request id within the execution; a recorded one is skipped, with its
      transfers and statistics, and the activations of the logs that are missing are imported.

    The registrations of the first point are committed together, then the workflow execution, then each new
    activation in a transaction of its own. In offline mode the log file of every active step is checked before
    the first write, so a missing file stops the import with nothing written for this execution.

    Returns:
        ImportReport: whether the execution was created, and the activations imported and already recorded.
    """

    report = ImportReport(execution_tag)

    if const.is_offline():
        missing = lrm.missing_saved_log_files(execution_tag, workflow_steps, env_properties)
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
        )
        session.commit()
    except BaseException:
        session.rollback()
        raise

    print(
        f"\n>>> {'Saving' if report.execution_created else 'Already recorded, kept as it is'}: Workflow Execution {workflow_execution}"
    )

    # For each step in the workflow
    for step in workflow_steps:

        activity_name = step.get("activity")

        # Check if the step is active
        if step.get("active") is False:
            print(f"\n>>> Activity: {activity_name} is inactive. Skipping...")
            continue

        memory = step.get("memory")
        provider_tag = step.get("provider")
        provider = provider_service.get_by_tag(provider_tag)

        print(
            f"Importing provenance:\n Execution Tag: {execution_tag}\n Activity: {activity_name}\n Memory: {memory}\n Start Time: {start_time_ms}\n End Time: {end_time_ms}"
        )

        # Retrieve logs from AWS or EC2 VMs (offline: read the saved log file)
        log_data = lrm.load_log_events(
            provider,
            workflow_execution,
            activity_name,
            memory,
            env_properties,
        )

        # Extract and persist log data into the database
        imported, present = lam.extract_and_persist_log_data(
            provider,
            workflow_execution,
            activity_name,
            memory,
            log_data,
            statistics_info,
        )
        report.imported[activity_name] = report.imported.get(activity_name, 0) + imported
        report.present[activity_name] = report.present.get(activity_name, 0) + present

    print(f"Finished importing provenance | {report.summary()}")

    prov_end_time_ms = int(time.time() * 1000)

    print(
        f">>> Provenance import start time: {du.convert_ms_to_str(prov_start_time_ms)}"
    )

    print(f">>> Provenance import end time: {du.convert_ms_to_str(prov_end_time_ms)}")

    print(f">>> Provenance import duration: {prov_end_time_ms - prov_start_time_ms} ms")

    return report
