import unittest
from functools import partial
from typing import Sequence

from di import Container, For, RegistrationError, ResolutionError

closed: list[object] = []


class Resource:
    def close(self) -> None:
        closed.append(self)


class Other:
    pass


class Dependency:
    pass


class FakeDependency(Dependency):
    pass


class Service:
    def __init__(self, dependency: Dependency) -> None:
        self.dependency = dependency


class Options:
    def __init__(self, dependency: Dependency, **options: object) -> None:
        self.dependency = dependency
        self.options = options


class AsyncCallable:
    async def __call__(self) -> Other:
        return Other()


class BuildsWithAsyncCall:
    async def __call__(self) -> None:
        pass


async def create_async(value: int = 0) -> Other:
    return Other()


def create_with_url(url: str) -> Other:
    return Other()


def forward(resource: Resource) -> object:
    return resource


class EdgeCaseTestCase(unittest.TestCase):
    def setUp(self) -> None:
        closed.clear()
        self.container = Container()


class CloseDuringOverrideTest(EdgeCaseTestCase):
    def test_closing_is_rejected_and_nothing_is_closed(self) -> None:
        self.container.register(For(Resource), For(Other))
        resource = self.container.resolve(Resource)

        with self.container.override(For(Other)):
            with self.assertRaisesRegex(RegistrationError, "Cannot close while an override"):
                self.container.close()

        self.assertEqual(closed, [])
        self.container.close()
        self.assertEqual(closed, [resource])


class ScopeAcrossOverrideTest(EdgeCaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.container.register(For(Dependency).scoped(), For(Service).scoped())
        self.override = For(Dependency).implemented_by(FakeDependency).scoped()

    def test_a_scope_opened_before_cannot_be_used_inside(self) -> None:
        with self.container.scope() as scope:
            scope.resolve(Service)
            with self.container.override(self.override):
                with self.assertRaisesRegex(ResolutionError, "outside the current override"):
                    scope.resolve(Service)

            self.assertNotIsInstance(scope.resolve(Service).dependency, FakeDependency)

    def test_a_scope_opened_inside_cannot_be_used_after(self) -> None:
        with self.container.override(self.override):
            scope = self.container.scope()
            self.assertIsInstance(scope.resolve(Service).dependency, FakeDependency)

        with self.assertRaisesRegex(ResolutionError, "outside the current override"):
            scope.resolve(Service)
        scope.close()


class FactoryEdgeCaseTest(EdgeCaseTestCase):
    def test_async_factories_in_disguise_need_await(self) -> None:
        for factory in (AsyncCallable(), partial(create_async), partial(AsyncCallable())):
            with self.subTest(factory):
                container = Container()
                container.register(For(Other).using_factory(factory))

                with self.assertRaisesRegex(ResolutionError, "needs await, use resolve_async"):
                    container.resolve(Other)

    def test_a_class_with_an_async_call_is_not_an_async_factory(self) -> None:
        self.container.register(For(BuildsWithAsyncCall).using_factory(BuildsWithAsyncCall))

        self.assertIsInstance(self.container.resolve(BuildsWithAsyncCall), BuildsWithAsyncCall)

    def test_partial_factory(self) -> None:
        self.container.register(For(Other).using_factory(partial(create_with_url, "db://")))

        self.assertIsInstance(self.container.resolve(Other), Other)

    def test_errors_name_the_function_behind_a_partial(self) -> None:
        self.container.register(For(Other).using_factory(partial(create_with_url)))

        with self.assertRaisesRegex(ResolutionError, "parameter 'url' of create_with_url\n"):
            self.container.validate()


class DependsOnEdgeCaseTest(EdgeCaseTestCase):
    def test_extra_values_reach_kwargs(self) -> None:
        dependency = FakeDependency()
        self.container.register(
            For(Dependency), For(Options).depends_on(dependency=dependency, url="db://")
        )

        resolved = self.container.resolve(Options)

        self.assertIs(resolved.dependency, dependency)
        self.assertEqual(resolved.options, {"url": "db://"})

    def test_class_that_cannot_be_inspected(self) -> None:
        with self.assertRaisesRegex(RegistrationError, "Cannot inspect the constructor of dict"):
            self.container.register(For(dict).depends_on(a=1))


class OwnershipTest(EdgeCaseTestCase):
    def test_a_factory_owns_what_it_returns_even_if_the_source_did_not(self) -> None:
        resource = Resource()
        self.container.register(
            For(Resource).instance(resource).externally_owned(),
            For(object).using_factory(forward),
        )
        self.container.resolve(object)

        self.container.close()

        self.assertEqual(closed, [resource])

    def test_externally_owned_factory_leaves_it_open(self) -> None:
        self.container.register(
            For(Resource).instance(Resource()).externally_owned(),
            For(object).using_factory(forward).externally_owned(),
        )
        self.container.resolve(object)

        self.container.close()

        self.assertEqual(closed, [])

    def test_each_container_closes_a_shared_instance(self) -> None:
        resource = Resource()
        other = Container()
        for container in (self.container, other):
            container.register(For(Resource).instance(resource))

        self.container.close()
        other.close()

        self.assertEqual(closed, [resource, resource])

    def test_a_failed_register_owns_no_instance(self) -> None:
        with self.assertRaises(RegistrationError):
            self.container.register(For(Resource).instance(Resource()), For(int).instance("x"))

        self.container.close()

        self.assertEqual(closed, [])


class CollectionEdgeCaseTest(EdgeCaseTestCase):
    def test_only_list_receives_every_implementation(self) -> None:
        for annotation in (Sequence[Dependency], tuple[Dependency, ...]):
            with self.subTest(annotation):

                class Consumer:
                    def __init__(self, items: annotation) -> None:
                        self.items = items

                container = Container()
                container.register(For(Dependency), For(Consumer))

                with self.assertRaisesRegex(ResolutionError, "required by parameter 'items'"):
                    container.resolve(Consumer)


class InstanceValidationTest(EdgeCaseTestCase):
    def test_validate_with_registered_instances(self) -> None:
        self.container.register(For(Dependency).instance(Dependency()), For(Service))

        self.container.validate()


class FailedOverrideTest(EdgeCaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.container.register(For(Dependency), For(Resource))

    def test_an_invalid_override_changes_nothing(self) -> None:
        with self.assertRaisesRegex(RegistrationError, "int is not a Dependency"):
            with self.container.override(For(Dependency).instance(5)):
                pass

        self.assertIs(type(self.container.resolve(Dependency)), Dependency)
        self.container.register(For(Other))

    def test_a_failing_close_still_restores_the_container(self) -> None:
        class Broken(Resource):
            def close(self) -> None:
                raise RuntimeError("boom")

        with self.assertRaises(ExceptionGroup):
            with self.container.override(For(Resource).implemented_by(Broken)):
                self.container.resolve(Resource)

        self.assertIs(type(self.container.resolve(Resource)), Resource)
        self.container.register(For(Other))


if __name__ == "__main__":
    unittest.main()
