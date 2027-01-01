from collections.abc import Awaitable, Callable
from enum import Enum, auto
from typing import Any, Self


class Lifestyle(Enum):
    SINGLETON = auto()
    TRANSIENT = auto()
    SCOPED = auto()


class For[T]:
    """A service registration. Without a source, the service implements itself."""

    def __init__(self, service: type[T]) -> None:
        self.service = service
        self.implementation: type[T] = service
        self.factory: Callable[..., T | Awaitable[T]] | None = None
        self.provided: T | None = None
        self.has_instance = False
        self.arguments: dict[str, Any] = {}
        self.name: str | None = None
        self.owned = True
        self.lifestyle = Lifestyle.SINGLETON

    def implemented_by(self, implementation: type[T]) -> Self:
        self.implementation = implementation
        return self

    def using_factory(self, factory: Callable[..., T | Awaitable[T]]) -> Self:
        self.factory = factory
        return self

    def instance(self, instance: T) -> Self:
        self.provided = instance
        self.has_instance = True
        return self

    def depends_on(self, **arguments: Any) -> Self:
        self.arguments = {**self.arguments, **arguments}
        return self

    def named(self, name: str) -> Self:
        self.name = name
        return self

    def externally_owned(self) -> Self:
        """The container will not close what this registration provides."""
        self.owned = False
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
