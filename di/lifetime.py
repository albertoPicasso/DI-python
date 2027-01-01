import asyncio
import inspect
from threading import RLock
from typing import Any

from .errors import ResolutionError


class Pending:
    """What a build in progress has created, to be closed if it fails."""

    def __init__(self) -> None:
        self.closeables: dict[int, Any] = {}

    def owns(self, instance: Any) -> bool:
        return id(instance) in self.closeables

    def track(self, instance: Any) -> None:
        if _is_closeable(instance):
            self.closeables[id(instance)] = instance

    async def track_async(self, instance: Any) -> None:
        self.track(instance)

    # `keep` are the lifetimes whose instances the failed build only borrowed.
    def discard(
        self, error: BaseException, keep: tuple["Lifetime", ...], heir: "Lifetime | None"
    ) -> None:
        for instance in reversed(self.closeables.values()):
            if any(lifetime.owns(instance) for lifetime in keep):
                continue
            try:
                # Without await it cannot be closed here: leave it for aclose().
                if not _needs_await(instance):
                    instance.close()
                elif heir is not None:
                    heir.track(instance)
            # The build error must be the one that propagates.
            except Exception as failure:
                error.add_note(f"Closing {type(instance).__name__} also failed: {failure!r}")

    async def discard_async(self, error: BaseException, keep: tuple["Lifetime", ...]) -> None:
        for instance in reversed(self.closeables.values()):
            if any(lifetime.owns(instance) for lifetime in keep):
                continue
            try:
                await _aclose(instance)
            except (Exception, asyncio.CancelledError) as failure:
                error.add_note(f"Closing {type(instance).__name__} also failed: {failure!r}")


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

    def adopt(self, pending: Pending) -> None:
        for instance in pending.closeables.values():
            if not self._keep(instance):
                _close(instance)
        if pending.closeables:
            self.ensure_open()

    async def adopt_async(self, pending: Pending) -> None:
        for instance in pending.closeables.values():
            if not self._keep(instance):
                await _aclose(instance)
        if pending.closeables:
            self.ensure_open()

    # False when the instance has to be closed right away.
    def _keep(self, instance: Any) -> bool:
        if not _is_closeable(instance):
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


def _is_closeable(instance: Any) -> bool:
    return any(callable(getattr(instance, name, None)) for name in ("close", "aclose"))


def _needs_await(instance: Any) -> bool:
    close = getattr(instance, "close", None)
    return not callable(close) or inspect.iscoroutinefunction(close)


def _close(instance: Any) -> None:
    if _needs_await(instance):
        raise TypeError(f"Cannot be closed without await: {type(instance).__name__}")
    instance.close()


async def _aclose(instance: Any) -> None:
    close: Any = getattr(instance, "close", None)
    if not inspect.iscoroutinefunction(close):
        # aclose() wins over a plain close(), which some clients keep only for sync use.
        close = getattr(instance, "aclose", None) or close
    result = close()
    if inspect.isawaitable(result):
        await result
