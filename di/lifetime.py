import inspect
from threading import RLock
from typing import Any

from .errors import ResolutionError


class Lifetime:
    """The instances cached by a container or a scope, and what it has to close."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.instances: dict[Any, Any] = {}
        # Reentrant: building an instance may build others on the same thread.
        self.lock = RLock()
        self.closed = False
        # By identity: an object is closed once however many times it is provided.
        self._closeables: dict[int, Any] = {}

    def ensure_open(self) -> None:
        if self.closed:
            raise ResolutionError(f"The {self.name} is closed")

    def owns(self, instance: Any) -> bool:
        return id(instance) in self._closeables

    def track(self, instance: Any) -> None:
        if not callable(getattr(instance, "close", None)):
            return
        with self.lock:
            if not self.closed:
                self._closeables[id(instance)] = instance
                return
        # Closed while the instance was being built: nobody else will close it.
        instance.close()
        self.ensure_open()

    def close(self) -> None:
        with self.lock:
            self.closed = True
            closeables, self._closeables = list(self._closeables.values()), {}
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
