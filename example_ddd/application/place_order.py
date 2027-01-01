from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from ..domain.customer_repository import CustomerRepository
from ..domain.order import DomainError, Money, Order, OrderLine
from ..domain.order_repository import OrderRepository
from .notifier import Notifier
from .unit_of_work import UnitOfWork


@dataclass(frozen=True)
class PlaceOrderCommand:
    customer: str
    lines: tuple[tuple[str, int, Decimal], ...]  # product, quantity, price


class PlaceOrder:
    def __init__(
        self,
        customers: CustomerRepository,
        orders: OrderRepository,
        unit_of_work: UnitOfWork,
        notifiers: list[Notifier],
    ) -> None:
        self._customers = customers
        self._orders = orders
        self._unit_of_work = unit_of_work
        self._notifiers = notifiers

    def execute(self, command: PlaceOrderCommand) -> UUID:
        if self._customers.find(command.customer) is None:
            raise DomainError(f"Unknown customer: {command.customer}")

        order = Order(command.customer)
        for product, quantity, price in command.lines:
            order.add_line(OrderLine(product, quantity, Money(price)))
        order.confirm()

        self._orders.save(order)
        self._unit_of_work.commit()
        for notifier in self._notifiers:
            notifier.notify(order.customer, f"Order confirmed: {order.total.amount} EUR")
        return order.id
