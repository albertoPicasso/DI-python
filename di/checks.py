import inspect
import sys
from collections.abc import Awaitable, Coroutine
from functools import partial
from typing import Any, get_origin

from .errors import RegistrationError
from .registration import For, Lifestyle


def check_registration(registration: For[Any]) -> None:
    service, implementation = registration.service, registration.implementation
    sources = [
        implementation is not service,
        registration.factory is not None,
        registration.has_instance,
    ]
    label = getattr(service, "__name__", str(service))
    if sum(sources) > 1:
        raise RegistrationError(
            f"{label}: use only one of implemented_by, using_factory or instance"
        )

    if registration.has_instance:
        if registration.lifestyle is not Lifestyle.SINGLETON:
            raise RegistrationError(f"{label}: an instance can only be a singleton")
        if registration.arguments:
            raise RegistrationError(f"{label}: an instance takes no arguments")
        check_instance(service, registration.provided)
        return

    if (factory := registration.factory) is not None:
        if not callable(factory):
            raise RegistrationError(f"{label}: the factory is not callable")
        if _is_async_callable(factory):
            raise RegistrationError(f"{label}: async factories are not supported")
    else:
        check_implementation(service, implementation)
    if registration.arguments:
        _check_arguments(registration.factory or implementation, registration.arguments)


def unwrap_partial(target: Any) -> Any:
    while isinstance(target, partial):
        target = target.func
    return target


def _is_async_callable(target: Any) -> bool:
    target = unwrap_partial(target)
    if inspect.iscoroutinefunction(target):
        return True
    # Calling a class builds it, so only the __call__ of other objects matters.
    return not inspect.isclass(target) and inspect.iscoroutinefunction(type(target).__call__)


def check_instance(service: type, instance: Any) -> None:
    contract = get_origin(service) or service
    if _is_protocol(contract):
        _check_protocol(contract, type(instance), instance)
    elif not isinstance(instance, contract):
        raise RegistrationError(f"{type(instance).__name__} is not a {contract.__name__}")


def _check_arguments(target: Any, arguments: dict[str, Any]) -> None:
    unwrapped = unwrap_partial(target)
    name = getattr(unwrapped, "__name__", str(unwrapped))
    try:
        parameters = inspect.signature(target, **_signature_options()).parameters
    except (ValueError, TypeError) as error:
        raise RegistrationError(f"Cannot inspect the constructor of {name}: {error}") from error
    if any(parameter.kind is parameter.VAR_KEYWORD for parameter in parameters.values()):
        return
    accepted = {
        parameter.name
        for parameter in parameters.values()
        if parameter.kind not in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD)
    }
    if unknown := sorted(set(arguments) - accepted):
        raise RegistrationError(f"{name} has no parameter {', '.join(map(repr, unknown))}")


def check_implementation(service: type, implementation: type) -> None:
    if not inspect.isclass(implementation):
        raise RegistrationError(f"{implementation!r} is not a class")

    name = implementation.__name__
    if _is_protocol(implementation):
        raise RegistrationError(f"{name} is a Protocol and cannot be instantiated")
    if inspect.isabstract(implementation):
        missing = ", ".join(sorted(implementation.__abstractmethods__))
        raise RegistrationError(f"{name} is abstract, missing: {missing}")
    # For Repo[int] only Repo can be checked: type arguments do not exist at runtime.
    contract = get_origin(service) or service
    if implementation is contract:
        return

    if _is_protocol(contract):
        _check_protocol(contract, implementation)
    elif not issubclass(implementation, contract):
        raise RegistrationError(f"{name} does not inherit from {contract.__name__}")


def _is_protocol(cls: type) -> bool:
    return getattr(cls, "_is_protocol", False)


# Only methods are checked: data attributes may not exist until __init__ runs.
def _check_protocol(protocol: type, implementation: type, instance: Any = None) -> None:
    prefix = f"{implementation.__name__} does not implement {protocol.__name__}"
    for name in sorted(protocol.__protocol_attrs__):
        expected = _lookup(protocol, name)
        if not _is_method(expected):
            continue
        actual = _lookup(implementation, name)
        # Mocks and similar objects provide methods that their class does not declare.
        if actual is None and instance is not None:
            actual = getattr(instance, name, None)
            if callable(actual):
                continue
        if actual is None:
            raise RegistrationError(f"{prefix}: missing '{name}'")
        if not (_is_method(actual) or callable(actual)):
            raise RegistrationError(f"{prefix}: '{name}' is not a method")
        if _is_method(actual) and not _accepts(_signature(actual), _signature(expected)):
            raise RegistrationError(f"{prefix}: incompatible parameters in '{name}'")
        if _is_method(actual) and not _same_async(actual, expected):
            raise RegistrationError(f"{prefix}: async mismatch in '{name}'")


# Looks in the class dictionaries so that metaclass attributes (__call__) do not count.
def _lookup(cls: type, name: str) -> Any:
    for klass in cls.__mro__:
        if name in klass.__dict__:
            return klass.__dict__[name]
    return None


def _is_method(value: Any) -> bool:
    return inspect.isfunction(value) or isinstance(value, (staticmethod, classmethod))


def _signature_options() -> dict[str, Any]:
    options: dict[str, Any] = {}
    if sys.version_info >= (3, 14):
        from annotationlib import Format

        # Annotations are not needed and may name types that only exist when type checking.
        options["annotation_format"] = Format.FORWARDREF
    return options


def _signature(method: Any) -> inspect.Signature:
    function = getattr(method, "__func__", method)
    signature = inspect.signature(function, **_signature_options())
    if isinstance(method, staticmethod):
        return signature
    return signature.replace(parameters=list(signature.parameters.values())[1:])


# A plain `def` may stand in for `async def` only if it is annotated as returning an awaitable.
def _same_async(actual: Any, expected: Any) -> bool:
    functions = [getattr(method, "__func__", method) for method in (actual, expected)]
    first, second = map(inspect.iscoroutinefunction, functions)
    if first == second:
        return True
    plain = functions[1] if first else functions[0]
    returned = _signature(plain).return_annotation
    if isinstance(returned, str):
        return returned.split("[")[0].split(".")[-1] in ("Awaitable", "Coroutine")
    return (get_origin(returned) or returned) in (Awaitable, Coroutine)


def _accepts(actual: inspect.Signature, expected: inspect.Signature) -> bool:
    """Whether every valid call to `expected` is also valid for `actual`."""
    parameters = expected.parameters.values()
    actual_kinds = {parameter.kind for parameter in actual.parameters.values()}
    for kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
        if kind in {parameter.kind for parameter in parameters} and kind not in actual_kinds:
            return False

    def call(required_only: bool, by_name: bool) -> tuple[list, dict]:
        args, kwargs = [], {}
        for parameter in parameters:
            if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
                continue
            if required_only and parameter.default is not parameter.empty:
                continue
            positional = parameter.kind is parameter.POSITIONAL_ONLY or (
                parameter.kind is parameter.POSITIONAL_OR_KEYWORD and not by_name
            )
            if positional:
                args.append(None)
            else:
                kwargs[parameter.name] = None
        return args, kwargs

    for required_only in (True, False):
        for by_name in (True, False):
            args, kwargs = call(required_only, by_name)
            try:
                actual.bind(*args, **kwargs)
            except TypeError:
                return False
    return True
