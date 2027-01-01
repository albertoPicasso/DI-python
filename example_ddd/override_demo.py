"""How a test replaces an implementation without touching the application."""

from di import Container, For

from .application.notifier import Notifier
from .presentation.customer_controller import CustomerController
from .presentation.order_controller import OrderController


class RecordingNotifier:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def notify(self, recipient: str, message: str) -> None:
        self.sent.append(f"{recipient}: {message}")


def show_override(container: Container) -> None:
    # Replaces every Notifier. Singletons are rebuilt, so the database starts empty.
    with container.override(For(Notifier).implemented_by(RecordingNotifier)):
        with container.scope() as request:
            request.resolve(CustomerController).create("Bob")
        with container.scope() as request:
            request.resolve(OrderController).create("Bob", [("Screen", 1, "120.00")])
        print(f"  recorded instead of sent: {container.resolve(Notifier).sent}")
