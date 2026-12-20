from sqlalchemy import func, select
from sqlalchemy.orm import Session
from denethor.core.repository.BaseRepository import BaseRepository
from denethor.core.model.ExecutionFile import ExecutionFile
from denethor.core.model.ServiceExecution import ServiceExecution

class ServiceExecutionRepository(BaseRepository):
    natural_key = ('we_id', 'request_id')

    def __init__(self, session: Session):
        super().__init__(session=session, model=ServiceExecution)
    
    def get_by_id(self, id: int):
        return self.session.query(self.model).filter_by(se_id=id).first()

    def request_ids_of_execution(self, we_id: int) -> set:
        """Request ids of the activations already recorded for a workflow execution."""
        rows = self.session.query(self.model.request_id).filter_by(we_id=we_id).all()
        return {row.request_id for row in rows}

    def transfer_count_mismatches(self, we_id: int, request_ids) -> int:
        """Activations of the workflow execution, among ``request_ids``, whose consumed_files_count +
        produced_files_count differs from their rows of execution_file: an activation recorded in part (by an
        import of an earlier release that stopped), or with duplicated rows. Activations without the counts are
        not counted."""
        if not request_ids:
            return 0
        transfers = (
            select(func.count()).select_from(ExecutionFile).where(ExecutionFile.se_id == self.model.se_id)
        ).scalar_subquery()
        return (
            self.session.query(func.count())
            .select_from(self.model)
            .filter(
                self.model.we_id == we_id,
                self.model.request_id.in_(list(request_ids)),
                self.model.consumed_files_count + self.model.produced_files_count != transfers,
            )
            .scalar()
        )
    
    def get_or_create(self, obj: ServiceExecution):
        if type(obj) != ServiceExecution:
            raise ValueError("The argument must be a ServiceExecution object")
        if obj.activity:
            obj.activity_id = obj.activity.activity_id
        if obj.provider_conf:
            obj.provider_conf_id = obj.provider_conf.conf_id
        if obj.workflow_execution:
            obj.we_id = obj.workflow_execution.we_id
        obj_dict = obj.__dict__.copy()
        obj_dict.pop('execution_files', None)
        obj_dict.pop('execution_statistics', None)
        obj_dict.pop('activity', None)
        obj_dict.pop('provider_conf', None)
        obj_dict.pop('workflow_execution', None)
        return super().get_or_create(obj_dict)