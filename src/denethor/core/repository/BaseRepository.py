from typing import Tuple, Any
from sqlalchemy.orm import Session


class BaseRepository:
    """Access to the rows of one table.

    The methods that write only add the row to the session and flush it (the row gets its id): they never commit.
    The caller decides where a transaction ends, so that the rows of one activation are written together or not
    at all.
    """

    #: Columns that identify a row (its natural key). ``get_or_create`` looks a row up by these columns only, so a
    #: row whose other columns changed after it was written (an adjustment, a description) is still found.
    natural_key: tuple = ()

    def __init__(self, session: Session, model: type):
        self.session = session
        self.model = model

    def get_all(self):
        return self.session.query(self.model).all()

    def get_by_attributes(self, obj: dict):
        return self.session.query(self.model).filter_by(**obj).first()

    def create(self, obj: dict):
        instance = self.model(**obj)
        self.session.add(instance)
        self.session.flush()
        return instance

    def get_or_create(self, obj: dict) -> Tuple[Any, bool]:
        """Return ``(row, False)`` for the row with the natural key of ``obj``, or ``(new row, True)``.

        A row that is found is returned as it is: the other values of ``obj`` are not compared and not written.
        """
        if type(obj) != dict:
            raise ValueError("The argument must be a dictionary")
        if not self.natural_key:
            raise NotImplementedError(f"{type(self).__name__} has no natural key")
        obj.pop('_sa_instance_state', None)
        missing = [column for column in self.natural_key if obj.get(column) is None]
        if missing:
            raise ValueError(f"{self.model.__tablename__}: no value for {', '.join(missing)}")
        instance = self.get_by_attributes({column: obj[column] for column in self.natural_key})
        if instance:
            return instance, False
        return self.create(obj), True

    def update(self, id: int, obj: dict):
        instance = self.get_by_id(id)
        for key, value in obj.items():
            setattr(instance, key, value)
        self.session.flush()
        return instance

    def delete(self, id: int):
        instance = self.get_by_id(id)
        self.session.delete(instance)
        self.session.flush()
