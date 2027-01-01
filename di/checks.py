import inspect
import sys
from collections.abc import Awaitable, Coroutine
from typing import Any, get_origin

from .errors import RegistrationError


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
def _check_protocol(protocol: type, implementation: type) -> None:
    prefix = f"{implementation.__name__} does not implement {protocol.__name__}"
    for name in sorted(protocol.__protocol_attrs__):
        expected = _lookup(protocol, name)
        if not _is_method(expected):
            continue
        actual = _lookup(implementation, name)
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


def _signature(method: Any) -> inspect.Signature:
    options: dict[str, Any] = {}
    if sys.version_info >= (3, 14):
        from annotationlib import Format

        # Annotations are not needed and may name types that only exist when type checking.
        options["annotation_format"] = Format.FORWARDREF

    function = getattr(method, "__func__", method)
    signature = inspect.signature(function, **options)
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
