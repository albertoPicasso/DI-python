from abc import ABC, abstractmethod
from typing import Protocol


class PaymentMethod(ABC):
    @abstractmethod
    def handles(self, kind: str) -> bool: ...


class Auditable(Protocol):
    def audit(self) -> None: ...


class Handler[T](Protocol):
    def handle(self, message: T) -> None: ...


class Unused(ABC):
    pass
