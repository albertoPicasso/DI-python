from ..domain.customer import Customer
from ..domain.customer_repository import CustomerRepository
from .console_log import ConsoleLog
from .session import Session


class InMemoryCustomerRepository(CustomerRepository):
    def __init__(self, session: Session, log: ConsoleLog) -> None:
        self._session = session
        self._log = log

    def save(self, customer: Customer) -> None:
        self._session.add("customers", customer.name, customer)
        self._log.write(f"customer {customer.name} added to session #{self._session.number}")

    def find(self, name: str) -> Customer | None:
        return self._session.find("customers", name)
