import json
from denethor.core.model import Workflow, WorkflowExecution
from denethor.core.repository import WorkflowExecutionRepository
import denethor.utils.utils as du


class WorkflowExecutionService:
    def __init__(self, workflow_execution_repo: WorkflowExecutionRepository):
        self.workflow_execution_repo = workflow_execution_repo


    def get_or_create(
        self,
        workflow: Workflow,
        execution_tag: str,
        start_time_ms: int,
        end_time_ms: int,
        runtime_data: dict,
        info: str = None,
    ) -> tuple[WorkflowExecution, bool]:
        """Return ``(execution, False)`` for the execution recorded with ``execution_tag``, or ``(new execution, True)``.

        A recorded execution is returned as it is: its times, duration, input list and runtime data are not compared
        with the arguments and not rewritten (the published database has durations recalculated by an adjustment).
        """
        existing = self.workflow_execution_repo.get_by_tag(execution_tag)
        if existing is not None:
            return existing, False

        if runtime_data is None or len(runtime_data) == 0:
            files_list = []
        else:
            files_list = [item["data"] for item in runtime_data.get("input_files")]

        workflow_execution = WorkflowExecution(
            workflow_id=workflow.workflow_id,
            execution_tag=execution_tag,
            start_time=du.convert_ms_to_datetime(start_time_ms),
            end_time=du.convert_ms_to_datetime(end_time_ms),
            duration=(end_time_ms - start_time_ms),
            input_count=len(files_list) if files_list else 0,
            input_list=json.dumps(files_list),
            runtime_data=json.dumps(runtime_data),
            info=info,
        )
        return self.workflow_execution_repo.get_or_create(workflow_execution)
