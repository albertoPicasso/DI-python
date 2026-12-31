import inspect
from threading import RLock
from types import NoneType, UnionType
from typing import Any, Union, get_args, get_origin

from .errors import ResolutionError
from .registration import For, Lifestyle


class Container:
    def __init__(self) -> None:
        self._registrations: dict[type, For[Any]] = {}
        self._singletons: dict[type, Any] = {}
        # Reentrant: building a singleton may build others on the same thread.
        self._lock = RLock()

    def register(self, *registrations: For[Any]) -> None:
        for registration in registrations:
            # The first registered implementation wins.
            self._registrations.setdefault(registration.service, registration)

    def resolve[T](self, service: type[T]) -> T:
        registration = self._registrations.get(service)
        if registration is None:
            raise ResolutionError(f"No registration for {_name(service)}")

        if registration.lifestyle is Lifestyle.TRANSIENT:
            return self._build(registration.implementation)

        with self._lock:
            if service not in self._singletons:
                self._singletons[service] = self._build(registration.implementation)
            return self._singletons[service]

    def _build(self, implementation: type) -> Any:
        try:
            signature = inspect.signature(implementation, eval_str=True)
        except NameError as error:
            raise ResolutionError(
                f"Unknown type in {_name(implementation)}: {error}"
            ) from error

        args: list[Any] = []
        kwargs: dict[str, Any] = {}
        for parameter in signature.parameters.values():
            if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
                continue
            value = self._argument(implementation, parameter)
            if parameter.kind is parameter.POSITIONAL_ONLY:
                args.append(value)
            else:
                kwargs[parameter.name] = value
        return implementation(*args, **kwargs)

    def _argument(self, implementation: type, parameter: inspect.Parameter) -> Any:
        dependency = parameter.annotation
        optional = False
        if get_origin(dependency) in (Union, UnionType):
            options = get_args(dependency)
            others = [option for option in options if option is not NoneType]
            if len(others) == 1 and len(options) == 2:
                dependency, optional = others[0], True

        if dependency in self._registrations:
            return self.resolve(dependency)
        if parameter.default is not parameter.empty:
            return parameter.default
        if optional:
            return None

        where = f"parameter '{parameter.name}' of {_name(implementation)}"
        if dependency is parameter.empty:
            raise ResolutionError(f"Missing type hint on {where}")
        raise ResolutionError(f"No registration for {_name(dependency)}, required by {where}")


def _name(value: Any) -> str:
    return getattr(value, "__name__", str(value))
