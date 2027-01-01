import inspect
import pkgutil
from collections.abc import Iterator
from importlib import import_module
from types import ModuleType
from typing import Any, Self, get_origin

from .errors import RegistrationError
from .registration import For, Lifestyle


class Classes:
    """Registers every class of a package that inherits from a service.

    Only explicit inheritance counts: matching a Protocol by shape would pick up unrelated classes.
    """

    def __init__(self, package: str) -> None:
        self.package = package
        self.service: Any = None
        self.lifestyle = Lifestyle.SINGLETON

    @classmethod
    def from_package(cls, package: str) -> Self:
        return cls(package)

    def based_on(self, service: type) -> Self:
        self.service = service
        return self

    def singleton(self) -> Self:
        self.lifestyle = Lifestyle.SINGLETON
        return self

    def transient(self) -> Self:
        self.lifestyle = Lifestyle.TRANSIENT
        return self

    def scoped(self) -> Self:
        self.lifestyle = Lifestyle.SCOPED
        return self

    # Sorted by module and then by definition order, so that "the first one" is stable.
    def registrations(self) -> list[For[Any]]:
        if self.service is None:
            raise RegistrationError(f"Classes from '{self.package}' need based_on(...)")
        found: list[For[Any]] = []
        for module in _modules(self.package):
            for value in list(vars(module).values()):
                if self._matches(value, module):
                    registration = For(self.service).implemented_by(value)
                    registration.lifestyle = self.lifestyle
                    found.append(registration)
        if not found:
            name = getattr(self.service, "__name__", self.service)
            raise RegistrationError(f"No implementation of {name} in '{self.package}'")
        return found

    def _matches(self, value: Any, module: ModuleType) -> bool:
        # Imported names are skipped: each class is taken from the module that defines it.
        if not inspect.isclass(value) or value.__module__ != module.__name__:
            return False
        if value is self.service or inspect.isabstract(value) or getattr(value, "_is_protocol", False):
            return False
        if get_origin(self.service) is None:
            return self.service in value.__mro__
        # Repo[int] matches only what declares that very base.
        return any(self.service in klass.__dict__.get("__orig_bases__", ()) for klass in value.__mro__)


def _modules(package: str) -> Iterator[ModuleType]:
    try:
        root = import_module(package)
    except ModuleNotFoundError as error:
        # A missing import inside the package is not the same as a missing package.
        if error.name is None or not package.startswith(error.name):
            raise
        raise RegistrationError(f"Package '{package}' not found") from error
    yield root
    for info in pkgutil.walk_packages(getattr(root, "__path__", []), f"{package}."):
        yield import_module(info.name)
