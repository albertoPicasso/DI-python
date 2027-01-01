from __future__ import annotations

from typing import TYPE_CHECKING, Self

from .errors import ResolutionError
from .lifetime import Lifetime

if TYPE_CHECKING:
    from .container import Container


class Scope:
    """A unit of work: scoped services are created once inside it."""

    def __init__(self, container: Container) -> None:
        self._container = container
        self._lifetime = Lifetime("scope")
        # Changes when an override starts or ends.
        self._root = container._root

    def resolve[T](self, service: type[T], name: str | None = None) -> T:
        if self._container._root is not self._root:
            raise ResolutionError("This scope was opened outside the current override, open a new one")
        return self._container._resolve_in(service, name, self._lifetime)

    def close(self) -> None:
        self._lifetime.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
