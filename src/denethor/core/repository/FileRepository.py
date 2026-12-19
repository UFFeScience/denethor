from sqlalchemy.orm import Session
from denethor.core.repository.BaseRepository import BaseRepository
from denethor.core.model.File import File

class FileRepository(BaseRepository):
    natural_key = ('file_name', 'file_bucket', 'file_path')

    def __init__(self, session: Session):
        super().__init__(session=session, model=File)
    
    def get_by_id(self, id: int):
        return self.session.query(self.model).filter_by(file_id=id).first()
    
    def get_or_create(self, obj: File):
        if type(obj) != File:
            raise ValueError("The argument must be a File object")
        obj_dict = obj.__dict__.copy()
        obj_dict.pop('execution_file', None)
        return super().get_or_create(obj_dict)