"""Composition root: the only place that knows every layer."""

import sys
from io import TextIOBase

from di import Classes, Container, For

from .application.notifier import Notifier
from .application.place_order import PlaceOrder
from .application.register_customer import RegisterCustomer
from .application.unit_of_work import UnitOfWork
from .domain.customer_repository import CustomerRepository
from .domain.order_repository import OrderRepository
from .domain.payment_method import PaymentMethod
from .infrastructure.console_log import ConsoleLog
from .infrastructure.console_notifier import ConsoleNotifier
from .infrastructure.database import Database, open_database
from .infrastructure.email_notifier import EmailNotifier
from .infrastructure.in_memory_customer_repository import InMemoryCustomerRepository
from .infrastructure.in_memory_order_repository import InMemoryOrderRepository
from .infrastructure.session import Session
from .infrastructure.session_unit_of_work import SessionUnitOfWork
from .infrastructure.settings import Settings
from .presentation.customer_controller import CustomerController
from .presentation.order_controller import OrderController


def configure() -> Container:
    settings = Settings(database_url="memory://shop", email_sender="shop@example.com")

    container = Container()
    container.register(
        # Existing objects. stdout is not ours, so the container must not close it.
        For(Settings).instance(settings),
        For(TextIOBase).instance(sys.stdout).externally_owned(),
        # Every PaymentMethod in the package: adding one is adding a file.
        Classes.from_package(f"{__package__}.infrastructure.payments").based_on(PaymentMethod),
        # Singleton: one for the whole application. The factory reads the settings.
        For(Database).using_factory(open_database),
        # The first Notifier is the default; list[Notifier] receives both.
        For(Notifier).implemented_by(ConsoleNotifier),
        For(Notifier)
        .implemented_by(EmailNotifier)
        .named("email")
        .depends_on(sender=settings.email_sender),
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
