import inspect
from threading import RLock
from types import NoneType, UnionType
from typing import Any, NamedTuple, Union, get_args, get_origin

from .checks import check_implementation
from .errors import ResolutionError
from .registration import For, Lifestyle


class _Argument(NamedTuple):
    parameter: inspect.Parameter
    dependency: Any  # None when `value` is passed as is
    value: Any = None


class Container:
    def __init__(self) -> None:
        self._registrations: dict[type, For[Any]] = {}
        self._singletons: dict[type, Any] = {}
        # Reentrant: building a singleton may build others on the same thread.
        self._lock = RLock()

    def register(self, *registrations: For[Any]) -> None:
        for registration in registrations:
            check_implementation(registration.service, registration.implementation)
        for registration in registrations:
            # The first registered implementation wins.
            self._registrations.setdefault(registration.service, registration)

    def resolve[T](self, service: type[T]) -> T:
        if service not in self._registrations:
            raise ResolutionError(f"No registration for {_name(service)}")
        return self._resolve(service, ())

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
        if errors:
            raise ResolutionError("Invalid container:\n\n" + "\n\n".join(errors))

    def _resolve(self, service: type, chain: tuple[type, ...]) -> Any:
        if service in chain:
            raise self._cycle_error(service, chain)

        registration = self._registrations[service]
        if registration.lifestyle is Lifestyle.TRANSIENT:
            return self._build(service, chain)

        with self._lock:
            if service not in self._singletons:
                self._singletons[service] = self._build(service, chain)
            return self._singletons[service]

    def _build(self, service: type, chain: tuple[type, ...]) -> Any:
        args: list[Any] = []
        kwargs: dict[str, Any] = {}
        for parameter, dependency, value in self._arguments(service, chain):
            if dependency is not None:
                value = self._resolve(dependency, (*chain, service))
            if parameter.kind is parameter.POSITIONAL_ONLY:
                args.append(value)
            else:
                kwargs[parameter.name] = value
        return self._registrations[service].implementation(*args, **kwargs)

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

        return [
            self._argument(parameter, path)
            for parameter in signature.parameters.values()
            if parameter.kind not in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD)
        ]

    def _argument(self, parameter: inspect.Parameter, path: tuple[type, ...]) -> _Argument:
        dependency = parameter.annotation
        optional = False
        if get_origin(dependency) in (Union, UnionType):
            options = get_args(dependency)
            others = [option for option in options if option is not NoneType]
            if len(others) == 1 and len(options) == 2:
                dependency, optional = others[0], True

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


def _name(value: Any) -> str:
    if arguments := get_args(value):
        return f"{_name(get_origin(value))}[{', '.join(map(_name, arguments))}]"
    return getattr(value, "__name__", str(value))
