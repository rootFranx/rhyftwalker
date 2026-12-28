from app.models.operation import Operation
from app.repositories.base import CRUDRepository


class OperationRepository(CRUDRepository[Operation]):
    model = Operation
