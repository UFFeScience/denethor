import re
from collections import Counter
from denethor import constants
from denethor.utils import utils as du
from denethor.utils.workflow_spec import FILE_HASH
from denethor.core.model import *


# A record written through the logging module reaches CloudWatch twice in AWS Lambda: once from the Denethor
# stream handler ("[INFO] <time> <record>") and once from the handler that the Lambda runtime attaches to the
# root logger ("[INFO]\t<time>\t<request id>\t<record>"). Records written with print arrive once, with no prefix.
_LOGGER_PREFIX = re.compile(r"^\[[A-Z]+\] \d{4}-\d{2}-\d{2}T\S+ ")
_RUNTIME_PREFIX = re.compile(r"^\[[A-Z]+\]\t\d{4}-\d{2}-\d{2}T\S+\t[0-9a-fA-F-]{36}\t")


def split_emitter(message: str):
    """
    Tell which handler wrote a log message and return the record without the handler prefix.

    Returns:
        tuple: ("runtime", record), ("logger", record) or (None, message) when the message has no prefix.
    """
    match = _RUNTIME_PREFIX.match(message)
    if match:
        return "runtime", message[match.end():]
    match = _LOGGER_PREFIX.match(message)
    if match:
        return "logger", message[match.end():]
    return None, message


def parse_message(message: str, stats_attributes: dict, default_separator: str):
    """
    Parse the log message field and extract attributes based on the provided stats attributes.

    Args:
        message (str): The log message to parse.
        stats_attributes (dict): The dictionary containing the stats attributes.
        default_separator (str): The default separator to use.

    Returns:
        dict: The parsed attributes as a dictionary.
    """
    log_type = find_log_type(message, stats_attributes)

    if not log_type or log_type not in stats_attributes:
        return None

    # Prepare a dictionary to store the parsed attributes
    parsed_message = {"logType": log_type}

    # Iterate over each attribute
    for attribute in stats_attributes[log_type]:

        sep = attribute.get("separator", f"{default_separator}")
        # Use regex to extract the attribute value from the message
        pattern = f"{attribute['searchKey']}:\\s*(.*?)(?:{sep}|$)"
        match = re.search(pattern, message)

        if match:
            # Store the attribute value in the dictionary
            str_val = match.group(1).strip()
            if attribute["dataType"] == "integer":
                parsed_message[attribute["fieldName"]] = du.parse_int(str_val)
            elif attribute["dataType"] == "float":
                parsed_message[attribute["fieldName"]] = du.parse_float(str_val)
            else:
                parsed_message[attribute["fieldName"]] = str_val
        else:
            # If the attribute is not found, store None
            parsed_message[attribute["fieldName"]] = None

    return parsed_message


def validate_log(service_execution: ServiceExecution, parsed_message: dict, log: dict):
    """
    Validate the log against the service execution object.

    Args:
        service_execution (ServiceExecution): The service execution object.
        parsed_message (dict): The parsed message as a dictionary.
        log (dict): The log entry being validated.

    Raises:
        ValueError: If any validation fails.
    """
    if service_execution.request_id != parsed_message["request_id"]:
        raise ValueError(
            f"Request ID mismatch: {service_execution.request_id} != {parsed_message['request_id']}"
        )

    if service_execution.log_stream_name != log["logStreamName"]:
        raise ValueError(
            f"Log stream name mismatch: {service_execution.log_stream_name} != {log['logStreamName']}"
        )


def parse_execution_logs(
    service_execution: ServiceExecution, logs: list, statistics: dict, unfinished_end_time_ms: int = None
) -> bool:
    """
    Parse all the execution logs for the same request id and update the ServiceExecution object.

    Args:
        service_execution (ServiceExecution): The service execution object to update.
        logs (list): The list of logs to parse.
        statistics (dict): The dictionary containing the statistics.
        unfinished_end_time_ms (int): for the activity where a failed execution stopped, the end of the execution.
            On a VM (and locally) the activities run in the process, so the activation that raised wrote its START
            record and no END: it gets this end time, and a duration from its start to it (zero included); a START
            after this end time is refused. Without it, an activation without END is an error (a truncated log).

    Returns:
        bool: True when the activation has its END record.
    """

    default_stats = statistics["default_statistics"]
    custom_stats = statistics["custom_statistics"]
    default_sep = statistics["default_separator"]

    stats = default_stats | custom_stats
    # A run metadata file written before FileHash existed does not list it among the FILE_TRANSFER fields: the hash
    # of a log that has one is read all the same
    transfer_fields = stats.get("FILE_TRANSFER")
    if transfer_fields is not None and all(f["searchKey"] != FILE_HASH["searchKey"] for f in transfer_fields):
        stats = {**stats, "FILE_TRANSFER": transfer_fields + [FILE_HASH]}

    # Records still waiting for the copy written by the other handler, by (emitter, record)
    unpaired = Counter()

    # iterate over each log in the logs list
    for log in logs:

        # Skip the second copy of a record that both handlers wrote, so that it is imported once
        emitter, record = split_emitter(log["message"])
        if emitter:
            twin = ("logger" if emitter == "runtime" else "runtime", record)
            if unpaired[twin] > 0:
                unpaired[twin] -= 1
                continue
            unpaired[(emitter, record)] += 1

        parsed_message = parse_message(log["message"], stats, default_sep)

        if not parsed_message:
            print(f"Message not parsed. Ignoring log: {log}")
            continue

        validate_log(service_execution, parsed_message, log)

        if parsed_message["logType"] in default_stats:
            process_default_stats(service_execution, parsed_message, log["timestamp"])

        elif parsed_message["logType"] in custom_stats:
            process_custom_stats(service_execution, parsed_message)

        else:
            raise ValueError(
                f"Could not parse message for activity: {service_execution.activity}. LogType unknown: {parsed_message['logType']}. LogMessage: {log['message']}"
            )

    finished = service_execution.end_time is not None
    if not finished and unfinished_end_time_ms is not None and service_execution.start_time is not None:
        execution_end = du.convert_ms_to_datetime(unfinished_end_time_ms)
        if service_execution.start_time > execution_end:
            raise ValueError(
                f"ServiceExecution has no END record and starts after the end of the execution: "
                f"{describe_activation(service_execution)} started at {service_execution.start_time.isoformat()}, "
                f"the execution ended at {execution_end.isoformat()}"
            )
        service_execution.end_time = execution_end
        if service_execution.duration is None:
            elapsed = service_execution.end_time - service_execution.start_time
            service_execution.duration = elapsed.total_seconds() * 1000

    validate_service_execution(service_execution)
    return finished


def process_default_stats(
    service_execution: ServiceExecution, parsed_message: dict, timestamp: int
):
    """
    Process the default stats based on the parsed message. The default stats are predefined and are always present.

    Args:
        service_execution (ServiceExecution): The service execution object.
        parsed_message (dict): The parsed message as a dictionary.
        timestamp (int): The timestamp of the log.

    Raises:
        ValueError: If the log type is unknown.
    """
    match parsed_message["logType"]:
        # "message": "START RequestId: 61844da7-1258-4c61-876b-fe1c873d806d Version: $LATEST\n",
        case "START":
            service_execution.start_time = du.convert_ms_to_datetime(timestamp)

        # "message": "END RequestId: fe0a47f4-dc9b-4019-942b-67c418a91cfd\n",
        case "END":
            service_execution.end_time = du.convert_ms_to_datetime(timestamp)

        # "message": "REPORT RequestId: fe0a47f4-dc9b-4019-942b-67c418a91cfd\tDuration: 697.91 ms\tBilled Duration: 698 ms\tMemory Size: 128 MB\tMax Memory Used: 110 MB\t\n",
        # "message": "PRODUCED_FILES_INFO RequestId: fe0a47f4-dc9b-4019-942b-67c418a91cfd\t FilesCount: 1 files\t FilesSize: 640 bytes\t TransferDuration: 66.41030899999123 ms\t Provider: aws_lambda\t  ProducedFiles: ['tree_ORTHOMCL256.nexus']\n",
        # "message": "CONSUMED_FILES_INFO RequestId: fe0a47f4-dc9b-4019-942b-67c418a91cfd\t FilesCount: 1 files\t FilesSize: 2666 bytes\t TransferDuration: 89.58651699998654 ms\t ConsumedFiles: ['ORTHOMCL256']\n",
        case "REPORT" | "PRODUCED_FILES_INFO" | "CONSUMED_FILES_INFO":
            service_execution.set_attributes_from_dict(parsed_message)

        # "message": "FILE_TRANSFER RequestId: fe0a47f4-dc9b-4019-942b-67c418a91cfd\t TransferType: produced\t Action: upload_to_s3\t FileName: tree_ORTHOMCL256.nexus\t Bucket: denethor\t FilePath: tree/tree_ORTHOMCL256.nexus\t LocalFilePath: /tmp/tree/tree_ORTHOMCL256.nexus\t FileSize: 640 bytes\t TransferDuration: 66.41030899999123 ms\n",
        case "FILE_TRANSFER":
            file = File.from_dict(parsed_message)
            execution_file = ExecutionFile.from_dict(parsed_message)
            execution_file.file = file
            service_execution.execution_files.append(execution_file)

        case "_":
            raise ValueError(
                f"Could not parse message. LogType unknown: {parsed_message['logType']}. LogMessage: {parsed_message['message']}"
            )


def process_custom_stats(service_execution: ServiceExecution, parsed_message: dict):
    """
    Process the custom stats based on the parsed message. The custom stats are defined by the user for each activity.

    Args:
        service_execution (ServiceExecution): The service execution object.
        parsed_message (dict): The parsed message as a dictionary.
    """
    # Custom statistics are stored in the tables "statistics" and "execution_statistics": "fieldName" is the name
    # of the statistic and the type of the value decides the column that holds it; "request_id" is skipped
    for field_name, value in parsed_message.items():
        if field_name != "request_id" and field_name != "logType":
            stat = Statistics(statistics_name=field_name, statistics_description="")
            execution_stat = ExecutionStatistics(statistics=stat)
            if type(value) == int:
                execution_stat.value_integer = value
            elif type(value) == float:
                execution_stat.value_float = value
            elif type(value) == str:
                execution_stat.value_string = value
            else:
                raise ValueError(
                    f"Could not parse statistic {field_name}: unsupported value type {type(value).__name__} (value: {value!r})"
                )
            service_execution.execution_statistics.append(execution_stat)


def find_log_type(message: str, stats_attributes: dict) -> str:
    tokens = message.split()
    for stat in stats_attributes.keys():
        if stat in tokens:
            return stat
    return None


# Fields every activation needs (columns NOT NULL), and those that the REPORT record of AWS Lambda gives
REQUIRED_FIELDS = ("start_time", "end_time", "duration")
LAMBDA_REQUIRED_FIELDS = ("start_time", "end_time", "duration", "billed_duration", "memory_size", "max_memory_used")


def describe_activation(service_execution: ServiceExecution) -> str:
    """``request_id <id> of activity <name>``: the activation in a message (its __str__ is a full dump)."""
    activity = getattr(service_execution.activity, "activity_name", None) or service_execution.activity_id
    return f"request_id {service_execution.request_id} of activity {activity}"


def validate_service_execution(service_execution: ServiceExecution):
    """
    Validate the service execution object to ensure all required fields are present.

    Args:
        service_execution (ServiceExecution): The service execution object to validate.

    Raises:
        ValueError: If any required field is missing.
    """
    if not service_execution.request_id:
        raise ValueError(f"ServiceExecution is missing request_id for: {describe_activation(service_execution)}")

    for field_name in REQUIRED_FIELDS:
        if getattr(service_execution, field_name) is None:
            hint = " (no END record: a truncated log)" if field_name == "end_time" else ""
            raise ValueError(
                f"ServiceExecution is missing {field_name} for: {describe_activation(service_execution)}{hint}"
            )

    if service_execution.provider_conf.provider.provider_tag == constants.AWS_LAMBDA:
        for field_name in LAMBDA_REQUIRED_FIELDS:
            if not getattr(service_execution, field_name):
                raise ValueError(
                    f"ServiceExecution is missing {field_name} for: {describe_activation(service_execution)}"
                )
