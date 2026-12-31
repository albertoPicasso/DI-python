from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID, uuid4


class DomainError(Exception):
    pass


@dataclass(frozen=True)
class Money:
    """Value object: inmutable y comparado por valor."""

    amount: Decimal

    def __post_init__(self) -> None:
        if self.amount < 0:
            raise DomainError("El importe no puede ser negativo")

    def __add__(self, other: "Money") -> "Money":
        return Money(self.amount + other.amount)

    def times(self, quantity: int) -> "Money":
        return Money(self.amount * quantity)


@dataclass(frozen=True)
class OrderLine:
    product: str
    quantity: int
    price: Money

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise DomainError("La cantidad debe ser mayor que cero")

    @property
    def subtotal(self) -> Money:
        return self.price.times(self.quantity)


class Order:
    """Aggregate root: las líneas solo se tocan a través del pedido."""

    def __init__(self, customer: str) -> None:
        self.id: UUID = uuid4()
        self.customer = customer
        self._lines: list[OrderLine] = []
        self._confirmed = False

    @property
    def lines(self) -> tuple[OrderLine, ...]:
        return tuple(self._lines)

    @property
    def total(self) -> Money:
        return sum((line.subtotal for line in self._lines), Money(Decimal(0)))

    def add_line(self, line: OrderLine) -> None:
        if self._confirmed:
            raise DomainError("Un pedido confirmado no se puede modificar")
        self._lines.append(line)

    def confirm(self) -> None:
        if not self._lines:
            raise DomainError("No se puede confirmar un pedido vacío")
        self._confirmed = True
