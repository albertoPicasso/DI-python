import threading
import time
import unittest
from typing import Annotated, Awaitable, Protocol

from di import Container, For, RegistrationError, ResolutionError


class Base:
    pass


class Impl(Base):
    pass


class Other:
    pass


class NeedsAnnotated:
    def __init__(
        self,
        base: Annotated[Base, "meta"],
        maybe: Annotated[Base, "meta"] | None,
        wrapped: Annotated[Base | None, "meta"],
    ) -> None:
        self.dependencies = (base, maybe, wrapped)


class UnrelatedClose:
    def close(self, day: str) -> None:
        pass


class Logger(Protocol):
    def log(self, *args: str, **kwargs: str) -> None: ...


class AnyArgumentsLogger:
    def log(self, *args: str, **kwargs: str) -> None:
        pass


class Fetcher(Protocol):
    async def fetch(self) -> str: ...


class TextAnnotatedFetcher:
    def fetch(self) -> "Awaitable[str]": ...


class QualifiedTextFetcher:
    def fetch(self) -> "typing.Awaitable[str]": ...  # noqa: F821


class Itself:
    def __init__(self, other: "Itself") -> None:
        self.other = other


class First:
    def __init__(self, second: "Second") -> None:
        self.second = second


class Second:
    def __init__(self, third: "Third") -> None:
        self.third = third


class Third:
    def __init__(self, first: First) -> None:
        self.first = first


class RegistrationEdgeCaseTest(unittest.TestCase):
    def test_changing_a_registration_afterwards_has_no_effect(self) -> None:
        container = Container()
        registration = For(Base).implemented_by(Impl)
        container.register(registration)

        registration.implemented_by(Other).transient()

        resolved = container.resolve(Base)
        self.assertIsInstance(resolved, Impl)
        self.assertIs(resolved, container.resolve(Base))

    def test_rejects_something_that_is_not_a_class(self) -> None:
        with self.assertRaisesRegex(RegistrationError, "is not a class"):
            Container().register(For(Base).implemented_by(Impl()))

    def test_accepts_a_protocol_with_variable_arguments(self) -> None:
        Container().register(For(Logger).implemented_by(AnyArgumentsLogger))

    def test_accepts_an_awaitable_annotation_written_as_text(self) -> None:
        for implementation in (TextAnnotatedFetcher, QualifiedTextFetcher):
            with self.subTest(implementation.__name__):
                Container().register(For(Fetcher).implemented_by(implementation))


class ResolutionEdgeCaseTest(unittest.TestCase):
    def test_annotated_dependencies_are_resolved(self) -> None:
        container = Container()
        container.register(For(Base), For(NeedsAnnotated))

        base = container.resolve(Base)

        self.assertEqual(container.resolve(NeedsAnnotated).dependencies, (base, base, base))

    def test_class_without_an_inspectable_constructor(self) -> None:
        container = Container()
        container.register(For(dict))

        for action in (lambda: container.resolve(dict), container.validate):
            with self.assertRaisesRegex(ResolutionError, "Cannot inspect the constructor of dict"):
                action()

    def test_explicit_singleton(self) -> None:
        container = Container()
        container.register(For(Base).transient().singleton())

        self.assertIs(container.resolve(Base), container.resolve(Base))

    def test_a_failed_constructor_can_be_retried(self) -> None:
        attempts = []

        class Flaky:
            def __init__(self) -> None:
                attempts.append(self)
                if len(attempts) == 1:
                    raise ValueError("boom")

        container = Container()
        container.register(For(Flaky))

        with self.assertRaisesRegex(ValueError, "boom"):
            container.resolve(Flaky)

        self.assertIs(container.resolve(Flaky), attempts[1])

    def test_class_that_depends_on_itself(self) -> None:
        container = Container()
        container.register(For(Itself))

        with self.assertRaisesRegex(ResolutionError, "Itself → Itself"):
            container.resolve(Itself)

    def test_cycle_of_three_with_mixed_lifestyles(self) -> None:
        container = Container()
        container.register(For(First).transient(), For(Second).scoped(), For(Third).transient())

        with container.scope() as scope:
            with self.assertRaisesRegex(ResolutionError, "First → Second → Third → First"):
                scope.resolve(First)
        with self.assertRaisesRegex(ResolutionError, "Circular dependency"):
            container.validate()


class ClosingEdgeCaseTest(unittest.TestCase):
    def test_container_as_context_manager(self) -> None:
        closed = []

        class Resource:
            def close(self) -> None:
                closed.append(self)

        with Container() as container:
            container.register(For(Resource))
            resource = container.resolve(Resource)

        self.assertEqual(closed, [resource])

    def test_any_method_called_close_is_invoked(self) -> None:
        container = Container()
        container.register(For(UnrelatedClose))
        container.resolve(UnrelatedClose)

        with self.assertRaises(ExceptionGroup) as context:
            container.close()

        self.assertIsInstance(context.exception.exceptions[0], TypeError)

    def test_nothing_is_left_open_when_closing_while_another_thread_resolves(self) -> None:
        created, closed = [], []
        building = threading.Event()

        class Slow:
            def __init__(self) -> None:
                building.set()
                time.sleep(0.05)

        class Late:
            def __init__(self) -> None:
                created.append(self)

            def close(self) -> None:
                closed.append(self)

        container = Container()
        container.register(For(Slow), For(Late))

        def resolve_late() -> None:
            try:
                container.resolve(Late)
            except ResolutionError:
                pass

        holder = threading.Thread(target=container.resolve, args=(Slow,))
        holder.start()
        building.wait()
        closer = threading.Thread(target=container.close)
        closer.start()
        time.sleep(0.01)
        late = threading.Thread(target=resolve_late)
        late.start()
        for thread in (holder, closer, late):
            thread.join()

        self.assertEqual(created, closed)

    def test_transient_built_while_its_scope_closes_is_closed(self) -> None:
        closed = []
        container = Container()

        class Resource:
            def __init__(self) -> None:
                scope.close()

            def close(self) -> None:
                closed.append(self)

        container.register(For(Resource).transient())
        scope = container.scope()

        with self.assertRaisesRegex(ResolutionError, "scope is closed"):
            scope.resolve(Resource)

        self.assertEqual(len(closed), 1)


if __name__ == "__main__":
    unittest.main()
