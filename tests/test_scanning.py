import unittest

from di import Classes, Container, For, RegistrationError, ResolutionError

from .scan_samples.base import Auditable, Handler, PaymentMethod, Unused
from .scan_samples.payments.card import CardPayment, NumberHandler
from .scan_samples.payments.nested.bizum import BizumPayment

PACKAGE = f"{__package__}.scan_samples.payments"


class Checkout:
    def __init__(self, methods: list[PaymentMethod]) -> None:
        self.methods = methods


def classes(instances: list[object]) -> list[type]:
    return [type(instance) for instance in instances]


class ScanningTest(unittest.TestCase):
    def setUp(self) -> None:
        self.container = Container()

    def scan(self) -> Classes:
        return Classes.from_package(PACKAGE).based_on(PaymentMethod)

    def test_registers_every_concrete_subclass_once(self) -> None:
        self.container.register(self.scan(), For(Checkout))

        methods = self.container.resolve(Checkout).methods

        self.assertEqual(classes(methods), [CardPayment, BizumPayment])

    def test_protocols_need_explicit_inheritance(self) -> None:
        self.container.register(Classes.from_package(PACKAGE).based_on(Auditable))

        self.assertIsInstance(self.container.resolve(Auditable), CardPayment)
        with self.assertRaisesRegex(ResolutionError, "No registration"):
            self.container.resolve(PaymentMethod)

    def test_generic_service_takes_only_its_type_argument(self) -> None:
        class Consumer:
            def __init__(self, handlers: list[Handler[int]]) -> None:
                self.handlers = handlers

        self.container.register(
            Classes.from_package(PACKAGE).based_on(Handler[int]), For(Consumer)
        )

        self.assertEqual(classes(self.container.resolve(Consumer).handlers), [NumberHandler])

    def test_lifestyle_applies_to_every_class(self) -> None:
        self.container.register(self.scan().transient())

        self.assertIsNot(
            self.container.resolve(PaymentMethod), self.container.resolve(PaymentMethod)
        )

    def test_an_explicit_registration_is_kept_as_it_is(self) -> None:
        explicit = For(PaymentMethod).implemented_by(BizumPayment).transient()
        self.container.register(self.scan(), explicit, For(Checkout).transient())

        first = self.container.resolve(Checkout).methods
        second = self.container.resolve(Checkout).methods

        self.assertEqual(sorted(c.__name__ for c in classes(first)), ["BizumPayment", "CardPayment"])
        self.assertEqual(sum(a is b for a, b in zip(first, second)), 1)

    def test_scanning_twice_adds_nothing(self) -> None:
        self.container.register(self.scan())
        self.container.register(self.scan(), For(Checkout))

        self.assertEqual(len(self.container.resolve(Checkout).methods), 2)

    def test_override_replaces_every_scanned_class(self) -> None:
        self.container.register(self.scan(), For(Checkout).transient())

        with self.container.override(For(PaymentMethod).implemented_by(BizumPayment)):
            self.assertEqual(classes(self.container.resolve(Checkout).methods), [BizumPayment])

    def test_mistakes_are_reported(self) -> None:
        cases = [
            (Classes.from_package(PACKAGE), "need based_on"),
            (Classes.from_package(PACKAGE).based_on(Unused), "No implementation of Unused"),
            (Classes.from_package("shop.nowhere").based_on(Unused), "'shop.nowhere' not found"),
        ]
        for scan, message in cases:
            with self.subTest(message):
                with self.assertRaisesRegex(RegistrationError, message):
                    self.container.register(scan)

    def test_a_broken_module_is_not_hidden(self) -> None:
        package = f"{__package__}.scan_samples.broken"

        with self.assertRaisesRegex(ModuleNotFoundError, "a_dependency_that_is_not_installed"):
            self.container.register(Classes.from_package(package).based_on(PaymentMethod))


if __name__ == "__main__":
    unittest.main()
