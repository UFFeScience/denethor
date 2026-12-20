from typing import List, Dict, Optional
import os, time
from denethor.utils import utils as du, file_utils as dfu
from denethor.executor import execution_manager as dem


class WorkflowExecutionError(Exception):
    """A workflow execution stopped by an error, with what it had produced until then.

    The original exception is the ``__cause__`` (also in ``cause``). ``runtime_data`` holds the input files and the
    results of the activities that completed, in the layout of the runtime data of a complete execution.
    """

    def __init__(
        self,
        execution_tag: str,
        start_time_ms: int,
        end_time_ms: int,
        activity: Optional[str],
        runtime_data: dict,
        cause: BaseException,
    ):
        self.execution_tag = execution_tag
        self.start_time_ms = start_time_ms
        self.end_time_ms = end_time_ms
        self.activity = activity
        self.runtime_data = runtime_data
        self.cause = cause
        super().__init__(f"{execution_tag}: {self.message}")

    @property
    def message(self) -> str:
        """The error as the run metadata records it: ``<activity>: <exception type>: <message>``."""
        prefix = f"{self.activity}: " if self.activity else ""
        return f"{prefix}{type(self.cause).__name__}: {self.cause}"


def execute_workflow(
    workflow_steps: List[Dict],
    env_properties: Dict[str, str],
    start_time_ms: int,
) -> tuple[str, int, int, dict]:
    """
    Execute the workflow based on the provided steps and environment properties.

    The caller gives the start time and the execution tag is derived from it (``wetag_<start_time_ms>``), so the
    caller knows the tag of the execution even when it fails.

    Args:
        workflow_steps (List[Dict]): The list of workflow steps to execute.
        env_properties (Dict[str, str]): The environment properties.
        start_time_ms (int): The start time of the execution, in milliseconds since the epoch.
    Returns:
        tuple: A tuple containing:
            - str: The execution tag.
            - int: The workflow start time in milliseconds.
            - int: The workflow end time in milliseconds.
            - dict: The runtime data produced during the workflow execution.
    Raises:
        ValueError: If ``start_time_ms`` is not a positive integer.
        WorkflowExecutionError: If a step fails; it carries the tag, the times, the activity of the step and the
            runtime data produced until then.
    """

    if isinstance(start_time_ms, bool) or not isinstance(start_time_ms, int) or start_time_ms <= 0:
        raise ValueError(f"start_time_ms must be a positive integer (milliseconds), got {start_time_ms!r}")

    workflow_start_time_ms = start_time_ms
    workflow_end_time_ms = None

    execution_tag = du.generate_execution_tag(workflow_start_time_ms)

    print(
        f"\n>>> Workflow {execution_tag} start time is: {workflow_start_time_ms} ms | {du.convert_ms_to_str(workflow_start_time_ms)}"
    )
    print(">>> Execution TAG: ", execution_tag)
    print(">>> Working directory: ", os.getcwd())

    # Dictionary to store the produced data during the workflow execution
    runtime_data = {}

    previous_activity = None

    # For each step in the workflow
    for step in workflow_steps:

        activity = step.get("activity")

        try:
            provider_tag = step.get("provider")
            memory = step.get("memory")
            strategy = step.get("strategy")
            data_params = step.get("data_params")
            param_in = data_params.get("param_in")
            param_out = data_params.get("param_out")

            # Check if the step is active
            if step.get("active") is False:
                print(f"\n>>> Activity: {activity} is inactive. Skipping...")
                continue

            # Validation of input parameter
            if param_in is None:
                raise ValueError(
                    f"Invalid input parameter: {param_in} for activity: {activity}"
                )

            # if input_files_path is present, the input data will be read from a directory
            input_files_path = data_params.get("input_files_path")
            input_files_list = data_params.get("input_files_list")
            if input_files_path:
                input_files = dfu.list_files(input_files_path, input_files_list)
                runtime_data[param_in] = [{"data": f} for f in input_files]

            # retrieve the runtime data named by 'input_param_name'
            # input_data will be a list of the data needed by the current activity
            input_data = []
            for key, data in runtime_data.items():
                if key == param_in:
                    input_data = [item["data"] for item in data]
                    break

            # Execute the activity
            results = dem.execute_activity(
                execution_tag,
                provider_tag,
                strategy,
                activity,
                previous_activity,
                memory,
                input_data,
                env_properties,
            )

        except Exception as error:
            failure_time_ms = int(time.time() * 1000)
            print(f"\n>>> Workflow {execution_tag} stopped at {activity}: {type(error).__name__}: {error}")
            raise WorkflowExecutionError(
                execution_tag, workflow_start_time_ms, failure_time_ms, activity, runtime_data, error
            ) from error

        # Save the produced data in the dictionary
        runtime_data[param_out] = results
        previous_activity = activity

        print(
            f"\n>>> Activity execution of {activity} | Memory: {memory} | Strategy: {strategy} completed."
        )

    # sleep for 100ms to ensure the minimal interval (after end_time) before retrieving logs from AWS
    time.sleep(0.1)

    workflow_end_time_ms = int(time.time() * 1000)

    print(
        f"\n>>> Workflow {execution_tag} start time is: {workflow_start_time_ms} ms | {du.convert_ms_to_str(workflow_start_time_ms)}"
    )
    print(
        f">>> Workflow {execution_tag} end time is: {workflow_end_time_ms} ms | {du.convert_ms_to_str(workflow_end_time_ms)}"
    )
    print(
        f">>> Workflow {execution_tag} duration: {workflow_end_time_ms - workflow_start_time_ms} ms"
    )

    return (
        execution_tag,
        workflow_start_time_ms,
        workflow_end_time_ms,
        runtime_data
    )
