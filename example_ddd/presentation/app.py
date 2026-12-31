from .customer_controller import CustomerController
from .order_controller import OrderController


class App:
    """Raíz del grafo: lo único que se resuelve a mano."""

    def __init__(self, customers: CustomerController, orders: OrderController) -> None:
        self.customers = customers
        self.orders = orders
