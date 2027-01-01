"""Composition root: the only place that knows every layer."""

from di import Container, For

from .application.notifier import Notifier
from .application.place_order import PlaceOrder
from .application.register_customer import RegisterCustomer
from .application.unit_of_work import UnitOfWork
from .domain.customer_repository import CustomerRepository
from .domain.order_repository import OrderRepository
from .infrastructure.console_log import ConsoleLog
from .infrastructure.console_notifier import ConsoleNotifier
from .infrastructure.database import Database
from .infrastructure.in_memory_customer_repository import InMemoryCustomerRepository
from .infrastructure.in_memory_order_repository import InMemoryOrderRepository
from .infrastructure.session import Session
from .infrastructure.session_unit_of_work import SessionUnitOfWork
from .presentation.customer_controller import CustomerController
from .presentation.order_controller import OrderController


def configure() -> Container:
    container = Container()
    container.register(
        # Singleton: one for the whole application.
        For(Database),
        For(Notifier).implemented_by(ConsoleNotifier),
        # Scoped: one per request, shared by everything in it.
        For(Session).scoped(),
        For(UnitOfWork).implemented_by(SessionUnitOfWork).scoped(),
        For(CustomerRepository).implemented_by(InMemoryCustomerRepository).scoped(),
        For(OrderRepository).implemented_by(InMemoryOrderRepository).scoped(),
        # Transient: a new one every time.
        For(ConsoleLog).transient(),
        For(RegisterCustomer).transient(),
        For(PlaceOrder).transient(),
        For(CustomerController).transient(),
        For(OrderController).transient(),
    )
    return container
