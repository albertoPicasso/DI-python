from ..domain.customer import Customer
from ..domain.customer_repository import CustomerRepository
from .notifier import Notifier


class RegisterCustomer:
    def __init__(self, customers: CustomerRepository, notifier: Notifier) -> None:
        self._customers = customers
        self._notifier = notifier

    def execute(self, name: str) -> None:
        customer = Customer(name)
        self._customers.save(customer)
        self._notifier.notify(customer.name, "Bienvenido")
