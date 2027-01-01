from ..domain.customer import Customer
from ..domain.customer_repository import CustomerRepository
from .notifier import Notifier
from .unit_of_work import UnitOfWork


class RegisterCustomer:
    def __init__(
        self, customers: CustomerRepository, unit_of_work: UnitOfWork, notifier: Notifier
    ) -> None:
        self._customers = customers
        self._unit_of_work = unit_of_work
        self._notifier = notifier

    def execute(self, name: str) -> None:
        customer = Customer(name)
        self._customers.save(customer)
        self._unit_of_work.commit()
        self._notifier.notify(customer.name, "Welcome")
