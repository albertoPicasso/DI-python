import inspect
from collections.abc import Iterator
from contextlib import contextmanager
from copy import copy
from types import NoneType, UnionType
from typing import Annotated, Any, NamedTuple, Self, Union, get_args, get_origin

from .checks import check_instance, check_registration, unwrap_partial
from .errors import RegistrationError, ResolutionError
from .lifetime import Lifetime
from .registration import For, Lifestyle
from .scope import Scope

type _Chain = tuple[For[Any], ...]


class _Argument(NamedTuple):
    parameter: inspect.Parameter
    dependencies: tuple[For[Any], ...] = ()  # empty when `value` is passed as is
    collection: bool = False
    value: Any = None


class Container:
    def __init__(self) -> None:
        # The first registration of each service is the default one.
        self._registrations: dict[type, list[For[Any]]] = {}
        self._root = Lifetime("container")
        # Lifetimes set aside while an override is active.
        self._outer: list[Lifetime] = []

    def register(self, *registrations: For[Any]) -> None:
        self._root.ensure_open()
        if self._outer:
            raise RegistrationError("Cannot register while an override is active")
        added = self._prepare(registrations)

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
        self._own_instances(added)

    @contextmanager
    def override(self, *registrations: For[Any]) -> Iterator[Self]:
        """Replace registrations inside a `with` block. Meant for tests, not thread safe.

        Without a name, every registration of the service is replaced; with a name, only that one.
        Singletons are built again inside the block, so none keeps a replaced dependency.
        """
        self._root.ensure_open()
        replacements = self._prepare(registrations)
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

        previous = self._registrations
        self._outer.append(self._root)
        self._registrations, self._root = updated, Lifetime("container")
        try:
            self._own_instances(replacements)
            yield self
        finally:
            temporary, self._root = self._root, self._outer.pop()
            self._registrations = previous
            temporary.close()

    def resolve[T](self, service: type[T], name: str | None = None) -> T:
        return self._resolve_in(service, name, None)

    def scope(self) -> Scope:
        return Scope(self)

    def close(self) -> None:
        """Close what lives as long as the container. Scopes are closed on their own."""
        if self._outer:
            raise RegistrationError("Cannot close while an override is active")
        self._root.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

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
        for registration in every:
            if registration.lifestyle is Lifestyle.SINGLETON:
                if path := self._find_scoped(registration, set()):
                    errors.append(str(self._captive_error(path)))
        if errors:
            raise ResolutionError("Invalid container:\n\n" + "\n\n".join(errors))

    def _prepare(self, registrations: tuple[For[Any], ...]) -> list[For[Any]]:
        # Copies, so that changing a For afterwards cannot skip the checks.
        copies = [copy(registration) for registration in registrations]
        for registration in copies:
            check_registration(registration)
        return copies

    # An instance belongs to the container from registration, resolved or not.
    def _own_instances(self, registrations: list[For[Any]]) -> None:
        for registration in registrations:
            if registration.has_instance and registration.owned:
                self._track(self._root, registration.provided)

    def _track(self, lifetime: Lifetime, instance: Any) -> None:
        # A factory may hand out an object that something longer-lived already owns.
        for root in (*self._outer, self._root):
            if root is not lifetime and root.owns(instance):
                return
        lifetime.track(instance)

    def _resolve_in(self, service: type, name: str | None, scope: Lifetime | None) -> Any:
        self._root.ensure_open()
        if scope is not None:
            scope.ensure_open()
        found = self._registrations.get(service, [])
        if name is not None:
            found = [r for r in found if r.name == name]
        if not found:
            named = f" named '{name}'" if name is not None else ""
            raise ResolutionError(f"No registration for {_name(service)}{named}")
        return self._resolve(found[0], (), scope, None)

    # `scope` provides scoped instances; `owner` closes the transients created on the way.
    def _resolve(
        self,
        registration: For[Any],
        chain: _Chain,
        scope: Lifetime | None,
        owner: Lifetime | None,
    ) -> Any:
        if registration in chain:
            raise self._cycle_error(registration, chain)
        if registration.has_instance:
            return registration.provided

        if registration.lifestyle is Lifestyle.TRANSIENT:
            # Resolved straight from the container there is no owner: the caller closes it.
            owner = owner or scope
            instance = self._build(registration, chain, scope, owner)
            if owner is not None and registration.owned:
                self._track(owner, instance)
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
        with lifetime.lock:
            # close() may have run while this thread was waiting for the lock.
            lifetime.ensure_open()
            if registration not in lifetime.instances:
                instance = self._build(registration, chain, scope, lifetime)
                lifetime.instances[registration] = instance
                if registration.owned:
                    self._track(lifetime, instance)
            return lifetime.instances[registration]

    def _build(
        self,
        registration: For[Any],
        chain: _Chain,
        scope: Lifetime | None,
        owner: Lifetime | None,
    ) -> Any:
        path = (*chain, registration)
        args: list[Any] = []
        kwargs: dict[str, Any] = {}
        pending = dict(registration.arguments)
        for parameter, dependencies, collection, value in self._arguments(registration, chain):
            pending.pop(parameter.name, None)
            if dependencies:
                resolved = [self._resolve(d, path, scope, owner) for d in dependencies]
                value = resolved if collection else resolved[0]
            if parameter.kind is parameter.POSITIONAL_ONLY:
                args.append(value)
            else:
                kwargs[parameter.name] = value

        # Left over fixed values are meant for **kwargs.
        kwargs.update(pending)

        instance = (registration.factory or registration.implementation)(*args, **kwargs)
        if registration.factory is not None:
            try:
                check_instance(registration.service, instance)
            except RegistrationError as error:
                raise ResolutionError(
                    f"Wrong result from factory: {error}\n  {self._path(path)}"
                ) from error
        return instance

    # Shared by resolve and validate so that both apply the same rules.
    def _arguments(self, registration: For[Any], chain: _Chain) -> list[_Argument]:
        if registration.has_instance:
            return []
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

        return [
            self._argument(parameter, path)
            for parameter in signature.parameters.values()
            if parameter.kind not in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD)
        ]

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


def _label(registration: For[Any]) -> str:
    return _name(registration.factory or registration.implementation)


def _without_metadata(annotation: Any) -> Any:
    return get_args(annotation)[0] if get_origin(annotation) is Annotated else annotation


def _name(value: Any) -> str:
    if arguments := get_args(value):
        return f"{_name(get_origin(value))}[{', '.join(map(_name, arguments))}]"
    value = unwrap_partial(value)
    return getattr(value, "__name__", str(value))
