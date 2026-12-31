from dataclasses import dataclass

from .order import DomainError


@dataclass(frozen=True)
class Customer:
    name: str

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise DomainError("El cliente necesita un nombre")
