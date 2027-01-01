from decimal import Decimal

from ..application.place_order import PlaceOrder, PlaceOrderCommand
from ..domain.order import DomainError


class OrderController:
    def __init__(self, place_order: PlaceOrder) -> None:
        self._place_order = place_order

    def create(
        self, customer: str, lines: list[tuple[str, int, str]], payment: str = "card"
    ) -> None:
        command = PlaceOrderCommand(
            customer,
            tuple((product, quantity, Decimal(price)) for product, quantity, price in lines),
            payment,
        )
        try:
            order_id = self._place_order.execute(command)
        except DomainError as error:
            print(f"  Rejected: {error}")
        else:
            print(f"  Created order {order_id}")
