import asyncio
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
        self._async_locks: dict[Any, asyncio.Lock] = {}

    def async_lock(self, key: Any) -> asyncio.Lock:
        return self._async_locks.setdefault(key, asyncio.Lock())

    def ensure_open(self) -> None:
        if self.closed:
            raise ResolutionError(f"The {self.name} is closed")

    def owns(self, instance: Any) -> bool:
        return id(instance) in self._closeables

    def track(self, instance: Any) -> None:
        if self._keep(instance):
            return
        # Closed while the instance was being built: nobody else will close it.
        _close(instance)
        self.ensure_open()

    async def track_async(self, instance: Any) -> None:
        if self._keep(instance):
            return
        await _aclose(instance)
        self.ensure_open()

    # False when the instance has to be closed right away.
    def _keep(self, instance: Any) -> bool:
        if not any(callable(getattr(instance, name, None)) for name in ("close", "aclose")):
            return True
        with self.lock:
            if self.closed:
                return False
            self._closeables[id(instance)] = instance
            return True

    def close(self) -> None:
        with self.lock:
            # Checked before closing anything, so that aclose() can still close it all.
            if pending := [type(i).__name__ for i in self._closeables.values() if _needs_await(i)]:
                raise TypeError(
                    f"The {self.name} has async resources ({', '.join(pending)}), use aclose()"
                )
            closeables = self._take()

        errors: list[Exception] = []
        # Reverse creation order: dependents close before their dependencies.
        for instance in reversed(closeables):
            try:
                _close(instance)
            except Exception as error:
                errors.append(error)
        self._raise(errors)

    async def aclose(self) -> None:
        with self.lock:
            closeables = self._take()

        errors: list[Exception] = []
        cancelled: asyncio.CancelledError | None = None
        for instance in reversed(closeables):
            try:
                await _aclose(instance)
            except asyncio.CancelledError as error:
                # Keep closing the rest, then let the cancellation through.
                cancelled = error
            except Exception as error:
                errors.append(error)
        if cancelled is not None:
            raise cancelled
        self._raise(errors)

    def _take(self) -> list[Any]:
        self.closed = True
        closeables, self._closeables = list(self._closeables.values()), {}
        self.instances.clear()
        return closeables

    def _raise(self, errors: list[Exception]) -> None:
        if errors:
            raise ExceptionGroup(f"Errors while closing the {self.name}", errors)


def _needs_await(instance: Any) -> bool:
    close = getattr(instance, "close", None)
    return not callable(close) or inspect.iscoroutinefunction(close)


def _close(instance: Any) -> None:
    if _needs_await(instance):
        raise TypeError(f"Cannot be closed without await: {type(instance).__name__}")
    instance.close()


async def _aclose(instance: Any) -> None:
    close = getattr(instance, "close", None)
    if not inspect.iscoroutinefunction(close):
        # aclose() wins over a plain close(), which some clients keep only for sync use.
        close = getattr(instance, "aclose", None) or close
    result = close()
    if inspect.isawaitable(result):
        await result
