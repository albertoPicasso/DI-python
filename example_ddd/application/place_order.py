from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from ..domain.order import Money, Order, OrderLine
from ..domain.order_repository import OrderRepository
from .notifier import Notifier


@dataclass(frozen=True)
class PlaceOrderCommand:
    customer: str
    lines: tuple[tuple[str, int, Decimal], ...]  # producto, cantidad, precio


class PlaceOrder:
    def __init__(self, orders: OrderRepository, notifier: Notifier) -> None:
        self._orders = orders
        self._notifier = notifier

    def execute(self, command: PlaceOrderCommand) -> UUID:
        order = Order(command.customer)
        for product, quantity, price in command.lines:
            order.add_line(OrderLine(product, quantity, Money(price)))
        order.confirm()

        self._orders.save(order)
        self._notifier.notify(order.customer, f"Pedido confirmado: {order.total.amount} EUR")
        return order.id
