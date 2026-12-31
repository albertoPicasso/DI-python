from abc import ABC, abstractmethod
from uuid import UUID

from .order import Order


class OrderRepository(ABC):
    @abstractmethod
    def save(self, order: Order) -> None: ...

    @abstractmethod
    def find(self, order_id: UUID) -> Order | None: ...
