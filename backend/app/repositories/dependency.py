from app.models.dependency import Dependency
from app.repositories.base import CRUDRepository


class DependencyRepository(CRUDRepository[Dependency]):
    model = Dependency
