from __future__ import annotations

from typing import TYPE_CHECKING, Self

from .lifetime import Lifetime

if TYPE_CHECKING:
    from .container import Container


class Scope:
    """A unit of work: scoped services are created once inside it."""

    def __init__(self, container: Container) -> None:
        self._container = container
        self._lifetime = Lifetime("scope")

    def resolve[T](self, service: type[T]) -> T:
        return self._container._resolve_in(service, self._lifetime)

    def close(self) -> None:
        self._lifetime.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
