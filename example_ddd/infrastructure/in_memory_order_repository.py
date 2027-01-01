from uuid import UUID

from ..domain.order import Order
from ..domain.order_repository import OrderRepository
from .console_log import ConsoleLog
from .session import Session


class InMemoryOrderRepository(OrderRepository):
    def __init__(self, session: Session, log: ConsoleLog) -> None:
        self._session = session
        self._log = log

    def save(self, order: Order) -> None:
        self._session.add("orders", order.id, order)
        self._log.write(f"order added to session #{self._session.number}")

    def find(self, order_id: UUID) -> Order | None:
        return self._session.find("orders", order_id)
