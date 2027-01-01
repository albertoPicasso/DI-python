import inspect
from copy import copy
from types import NoneType, UnionType
from typing import Annotated, Any, NamedTuple, Self, Union, get_args, get_origin

from .checks import check_implementation
from .errors import ResolutionError
from .lifetime import Lifetime
from .registration import For, Lifestyle
from .scope import Scope


class _Argument(NamedTuple):
    parameter: inspect.Parameter
    dependency: Any  # None when `value` is passed as is
    value: Any = None


class Container:
    def __init__(self) -> None:
        self._registrations: dict[type, For[Any]] = {}
        self._root = Lifetime("container")

    def register(self, *registrations: For[Any]) -> None:
        # Copies, so that changing a For afterwards cannot skip the checks.
        registrations = tuple(copy(registration) for registration in registrations)
        for registration in registrations:
            check_implementation(registration.service, registration.implementation)
        for registration in registrations:
            # The first registered implementation wins.
            self._registrations.setdefault(registration.service, registration)

    def resolve[T](self, service: type[T]) -> T:
        return self._resolve_in(service, None)

    def scope(self) -> Scope:
        return Scope(self)

    def close(self) -> None:
        """Close what lives as long as the container. Scopes are closed on their own."""
        self._root.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def validate(self) -> None:
        """Check every registration without creating any instance."""
        errors: list[str] = []
        checked: set[type] = set()

        def visit(service: type, chain: tuple[type, ...]) -> None:
            if service in chain:
                errors.append(str(self._cycle_error(service, chain)))
                return
            if service in checked:
                return
            try:
                for argument in self._arguments(service, chain):
                    if argument.dependency is not None:
                        visit(argument.dependency, (*chain, service))
            except ResolutionError as error:
                errors.append(str(error))
            checked.add(service)

        for service in self._registrations:
            visit(service, ())
        for service, registration in self._registrations.items():
            if registration.lifestyle is Lifestyle.SINGLETON:
                if path := self._find_scoped(service, set()):
                    errors.append(str(self._captive_error(path)))
        if errors:
            raise ResolutionError("Invalid container:\n\n" + "\n\n".join(errors))

    def _resolve_in(self, service: type, scope: Lifetime | None) -> Any:
        self._root.ensure_open()
        if scope is not None:
            scope.ensure_open()
        if service not in self._registrations:
            raise ResolutionError(f"No registration for {_name(service)}")
        return self._resolve(service, (), scope, None)

    # `scope` provides scoped instances; `owner` closes the transients created on the way.
    def _resolve(
        self,
        service: type,
        chain: tuple[type, ...],
        scope: Lifetime | None,
        owner: Lifetime | None,
    ) -> Any:
        if service in chain:
            raise self._cycle_error(service, chain)

        lifestyle = self._registrations[service].lifestyle
        if lifestyle is Lifestyle.TRANSIENT:
            # Resolved straight from the container there is no owner: the caller closes it.
            owner = owner or scope
            instance = self._build(service, chain, scope, owner)
            if owner is not None:
                owner.track(instance)
            return instance

        if lifestyle is Lifestyle.SINGLETON:
            # No scope: a singleton must not capture anything that dies before it.
            return self._cached(self._root, service, chain, None)

        if scope is None:
            raise self._no_scope_error(service, chain)
        return self._cached(scope, service, chain, scope)

    def _cached(
        self,
        lifetime: Lifetime,
        service: type,
        chain: tuple[type, ...],
        scope: Lifetime | None,
    ) -> Any:
        with lifetime.lock:
            # close() may have run while this thread was waiting for the lock.
            lifetime.ensure_open()
            if service not in lifetime.instances:
                instance = self._build(service, chain, scope, lifetime)
                lifetime.instances[service] = instance
                lifetime.track(instance)
            return lifetime.instances[service]

    def _build(
        self,
        service: type,
        chain: tuple[type, ...],
        scope: Lifetime | None,
        owner: Lifetime | None,
    ) -> Any:
        args: list[Any] = []
        kwargs: dict[str, Any] = {}
        for parameter, dependency, value in self._arguments(service, chain):
            if dependency is not None:
                value = self._resolve(dependency, (*chain, service), scope, owner)
            if parameter.kind is parameter.POSITIONAL_ONLY:
                args.append(value)
            else:
                kwargs[parameter.name] = value
        return self._registrations[service].implementation(*args, **kwargs)

    # The path from a singleton to a scoped service, looking through transients.
    def _find_scoped(self, service: type, seen: set[type]) -> tuple[type, ...]:
        seen.add(service)
        try:
            arguments = self._arguments(service, ())
        except ResolutionError:
            return ()  # already reported by validate
        for argument in arguments:
            dependency = argument.dependency
            if dependency is None or dependency in seen:
                continue
            lifestyle = self._registrations[dependency].lifestyle
            if lifestyle is Lifestyle.SCOPED:
                return (service, dependency)
            if lifestyle is Lifestyle.TRANSIENT:
                if path := self._find_scoped(dependency, seen):
                    return (service, *path)
        return ()

    def _no_scope_error(self, service: type, chain: tuple[type, ...]) -> ResolutionError:
        path = (*chain, service)
        for index, link in enumerate(chain):
            if self._registrations[link].lifestyle is Lifestyle.SINGLETON:
                return self._captive_error(path[index:])
        name = _name(self._registrations[service].implementation)
        return ResolutionError(f"{name} is scoped, resolve it from a scope\n  {self._path(path)}")

    def _captive_error(self, path: tuple[type, ...]) -> ResolutionError:
        singleton = _name(self._registrations[path[0]].implementation)
        scoped = _name(self._registrations[path[-1]].implementation)
        return ResolutionError(
            f"Singleton {singleton} cannot depend on scoped {scoped}\n  {self._path(path)}"
        )

    # Shared by resolve and validate so that both apply the same rules.
    def _arguments(self, service: type, chain: tuple[type, ...]) -> list[_Argument]:
        implementation = self._registrations[service].implementation
        path = (*chain, service)
        try:
            signature = inspect.signature(implementation, eval_str=True)
        except (NameError, AttributeError) as error:
            raise ResolutionError(
                f"Unknown type in {_name(implementation)}: {error}\n  {self._path(path)}"
            ) from error
        except (ValueError, TypeError) as error:
            raise ResolutionError(
                f"Cannot inspect the constructor of {_name(implementation)}: {error}\n"
                f"  {self._path(path)}"
            ) from error

        return [
            self._argument(parameter, path)
            for parameter in signature.parameters.values()
            if parameter.kind not in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD)
        ]

    def _argument(self, parameter: inspect.Parameter, path: tuple[type, ...]) -> _Argument:
        dependency = _without_metadata(parameter.annotation)
        optional = False
        if get_origin(dependency) in (Union, UnionType):
            options = get_args(dependency)
            others = [option for option in options if option is not NoneType]
            if len(others) == 1 and len(options) == 2:
                dependency, optional = _without_metadata(others[0]), True

        if dependency in self._registrations:
            return _Argument(parameter, dependency)
        if parameter.default is not parameter.empty:
            return _Argument(parameter, None, parameter.default)
        if optional:
            return _Argument(parameter, None, None)

        implementation = self._registrations[path[-1]].implementation
        where = f"parameter '{parameter.name}' of {_name(implementation)}"
        if dependency is parameter.empty:
            raise ResolutionError(f"Missing type hint on {where}\n  {self._path(path)}")
        raise ResolutionError(
            f"No registration for {_name(dependency)}, required by {where}\n"
            f"  {self._path(path)} → {_name(dependency)}"
        )

    def _cycle_error(self, service: type, chain: tuple[type, ...]) -> ResolutionError:
        cycle = (*chain[chain.index(service) :], service)
        return ResolutionError(f"Circular dependency: {self._path(cycle)}")

    def _path(self, services: tuple[type, ...]) -> str:
        return " → ".join(_name(self._registrations[s].implementation) for s in services)


def _without_metadata(annotation: Any) -> Any:
    return get_args(annotation)[0] if get_origin(annotation) is Annotated else annotation


def _name(value: Any) -> str:
    if arguments := get_args(value):
        return f"{_name(get_origin(value))}[{', '.join(map(_name, arguments))}]"
    return getattr(value, "__name__", str(value))
