import inspect
from threading import RLock
from typing import Any

from .errors import ResolutionError


class Lifetime:
    """The instances cached by a container or a scope, and what it has to close."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.instances: dict[type, Any] = {}
        # Reentrant: building an instance may build others on the same thread.
        self.lock = RLock()
        self.closed = False
        self._closeables: list[Any] = []

    def ensure_open(self) -> None:
        if self.closed:
            raise ResolutionError(f"The {self.name} is closed")

    def track(self, instance: Any) -> None:
        if not callable(getattr(instance, "close", None)):
            return
        with self.lock:
            if not self.closed:
                self._closeables.append(instance)
                return
        # Closed while the instance was being built: nobody else will close it.
        instance.close()
        self.ensure_open()

    def close(self) -> None:
        with self.lock:
            self.closed = True
            closeables, self._closeables = self._closeables, []
            self.instances.clear()

        errors: list[Exception] = []
        # Reverse creation order: dependents close before their dependencies.
        for instance in reversed(closeables):
            try:
                if inspect.iscoroutinefunction(instance.close):
                    raise TypeError(f"async close() is not supported: {type(instance).__name__}")
                instance.close()
            except Exception as error:
                errors.append(error)
        if errors:
            raise ExceptionGroup(f"Errors while closing the {self.name}", errors)
