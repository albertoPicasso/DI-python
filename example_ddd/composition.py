"""Composition root: el único sitio que conoce todas las capas."""

from di import Container, For

from .application.notifier import Notifier
from .application.place_order import PlaceOrder
from .application.register_customer import RegisterCustomer
from .domain.customer_repository import CustomerRepository
from .domain.order_repository import OrderRepository
from .infrastructure.console_notifier import ConsoleNotifier
from .infrastructure.in_memory_customer_repository import InMemoryCustomerRepository
from .infrastructure.in_memory_order_repository import InMemoryOrderRepository
from .presentation.app import App
from .presentation.customer_controller import CustomerController
from .presentation.order_controller import OrderController


def configure() -> Container:
    container = Container()
    container.register(
        # Singleton: los datos viven en la memoria de estas instancias.
        For(CustomerRepository).implemented_by(InMemoryCustomerRepository),
        For(OrderRepository).implemented_by(InMemoryOrderRepository),
        For(Notifier).implemented_by(ConsoleNotifier),
        For(RegisterCustomer).transient(),
        For(PlaceOrder).transient(),
        For(CustomerController).transient(),
        For(OrderController).transient(),
        For(App),
    )
    return container
