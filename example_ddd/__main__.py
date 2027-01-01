import asyncio

from .application.notifier import Notifier
from .async_demo import show_async
from .composition import configure
from .lifestyles import show_captive_dependency, show_lifestyles
from .override_demo import show_override
from .presentation.customer_controller import CustomerController
from .presentation.order_controller import OrderController


def main() -> None:
    # Leaving the block closes the singletons.
    with configure() as container:
        container.validate()

        # Each scope stands for a request; leaving it closes its session.
        print("Request 1: register a customer")
        with container.scope() as request:
            request.resolve(CustomerController).create("Ana")

        print("\nRequest 2: place an order")
        with container.scope() as request:
            request.resolve(OrderController).create(
                "Ana", [("Keyboard", 1, "45.90"), ("Mouse", 2, "19.50")]
            )

        print("\nEach order picks its payment method")
        for payment in ("paypal", "bizum", "cash"):
            with container.scope() as request:
                request.resolve(OrderController).create("Ana", [("Cable", 1, "9.90")], payment)

        print("\nRequest 3: empty order")
        with container.scope() as request:
            request.resolve(OrderController).create("Ana", [])

        print("\nOne implementation by name")
        container.resolve(Notifier, "email").notify("Ana", "Your order is on its way")

        print("\nTesting with override")
        show_override(container)

        print("\nAn async resource shared by two tasks")
        asyncio.run(show_async())

        print("\nWhich instances are shared?")
        show_lifestyles(container)

        print("\nA singleton that depends on a scoped service")
        show_captive_dependency()
        print()


if __name__ == "__main__":
    main()
