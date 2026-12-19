import os, json, time, hashlib
from datetime import datetime, timezone
from typing import Dict
from denethor.core.model.Provider import Provider
from denethor.core.model.WorkflowExecution import WorkflowExecution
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
    Retrieves logs from AWS EC2 and saves them to a file.

    Raises:
        ValueError: If no log records were found.

    Returns:
        str: The name of the log file with path.
    """

    log_file = log_file_path(
        provider.provider_tag, workflow_execution.execution_tag, activity_name, memory, env_properties
    )

    # The log file must have been retrieved from the instance beforehand
    # (scripts/aws/ec2/retrieve_log_file_from_instance.sh); this function only converts it to JSON.

    log_file_json = convert_log_to_json(log_file)

    return log_file_json


def log_file_path(
    provider_tag: str,
    execution_tag: str,
    activity_name: str,
    memory: int,
    env_properties: Dict[str, str],
) -> str:
    """Path of the plain-text log file of one activity in one execution, from ``env_properties``."""
    log_path = env_properties.get("denethor").get("log.path")
    log_file_name = env_properties.get("denethor").get("log.file")

    log_path = log_path.replace("[provider_tag]", provider_tag)
    log_file_name = log_file_name.replace("[execution_tag]", execution_tag).replace(
        "[activity_name]", activity_name
    )
    return os.path.join(log_path, log_file_name)


def convert_log_to_json(file_path: str) -> str:
    """
    Convert a plain-text log file to JSON, written next to it with the extension .json.

    Args:
        file_path (str): Path of the plain-text log file.

    Returns:
        str: Path of the JSON file.
    """
    json_logs = read_log_events(file_path)

    # Same folder and name as the input file, with the extension .json
    output_file = f"{os.path.splitext(file_path)[0]}.json"

    with open(output_file, "w") as json_file:
        json.dump(json_logs, json_file, indent=4)

    return output_file


def read_log_events(file_path: str) -> list:
    """
    Read a plain-text log file of a virtual machine as a list of events in the CloudWatch layout
    (``logStreamName``, ``timestamp``, ``logLevel``, ``message``). Nothing is written.

    Args:
        file_path (str): Path of the plain-text log file.
    """
    json_logs = []

    # The log stream name carries a hash of the file name
    file_name = file_path.split("/")[-1]
    hash_value = hashlib.sha256(
        file_name.encode()
    ).hexdigest()

    with open(file_path, "r") as log_file:
        for line in log_file:
            # Skip empty lines
            if not line.strip():
                continue

            # Split the line into three parts: log level, timestamp and message
            parts = line.split(" ", 2)
            if len(parts) < 3:
                raise ValueError(f"Invalid log line: {line.strip()}")

            p1, p2, p3 = parts  # logLevel, timestamp, message

            # Remove the brackets around the log level
            log_level = p1.strip("[]")

            # Convert the timestamp to milliseconds
            try:
                timestamp = int(
                    datetime.strptime(p2, "%Y-%m-%dT%H:%M:%S.%fZ")
                    .replace(tzinfo=timezone.utc)
                    .timestamp() * 1000
                )
            except ValueError:
                raise ValueError(
                    f"Invalid timestamp in log line: {line.strip()}"
                )
            # The timestamp must be positive
            if timestamp <= 0:
                raise ValueError(
                    f"Invalid timestamp {timestamp} in log line: {line.strip()}"
                )

            # Build the log stream name
            date_part = p2.split("T")[0].replace("-", "/")  # e.g. "2025/04/03"
            log_stream_name = f"{date_part}/[VM-EC2]{hash_value}"

            # One event, in the layout of a CloudWatch event
            json_logs.append(
                {
                    "logStreamName": log_stream_name,
                    "timestamp": timestamp,
                    "logLevel": log_level,
                    "message": p3.strip(),
                }
            )

    return json_logs
