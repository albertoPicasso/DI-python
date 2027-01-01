import asyncio
import inspect
from collections.abc import Callable
from copy import copy
from types import NoneType, UnionType
from typing import Annotated, Any, NamedTuple, Self, Union, get_args, get_origin

from .checks import check_instance, check_registration, is_async_callable, unwrap_partial
from .errors import RegistrationError, ResolutionError
from .lifetime import Lifetime, Pending
from .registration import For, Lifestyle
from .scanning import Classes
from .scope import Scope

type _Chain = tuple[For[Any], ...]
# Who closes what is being created: a lifetime, or a build that may still fail.
type _Owner = Lifetime | Pending | None
_MISSING = object()


class _Argument(NamedTuple):
    parameter: inspect.Parameter
    dependencies: tuple[For[Any], ...] = ()  # empty when `value` is passed as is
    collection: bool = False
    value: Any = None
    deferred: bool = False  # the constructor gets a function that resolves it


class Container:
    def __init__(self) -> None:
        # The first registration of each service is the default one.
        self._registrations: dict[type, list[For[Any]]] = {}
        self._root = Lifetime("container")
        # Whether building each registration needs await. Filled once its graph is known to be sound.
        self._analysis: dict[For[Any], bool] = {}
        # What each constructor receives: reading signatures is too slow to repeat.
        self._plans: dict[For[Any], list[_Argument]] = {}
        # What each active override has set aside.
        self._overridden: list[tuple[dict, Lifetime, dict, dict]] = []
        self._loop: asyncio.AbstractEventLoop | None = None

    def register(self, *registrations: For[Any] | Classes) -> None:
        self._root.ensure_open()
        if self._overridden:
            raise RegistrationError("Cannot register while an override is active")
        added = self._prepare(registrations, self._registrations)

        updated = {service: list(found) for service, found in self._registrations.items()}
        for registration in added:
            found = updated.setdefault(registration.service, [])
            if registration.name is not None and any(r.name == registration.name for r in found):
                raise RegistrationError(
                    f"{_name(registration.service)} already has a registration "
                    f"named '{registration.name}'"
                )
            found.append(registration)
        self._registrations = updated
        self._analysis, self._plans = {}, {}
        self._own_instances(added)

    def override(self, *registrations: For[Any] | Classes) -> "_Override":
        """Replace registrations inside a `with` or `async with` block. Meant for tests.

        Without a name, every registration of the service is replaced; with a name, only that one.
        Singletons are built again inside the block, so none keeps a replaced dependency.
        Not safe to use while other threads or tasks are using the container.
        """
        return _Override(self, registrations)

    def _start_override(self, registrations: tuple[For[Any] | Classes, ...]) -> None:
        self._root.ensure_open()
        replacements = self._prepare(registrations, {})
        updated = dict(self._registrations)
        for service in dict.fromkeys(r.service for r in replacements):
            if service not in updated:
                raise RegistrationError(f"Cannot override {_name(service)}: it is not registered")
            new = [r for r in replacements if r.service == service]
            if any(r.name is None for r in new):
                updated[service] = new
            else:
                names = {r.name: r for r in new}
                found = [names.pop(r.name, r) for r in updated[service]]
                updated[service] = found + list(names.values())

        self._overridden.append((self._registrations, self._root, self._analysis, self._plans))
        self._registrations, self._root = updated, Lifetime("container")
        self._analysis, self._plans = {}, {}
        try:
            self._own_instances(replacements)
        except BaseException:
            self._end_override()
            raise

    def _end_override(self) -> Lifetime:
        temporary = self._root
        self._registrations, self._root, self._analysis, self._plans = self._overridden.pop()
        return temporary

    def resolve[T](self, service: type[T], name: str | None = None) -> T:
        return self._resolve_in(service, name, None)

    async def resolve_async[T](self, service: type[T], name: str | None = None) -> T:
        """Like `resolve`, awaiting the async factories found on the way."""
        return await self._resolve_async_in(service, name, None)

    def scope(self) -> Scope:
        return Scope(self)

    def close(self) -> None:
        """Close what lives as long as the container. Scopes are closed on their own."""
        self._ensure_not_overridden()
        self._root.close()

    async def aclose(self) -> None:
        """Like `close`, awaiting whatever closes asynchronously."""
        self._ensure_not_overridden()
        await self._root.aclose()

    def _ensure_not_overridden(self) -> None:
        if self._overridden:
            raise RegistrationError("Cannot close while an override is active")

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    def validate(self) -> None:
        """Check every registration without creating any instance."""
        errors: list[str] = []
        checked: set[For[Any]] = set()

        def visit(registration: For[Any], chain: _Chain) -> None:
            if registration in chain:
                errors.append(str(self._cycle_error(registration, chain)))
                return
            if registration in checked:
                return
            try:
                for argument in self._arguments(registration, chain):
                    for dependency in argument.dependencies:
                        visit(dependency, (*chain, registration))
            except ResolutionError as error:
                errors.append(str(error))
            checked.add(registration)

        every = [r for found in self._registrations.values() for r in found]
        for registration in every:
            visit(registration, ())
        if not errors:
            # Only on a sound graph: a function cannot build what needs await.
            for registration in every:
                try:
                    self._needs_await(registration)
                except ResolutionError as error:
                    if str(error) not in errors:
                        errors.append(str(error))
        for registration in every:
            if registration.lifestyle is Lifestyle.SINGLETON:
                if path := self._find_scoped(registration, set()):
                    errors.append(str(self._captive_error(path)))
        if errors:
            raise ResolutionError("Invalid container:\n\n" + "\n\n".join(errors))

    def _prepare(
        self,
        registrations: tuple[For[Any] | Classes, ...],
        existing: dict[type, list[For[Any]]],
    ) -> list[For[Any]]:
        # A scan does not add again what is already registered for the service.
        taken = {
            (r.service, r.implementation)
            for found in (*existing.values(), [r for r in registrations if isinstance(r, For)])
            for r in found
        }
        copies: list[For[Any]] = []
        for registration in registrations:
            if isinstance(registration, For):
                # Copies, so that changing a For afterwards cannot skip the checks.
                copies.append(copy(registration))
                continue
            for scanned in registration.registrations():
                if (key := (scanned.service, scanned.implementation)) not in taken:
                    taken.add(key)
                    copies.append(scanned)
        for registration in copies:
            check_registration(registration)
        return copies

    # An instance belongs to the container from registration, resolved or not.
    def _own_instances(self, registrations: list[For[Any]]) -> None:
        for registration in registrations:
            if registration.has_instance and registration.owned:
                self._track(self._root, registration.provided)

    def _track(self, lifetime: Lifetime | Pending, instance: Any) -> None:
        # A factory may hand out an object that something longer-lived already owns.
        if not self._owned_elsewhere(lifetime, instance):
            lifetime.track(instance)

    async def _track_async(self, lifetime: Lifetime | Pending, instance: Any) -> None:
        if not self._owned_elsewhere(lifetime, instance):
            await lifetime.track_async(instance)

    def _owned_elsewhere(self, lifetime: Lifetime | Pending, instance: Any) -> bool:
        roots = (*(root for _, root, _, _ in self._overridden), self._root)
        return any(root is not lifetime and root.owns(instance) for root in roots)

    def _resolve_in(self, service: type, name: str | None, scope: Lifetime | None) -> Any:
        registration = self._find(service, name, scope)
        if self._needs_await(registration):
            raise ResolutionError(
                f"{_label(registration)} needs await, use resolve_async\n"
                f"  {self._path(self._async_path(registration))}"
            )
        return self._resolve(registration, (), scope, None)

    async def _resolve_async_in(
        self, service: type, name: str | None, scope: Lifetime | None
    ) -> Any:
        registration = self._find(service, name, scope)
        if self._needs_await(registration):
            loop = asyncio.get_running_loop()
            self._loop = self._loop or loop
            if self._loop is not loop:
                raise ResolutionError("The container is already used by another event loop")
        return await self._resolve_async(registration, (), scope, None)

    def _find(self, service: type, name: str | None, scope: Lifetime | None) -> For[Any]:
        self._root.ensure_open()
        if scope is not None:
            scope.ensure_open()
        found = self._registrations.get(service, [])
        if name is not None:
            found = [r for r in found if r.name == name]
        if not found:
            named = f" named '{name}'" if name is not None else ""
            raise ResolutionError(f"No registration for {_name(service)}{named}")
        return found[0]

    # Walks the graph before anything is built: a cycle would deadlock two tasks holding locks.
    def _needs_await(self, registration: For[Any], chain: _Chain = ()) -> bool:
        if registration in chain:
            raise self._cycle_error(registration, chain)
        if (known := self._analysis.get(registration)) is not None:
            return known
        factory = registration.factory
        needed = factory is not None and is_async_callable(factory)
        for argument in self._arguments(registration, chain):
            for dependency in argument.dependencies:
                awaits = self._needs_await(dependency, (*chain, registration))
                if not argument.deferred:
                    needed = awaits or needed
                elif awaits:
                    raise ResolutionError(
                        f"{_label(dependency)} needs await, a Callable cannot build it\n"
                        f"  {self._path((*chain, registration, dependency))}"
                    )
        self._analysis[registration] = needed
        return needed

    # The way from a registration to the async factory that makes it need await.
    def _async_path(self, registration: For[Any]) -> _Chain:
        for argument in self._arguments(registration, ()):
            for dependency in argument.dependencies:
                if not argument.deferred and self._needs_await(dependency):
                    return (registration, *self._async_path(dependency))
        return (registration,)

    # `scope` provides scoped instances; `owner` closes the transients created on the way.
    def _resolve(
        self,
        registration: For[Any],
        chain: _Chain,
        scope: Lifetime | None,
        owner: _Owner,
    ) -> Any:
        if registration in chain:
            raise self._cycle_error(registration, chain)
        if registration.has_instance:
            return registration.provided

        if registration.lifestyle is Lifestyle.TRANSIENT:
            if owner is not None:
                return self._build_transient(registration, chain, scope, owner)
            pending = Pending()
            try:
                instance = self._build_transient(registration, chain, scope, pending)
            except BaseException as error:
                pending.discard(error, self._borrowed(scope), scope)
                raise
            # Resolved straight from the container there is no owner: the caller closes it.
            if scope is not None:
                scope.adopt(pending)
            return instance

        if registration.lifestyle is Lifestyle.SINGLETON:
            # No scope: a singleton must not capture anything that dies before it.
            return self._cached(self._root, registration, chain, None)

        if scope is None:
            raise self._no_scope_error(registration, chain)
        return self._cached(scope, registration, chain, scope)

    def _cached(
        self,
        lifetime: Lifetime,
        registration: For[Any],
        chain: _Chain,
        scope: Lifetime | None,
    ) -> Any:
        # Without the lock: a slow singleton must not delay the ones already built.
        if (built := lifetime.instances.get(registration, _MISSING)) is not _MISSING:
            return built
        with lifetime.lock:
            # close() may have run while this thread was waiting for the lock.
            lifetime.ensure_open()
            if registration not in lifetime.instances:
                pending = Pending()
                try:
                    instance = self._build(registration, chain, scope, pending)
                except BaseException as error:
                    pending.discard(error, self._borrowed(scope), lifetime)
                    raise
                if registration.owned:
                    self._track(pending, instance)
                lifetime.adopt(pending)
                # Published last: readers do not take the lock.
                lifetime.instances[registration] = instance
            return lifetime.instances[registration]

    def _build_transient(
        self,
        registration: For[Any],
        chain: _Chain,
        scope: Lifetime | None,
        owner: Lifetime | Pending,
    ) -> Any:
        instance = self._build(registration, chain, scope, owner)
        if registration.owned:
            self._track(owner, instance)
        return instance

    def _borrowed(self, scope: Lifetime | None) -> tuple[Lifetime, ...]:
        roots = (*(root for _, root, _, _ in self._overridden), self._root)
        return roots if scope is None else (*roots, scope)

    # Same rules as _resolve. Whatever does not need await goes through it, with its thread lock.
    async def _resolve_async(
        self,
        registration: For[Any],
        chain: _Chain,
        scope: Lifetime | None,
        owner: _Owner,
    ) -> Any:
        if not self._needs_await(registration):
            return self._resolve(registration, chain, scope, owner)

        if registration.lifestyle is Lifestyle.TRANSIENT:
            if owner is not None:
                return await self._build_transient_async(registration, chain, scope, owner)
            pending = Pending()
            try:
                instance = await self._build_transient_async(registration, chain, scope, pending)
            except BaseException as error:
                await pending.discard_async(error, self._borrowed(scope))
                raise
            if scope is not None:
                await scope.adopt_async(pending)
            return instance

        if registration.lifestyle is Lifestyle.SINGLETON:
            return await self._cached_async(self._root, registration, chain, None)

        if scope is None:
            raise self._no_scope_error(registration, chain)
        return await self._cached_async(scope, registration, chain, scope)

    async def _cached_async(
        self,
        lifetime: Lifetime,
        registration: For[Any],
        chain: _Chain,
        scope: Lifetime | None,
    ) -> Any:
        if (built := lifetime.instances.get(registration, _MISSING)) is not _MISSING:
            return built
        # If the task building it is cancelled, the next one to get the lock builds it.
        async with lifetime.async_lock(registration):
            lifetime.ensure_open()
            if registration not in lifetime.instances:
                pending = Pending()
                try:
                    instance = await self._build_async(registration, chain, scope, pending)
                except BaseException as error:
                    await pending.discard_async(error, self._borrowed(scope))
                    raise
                if registration.owned:
                    await self._track_async(pending, instance)
                await lifetime.adopt_async(pending)
                lifetime.ensure_open()
                lifetime.instances[registration] = instance
            return lifetime.instances[registration]

    async def _build_transient_async(
        self,
        registration: For[Any],
        chain: _Chain,
        scope: Lifetime | None,
        owner: Lifetime | Pending,
    ) -> Any:
        instance = await self._build_async(registration, chain, scope, owner)
        if registration.owned:
            await self._track_async(owner, instance)
        return instance

    def _build(
        self,
        registration: For[Any],
        chain: _Chain,
        scope: Lifetime | None,
        owner: _Owner,
    ) -> Any:
        path = (*chain, registration)
        arguments = self._arguments(registration, chain)
        resolved = [
            [self._provider(argument.dependencies[0], path, scope)]
            if argument.deferred
            else [self._resolve(d, path, scope, owner) for d in argument.dependencies]
            for argument in arguments
        ]
        instance = self._call(registration, arguments, resolved)
        self._check_result(registration, instance, path)
        return instance

    async def _build_async(
        self,
        registration: For[Any],
        chain: _Chain,
        scope: Lifetime | None,
        owner: _Owner,
    ) -> Any:
        path = (*chain, registration)
        arguments = self._arguments(registration, chain)
        # One after another, so that the closing order is predictable.
        resolved = [
            [self._provider(argument.dependencies[0], path, scope)]
            if argument.deferred
            else [await self._resolve_async(d, path, scope, owner) for d in argument.dependencies]
            for argument in arguments
        ]
        instance = self._call(registration, arguments, resolved)
        if registration.factory is not None and is_async_callable(registration.factory):
            instance = await instance
        self._check_result(registration, instance, path)
        return instance

    # Calling it is like calling resolve where the consumer was built: same scope, or the container.
    def _provider(
        self, registration: For[Any], path: _Chain, scope: Lifetime | None
    ) -> Callable[[], Any]:
        if scope is None and any(link.lifestyle is Lifestyle.SINGLETON for link in path):
            # Fail now rather than on the first call.
            if registration.lifestyle is Lifestyle.SCOPED:
                raise self._captive_error((*path, registration))
            if registration.lifestyle is Lifestyle.TRANSIENT:
                if found := self._find_scoped(registration, set()):
                    raise self._captive_error((*path, *found))
        root = self._root

        def provide() -> Any:
            if self._root is not root:
                raise ResolutionError(
                    f"The function for {_label(registration)} was created outside the current override"
                )
            root.ensure_open()
            if scope is not None:
                scope.ensure_open()
            return self._resolve(registration, (), scope, None)

        return provide

    def _call(
        self,
        registration: For[Any],
        arguments: list[_Argument],
        resolved: list[list[Any]],
    ) -> Any:
        args: list[Any] = []
        kwargs: dict[str, Any] = {}
        pending = dict(registration.arguments)
        for (parameter, dependencies, collection, value, _), found in zip(arguments, resolved):
            pending.pop(parameter.name, None)
            if dependencies:
                value = found if collection else found[0]
            if parameter.kind is parameter.POSITIONAL_ONLY:
                args.append(value)
            else:
                kwargs[parameter.name] = value
        # Left over fixed values are meant for **kwargs.
        kwargs.update(pending)
        return (registration.factory or registration.implementation)(*args, **kwargs)

    def _check_result(self, registration: For[Any], instance: Any, path: _Chain) -> None:
        if registration.factory is None:
            return
        try:
            check_instance(registration.service, instance)
        except RegistrationError as error:
            raise ResolutionError(
                f"Wrong result from factory: {error}\n  {self._path(path)}"
            ) from error

    # Shared by resolve and validate so that both apply the same rules.
    def _arguments(self, registration: For[Any], chain: _Chain) -> list[_Argument]:
        if registration.has_instance:
            return []
        # Taken once: a register() running meanwhile replaces the whole cache.
        plans = self._plans
        if (plan := plans.get(registration)) is not None:
            return plan
        target = registration.factory or registration.implementation
        path = (*chain, registration)
        try:
            signature = inspect.signature(target, eval_str=True)
        except (NameError, AttributeError) as error:
            raise ResolutionError(
                f"Unknown type in {_name(target)}: {error}\n  {self._path(path)}"
            ) from error
        except (ValueError, TypeError) as error:
            raise ResolutionError(
                f"Cannot inspect the constructor of {_name(target)}: {error}\n"
                f"  {self._path(path)}"
            ) from error

        plan = plans[registration] = [
            self._argument(parameter, path)
            for parameter in signature.parameters.values()
            if parameter.kind not in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD)
        ]
        return plan

    def _argument(self, parameter: inspect.Parameter, path: _Chain) -> _Argument:
        registration = path[-1]
        if parameter.name in registration.arguments:
            return _Argument(parameter, value=registration.arguments[parameter.name])

        dependency = _without_metadata(parameter.annotation)
        optional = False
        if get_origin(dependency) in (Union, UnionType):
            options = get_args(dependency)
            others = [option for option in options if option is not NoneType]
            if len(others) == 1 and len(options) == 2:
                dependency, optional = _without_metadata(others[0]), True

        if dependency in self._registrations:
            return _Argument(parameter, (self._registrations[dependency][0],))
        if get_origin(dependency) is Callable:
            if (target := _provided_by(dependency)) in self._registrations:
                return _Argument(parameter, (self._registrations[target][0],), deferred=True)
        if get_origin(dependency) is list and get_args(dependency):
            if found := self._registrations.get(get_args(dependency)[0]):
                return _Argument(parameter, tuple(found), collection=True)
        if parameter.default is not parameter.empty:
            return _Argument(parameter, value=parameter.default)
        if optional:
            return _Argument(parameter, value=None)

        target = registration.factory or registration.implementation
        where = f"parameter '{parameter.name}' of {_name(target)}"
        if dependency is parameter.empty:
            raise ResolutionError(f"Missing type hint on {where}\n  {self._path(path)}")
        raise ResolutionError(
            f"No registration for {_name(dependency)}, required by {where}\n"
            f"  {self._path(path)} → {_name(dependency)}"
        )

    # The path from a singleton to a scoped registration, looking through transients.
    def _find_scoped(self, registration: For[Any], seen: set[For[Any]]) -> _Chain:
        seen.add(registration)
        try:
            arguments = self._arguments(registration, ())
        except ResolutionError:
            return ()  # already reported by validate
        for argument in arguments:
            for dependency in argument.dependencies:
                if dependency in seen:
                    continue
                if dependency.lifestyle is Lifestyle.SCOPED:
                    return (registration, dependency)
                if dependency.lifestyle is Lifestyle.TRANSIENT:
                    if path := self._find_scoped(dependency, seen):
                        return (registration, *path)
        return ()

    def _no_scope_error(self, registration: For[Any], chain: _Chain) -> ResolutionError:
        path = (*chain, registration)
        for index, link in enumerate(chain):
            if link.lifestyle is Lifestyle.SINGLETON:
                return self._captive_error(path[index:])
        return ResolutionError(
            f"{_label(registration)} is scoped, resolve it from a scope\n  {self._path(path)}"
        )

    def _captive_error(self, path: _Chain) -> ResolutionError:
        return ResolutionError(
            f"Singleton {_label(path[0])} cannot depend on scoped {_label(path[-1])}\n"
            f"  {self._path(path)}"
        )

    def _cycle_error(self, registration: For[Any], chain: _Chain) -> ResolutionError:
        cycle = (*chain[chain.index(registration) :], registration)
        return ResolutionError(f"Circular dependency: {self._path(cycle)}")

    def _path(self, registrations: _Chain) -> str:
        return " → ".join(map(_label, registrations))


class _Override:
    def __init__(
        self, container: Container, registrations: tuple[For[Any] | Classes, ...]
    ) -> None:
        self._container = container
        self._registrations = registrations

    def __enter__(self) -> Container:
        self._container._start_override(self._registrations)
        return self._container

    def __exit__(self, *exc_info: object) -> None:
        self._container._end_override().close()

    async def __aenter__(self) -> Container:
        return self.__enter__()

    async def __aexit__(self, *exc_info: object) -> None:
        await self._container._end_override().aclose()


def _label(registration: For[Any]) -> str:
    return _name(registration.factory or registration.implementation)


# X for Callable[[], X], None for any other signature.
def _provided_by(annotation: Any) -> Any:
    match get_args(annotation):
        case ([], result):
            return result
    return None


def _without_metadata(annotation: Any) -> Any:
    return get_args(annotation)[0] if get_origin(annotation) is Annotated else annotation


def _name(value: Any) -> str:
    if arguments := get_args(value):
        return f"{_name(get_origin(value))}[{', '.join(map(_name, arguments))}]"
    value = unwrap_partial(value)
    return getattr(value, "__name__", str(value))
