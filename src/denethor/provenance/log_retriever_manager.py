import os, json, time
from datetime import datetime
from typing import Dict, List
from denethor.core.model.Provider import Provider
from denethor.core.model.WorkflowExecution import WorkflowExecution
from denethor.provenance import log_retriever_lambda as lrl, log_retriever_ec2 as lre
from denethor.utils import utils as du
from denethor import constants as const


def retrieve_logs(
    provider: Provider,
    workflow_execution: WorkflowExecution,
    activity_name: str,
    memory: int,
    env_properties: Dict[str, str],
) -> str:
    """
    Retrieves logs from Provider and saves them to a file.

    Args:
        provider (Provider): The provider object.
        workflow_execution (WorkflowExecution): The workflow execution object.
        activity_name (str): The name of the activity to retrieve logs from.
        env_properties (Dict[str, str]): The environment properties.

    Raises:
        ValueError: If no log records were found.

    Returns:
        str: The name of the log file with path.
    """

    if provider.provider_tag == const.AWS_LAMBDA:
        log_file = lrl.retrieve_logs(
            provider, workflow_execution, activity_name, memory, env_properties
        )
    
    elif provider.provider_tag == const.AWS_EC2:
        log_file = lre.retrieve_logs(
            provider, workflow_execution, activity_name, memory, env_properties
        )

    return log_file


def load_log_events(
    provider: Provider,
    workflow_execution: WorkflowExecution,
    activity_name: str,
    memory: int,
    env_properties: Dict[str, str],
) -> list:
    """
    The log events of one activity in one execution, as a list in the CloudWatch layout.

    Offline, the saved file is only read: the plain-text log of a virtual machine is converted in memory and no
    JSON copy is written next to it. Otherwise the logs are retrieved as by :func:`retrieve_logs`.
    """
    if provider.provider_tag == const.AWS_EC2 and const.is_offline():
        log_file = lre.log_file_path(
            provider.provider_tag, workflow_execution.execution_tag, activity_name, memory, env_properties
        )
        print(f"Offline mode: reading the saved log file {log_file}")
        return lre.read_log_events(log_file)

    log_file = retrieve_logs(provider, workflow_execution, activity_name, memory, env_properties)
    with open(log_file) as f:
        return json.load(f)


def missing_saved_log_files(
    execution_tag: str, workflow_steps: List[Dict], env_properties: Dict[str, str]
) -> List[str]:
    """
    Log files that an offline import of the execution would need and that do not exist, one per active step.

    Steps of a provider without saved log files (neither AWS Lambda nor AWS EC2) are left out.
    """
    missing = []
    for step in workflow_steps:
        if step.get("active") is False:
            continue
        provider_tag, activity_name, memory = step.get("provider"), step.get("activity"), step.get("memory")
        if provider_tag == const.AWS_LAMBDA:
            log_file = lrl.log_file_path(provider_tag, execution_tag, activity_name, memory, env_properties)
            if lrl.saved_log_file(log_file) is None:
                missing.append(log_file)
        elif provider_tag == const.AWS_EC2:
            log_file = lre.log_file_path(provider_tag, execution_tag, activity_name, memory, env_properties)
            if not os.path.isfile(log_file):
                missing.append(log_file)
    return missing


# Define a function to print logs in an organized manner
def print_logs_to_console(logs: list) -> None:
    print("-" * 80)
    for log_item in logs:
        # Convert Unix timestamp to human-readable date and time
        log_datetime = datetime.fromtimestamp(log_item["timestamp"] / 1000.0).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        print(f"Timestamp: {log_item['timestamp']}")
        print(f"DateTime: {log_datetime}")
        # print(f"IngestionTime: {item['ingestionTime']}")
        # print(f"EventId: {item['eventId']}")
        print(f"Message: {log_item['message']}")
    print("-" * 80)
