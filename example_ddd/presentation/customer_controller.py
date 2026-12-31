from ..application.register_customer import RegisterCustomer
from ..domain.order import DomainError


class CustomerController:
    def __init__(self, register_customer: RegisterCustomer) -> None:
        self._register_customer = register_customer

    def create(self, name: str) -> None:
        try:
            self._register_customer.execute(name)
        except DomainError as error:
            print(f"  Rechazado: {error}")
        else:
            print(f"  Creado el cliente {name}")
