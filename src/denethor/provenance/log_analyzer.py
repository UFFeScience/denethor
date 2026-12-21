from denethor.core.model import *
from denethor.core.service import *
from denethor.core.repository import *
from . import file_hashes
from . import log_parser as parser
from denethor.utils import log_utils as dlu


def extract_and_persist_log_data(
    provider: Provider,
    workflow_execution: WorkflowExecution,
    activity_name: str,
    memory: int,
    log_data: list,
    statistics_dict: dict,
    unfinished_end_time_ms: int = None,
    unfinished_error: str = None,
) -> tuple[int, int]:
    """
    Extracts the activations of one activity from its log events and records those that are not recorded yet.

    An activation is identified by its request id within the workflow execution. One that is already recorded is
    left as it is: its row, transfers and statistics are not rewritten. A new activation is written in a
    transaction of its own (row, files, transfers and statistics), committed when it is complete; an error rolls
    back that activation and is raised, and the activations committed before it stay.

    Args:
        - provider: The provider object persisted in the database.
        - workflow_execution: The workflow execution object persisted in the database.
        - activity_name (str): The activity name (e.g., 'tree_constructor').
        - memory (int): The memory size of the Lambda function.
        - log_data (list): The log events of the activity, in the CloudWatch layout.
        - statistics_dict (dict): Information about the statistics.
        - unfinished_end_time_ms (int), unfinished_error (str): for the activity where a failed execution stopped,
          the end of the execution and its error. An activation without its END record (on a VM, the one that
          raised) is recorded with that end time and, when its log has no error line, that error.

    Raises:
        ValueError: If the activity, the configuration or a statistic is not found in the database.

    Returns:
        tuple: (activations imported, activations already recorded).
    """

    # Retrieving the activity and configuration from the database and checking if they exist
    activity = workflow_activity_service.get_by_name_and_workflow(
        activity_name, workflow_execution.workflow
    )

    provider_conf = provider_conf_service.get_by_provider_and_memory(provider, memory)

    recorded = service_execution_repo.request_ids_of_execution(workflow_execution.we_id)
    statistics_by_name = {}
    imported = present = 0

    # Filters and organizes log records by RequestId
    logs_by_request = dlu.group_logs_by_request(log_data)
    errors_by_request = dlu.error_messages_by_request(log_data)

    # Iterating over the set of logs for a request_id
    # Each set represents a complete execution of the activity for a set of input files (i.e., a task)
    for request_id, logs in logs_by_request.items():

        if request_id in recorded:
            present += 1
            continue

        print(
            f"\n------------------------------------------------------------------------------------"
        )
        print(f"Parsing Logs of {activity_name} | RequestId: {request_id}")
        print(
            f"------------------------------------------------------------------------------------"
        )

        service_execution = ServiceExecution(
            request_id=request_id,
            log_stream_name=logs[0]["logStreamName"],
            workflow_execution=workflow_execution,
            activity=activity,
            provider_conf=provider_conf,
        )

        finished = parser.parse_execution_logs(service_execution, logs, statistics_dict, unfinished_end_time_ms)

        if errors_by_request.get(request_id):
            service_execution.error_message = "\n".join(errors_by_request[request_id])
        elif not finished and unfinished_error:
            service_execution.error_message = unfinished_error
        if not finished:
            print(f">>>> {activity_name} | RequestId: {request_id} has no END record: the execution failed in it. "
                  "Recorded with the end of the execution as end_time.")

        if service_execution.memory_size and memory != service_execution.memory_size:
            raise ValueError(
                f"Memory size in log mismatch for {activity_name} | RequestId: {request_id} | Expected: {memory} | Found: {service_execution.memory_size}"
            )

        # The hash of each file: FileHash of the log or, in a log written before it, the manifest; none is an error
        file_hashes.fill_from_manifest(service_execution.execution_files, parser.describe_activation(service_execution))

        print(
            f">>>> Saving Execution info of {activity_name} | RequestId: {request_id} to Database"
        )

        try:
            service_execution_db, se_created = service_execution_repo.get_or_create(
                service_execution
            )
            if not se_created:
                # Recorded by another import since the request ids were read: keep what it wrote.
                present += 1
                continue
            print(
                f">>>>>> Saving Service Execution info: [{service_execution_db.se_id}]={activity.activity_name} ({service_execution_db.duration} ms)"
            )

            # Files and transfers of the activation, in batch; a file with two hashes in the activation, or recorded
            # with another hash, is refused with nothing of the activation written
            try:
                execution_file_service.process_execution_files_in_batch(
                    service_execution.execution_files, service_execution_db
                )
            except ValueError as error:
                raise type(error)(f"{parser.describe_activation(service_execution)}: {error}") from error

            # Custom statistics of the activation; the statistics themselves were registered from statistics_info
            for exec_stat in service_execution.execution_statistics:
                name = exec_stat.statistics.statistics_name
                if name not in statistics_by_name:
                    statistics_by_name[name] = statistics_repo.get_by_name(name)
                statistics_db = statistics_by_name[name]
                if not statistics_db:
                    raise ValueError(f"Statistics {name} not found in Database!")
                execution_statistics_repo.create(
                    {
                        "se_id": service_execution_db.se_id,
                        "statistics_id": statistics_db.statistics_id,
                        "value_float": exec_stat.value_float,
                        "value_integer": exec_stat.value_integer,
                        "value_string": exec_stat.value_string,
                    }
                )

            session.commit()
        except BaseException:
            session.rollback()
            raise

        imported += 1
        recorded.add(request_id)
        print(
            f"Finished saving Service Execution info to Database: [{service_execution_db.se_id}] {request_id}"
        )

    return imported, present
