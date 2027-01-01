from abc import ABC, abstractmethod

from .order import Money


class PaymentMethod(ABC):
    """Each implementation says which kind of payment it handles."""

    @abstractmethod
    def handles(self, kind: str) -> bool: ...

    @abstractmethod
    def pay(self, amount: Money) -> None: ...
