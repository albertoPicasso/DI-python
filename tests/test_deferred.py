import typing
import unittest
from collections.abc import Callable

from di import Container, For, ResolutionError

created: list[object] = []
closed: list[object] = []


class Mailer:
    def __init__(self) -> None:
        created.append(self)

    def close(self) -> None:
        closed.append(self)


class Notifier:
    def __init__(self, mailer: Callable[[], Mailer]) -> None:
        self.mailer = mailer


class TypingNotifier:
    def __init__(self, mailer: typing.Callable[[], Mailer] | None = None) -> None:
        self.mailer = mailer


class Middle:
    def __init__(self, mailer: Callable[[], Mailer]) -> None:
        self.mailer = mailer


class Top:
    def __init__(self, middle: Middle) -> None:
        self.middle = middle


class Loop:
    def __init__(self, again: "Callable[[], Loop]") -> None:
        self.again = again


class Egg:
    def __init__(self, hen: "Callable[[], Hen]") -> None:
        self.hen = hen


class Hen:
    def __init__(self, egg: Egg) -> None:
        self.egg = egg


class WithArgument:
    def __init__(self, make: Callable[[str], Mailer]) -> None:
        self.make = make


async def create_mailer() -> Mailer:
    return Mailer()


class DeferredTestCase(unittest.TestCase):
    def setUp(self) -> None:
        created.clear()
        closed.clear()
        self.container = Container()


class DeferredTest(DeferredTestCase):
    def test_nothing_is_created_until_called(self) -> None:
        self.container.register(For(Mailer), For(Notifier))

        notifier = self.container.resolve(Notifier)
        self.assertEqual(created, [])

        mailer = notifier.mailer()
        self.assertEqual(created, [mailer])

    def test_follows_the_lifestyle(self) -> None:
        for lifestyle, same in (("singleton", True), ("transient", False)):
            with self.subTest(lifestyle):
                container = Container()
                container.register(getattr(For(Mailer), lifestyle)(), For(Notifier))
                provide = container.resolve(Notifier).mailer

                self.assertIs(provide() is provide(), same)

    def test_scoped_comes_from_the_scope_that_built_the_consumer(self) -> None:
        self.container.register(For(Mailer).scoped(), For(Notifier).transient())

        with self.container.scope() as first, self.container.scope() as second:
            notifier = first.resolve(Notifier)

            self.assertIs(notifier.mailer(), first.resolve(Mailer))
            self.assertIsNot(notifier.mailer(), second.resolve(Mailer))

        with self.assertRaisesRegex(ResolutionError, "scope is closed"):
            notifier.mailer()

    def test_transients_are_closed_by_the_scope_but_not_kept_by_the_container(self) -> None:
        self.container.register(For(Mailer).transient(), For(Notifier).transient())

        with self.container.scope() as scope:
            mailer = scope.resolve(Notifier).mailer()
        self.assertEqual(closed, [mailer])

        self.container.resolve(Notifier).mailer()
        self.container.close()
        self.assertEqual(closed, [mailer])

    def test_typing_callable_and_optional(self) -> None:
        self.container.register(For(Mailer), For(TypingNotifier))

        self.assertIsInstance(self.container.resolve(TypingNotifier).mailer(), Mailer)

    def test_default_is_kept_when_not_registered(self) -> None:
        self.container.register(For(TypingNotifier))

        self.assertIsNone(self.container.resolve(TypingNotifier).mailer)

    def test_only_callables_without_arguments(self) -> None:
        self.container.register(For(Mailer), For(WithArgument))

        with self.assertRaisesRegex(ResolutionError, "required by parameter 'make'"):
            self.container.resolve(WithArgument)

    def test_a_registered_callable_wins(self) -> None:
        def build() -> Mailer:
            return Mailer()

        self.container.register(
            For(Callable[[], Mailer]).instance(build), For(Mailer), For(Notifier)
        )

        self.assertIs(self.container.resolve(Notifier).mailer, build)

    def test_cannot_be_called_after_closing(self) -> None:
        self.container.register(For(Mailer), For(Notifier))
        notifier = self.container.resolve(Notifier)

        self.container.close()

        with self.assertRaisesRegex(ResolutionError, "container is closed"):
            notifier.mailer()

    def test_does_not_cross_an_override(self) -> None:
        self.container.register(For(Mailer), For(Notifier))
        outside = self.container.resolve(Notifier)

        with self.container.override(For(Mailer)):
            inside = self.container.resolve(Notifier)
            with self.assertRaisesRegex(ResolutionError, "outside the current override"):
                outside.mailer()

        with self.assertRaisesRegex(ResolutionError, "outside the current override"):
            inside.mailer()
        self.assertIsInstance(outside.mailer(), Mailer)


class DeferredErrorTest(DeferredTestCase):
    def test_validate_checks_what_the_function_builds(self) -> None:
        class NeedsText:
            def __init__(self, url: str) -> None:
                pass

        class Consumer:
            def __init__(self, make: Callable[[], NeedsText]) -> None:
                pass

        self.container.register(For(NeedsText), For(Consumer))

        with self.assertRaisesRegex(ResolutionError, "parameter 'url'"):
            self.container.validate()

    def test_it_does_not_break_cycles(self) -> None:
        for services in ((Loop,), (Egg, Hen)):
            with self.subTest(services[0].__name__):
                container = Container()
                container.register(*(For(service) for service in services))

                with self.assertRaisesRegex(ResolutionError, "Circular dependency"):
                    container.resolve(services[0])
                with self.assertRaisesRegex(ResolutionError, "Circular dependency"):
                    container.validate()

    def test_singleton_cannot_capture_a_scoped(self) -> None:
        self.container.register(For(Mailer).scoped(), For(Middle).transient(), For(Top))
        message = "Singleton Top cannot depend on scoped Mailer\n.*Top → Middle → Mailer"

        with self.container.scope() as scope:
            with self.assertRaisesRegex(ResolutionError, message):
                scope.resolve(Top)
        with self.assertRaisesRegex(ResolutionError, message):
            self.container.validate()

    def test_singleton_cannot_capture_it_through_a_transient(self) -> None:
        class Wrapper:
            def __init__(self, mailer: Mailer) -> None:
                pass

        class Keeper:
            def __init__(self, make: Callable[[], Wrapper]) -> None:
                pass

        self.container.register(For(Mailer).scoped(), For(Wrapper).transient(), For(Keeper))

        with self.assertRaisesRegex(ResolutionError, "Keeper → Wrapper → Mailer"):
            self.container.resolve(Keeper)
        self.assertEqual(created, [])

    def test_something_async_cannot_be_deferred(self) -> None:
        self.container.register(For(Mailer).using_factory(create_mailer), For(Notifier))
        message = "create_mailer needs await, a Callable cannot build it"

        with self.assertRaisesRegex(ResolutionError, message):
            self.container.resolve(Notifier)
        with self.assertRaisesRegex(ResolutionError, message):
            self.container.validate()


if __name__ == "__main__":
    unittest.main()
