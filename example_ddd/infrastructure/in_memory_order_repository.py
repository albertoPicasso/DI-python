from uuid import UUID

from ..domain.order import Order
from ..domain.order_repository import OrderRepository


class InMemoryOrderRepository(OrderRepository):
    def __init__(self) -> None:
        self._orders: dict[UUID, Order] = {}

    def save(self, order: Order) -> None:
        self._orders[order.id] = order

    def find(self, order_id: UUID) -> Order | None:
        return self._orders.get(order_id)
