from enum import Enum, auto
from typing import Self


class Lifestyle(Enum):
    SINGLETON = auto()
    TRANSIENT = auto()
    SCOPED = auto()


class For[T]:
    """A service registration. Without `implemented_by`, it implements itself."""

    def __init__(self, service: type[T]) -> None:
        self.service = service
        self.implementation: type[T] = service
        self.lifestyle = Lifestyle.SINGLETON

    def implemented_by(self, implementation: type[T]) -> Self:
        self.implementation = implementation
        return self

    def singleton(self) -> Self:
        self.lifestyle = Lifestyle.SINGLETON
        return self

    def transient(self) -> Self:
        self.lifestyle = Lifestyle.TRANSIENT
        return self

    def scoped(self) -> Self:
        self.lifestyle = Lifestyle.SCOPED
        return self
