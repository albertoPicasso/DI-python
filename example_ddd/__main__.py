from .composition import configure
from .presentation.app import App


def main() -> None:
    app = configure().resolve(App)

    print("Alta de cliente")
    app.customers.create("Ana")

    print("\nPedido válido")
    app.orders.create("Ana", [("Teclado", 1, "45.90"), ("Ratón", 2, "19.50")])

    print("\nPedido vacío")
    app.orders.create("Ana", [])


if __name__ == "__main__":
    main()
