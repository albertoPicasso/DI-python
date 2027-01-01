from abc import ABC, abstractmethod

from .customer import Customer


class CustomerRepository(ABC):
    @abstractmethod
    def save(self, customer: Customer) -> None: ...

    @abstractmethod
    def find(self, name: str) -> Customer | None: ...
