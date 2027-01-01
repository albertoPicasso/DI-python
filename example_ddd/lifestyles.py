"""Shows which instances are shared, and what happens with a wrong registration."""

from di import Container, For, ResolutionError

from .domain.customer_repository import CustomerRepository
from .infrastructure.console_log import ConsoleLog
from .infrastructure.database import Database
from .infrastructure.in_memory_customer_repository import InMemoryCustomerRepository
from .infrastructure.session import Session


def show_lifestyles(container: Container) -> None:
    with container.scope() as first, container.scope() as second:
        for service in (Database, Session, ConsoleLog):
            instance = first.resolve(service)
            print(
                f"  {service.__name__:<11}"
                f" same scope: {instance is first.resolve(service)!s:<6}"
                f" other scope: {instance is second.resolve(service)}"
            )


def show_captive_dependency() -> None:
    container = Container()
    container.register(
        For(Database).depends_on(url="memory://demo"),
        For(Session).scoped(),
        For(ConsoleLog).transient(),
        # Wrong on purpose: a singleton would keep the first session forever.
        For(CustomerRepository).implemented_by(InMemoryCustomerRepository),
    )
    try:
        container.validate()
    except ResolutionError as error:
        print(error)
