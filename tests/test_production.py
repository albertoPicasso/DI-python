import asyncio
import threading
import unittest
from collections.abc import Callable
from inspect import signature
from unittest import mock

from di import Container, For

closed: list[str] = []


class Connection:
    def close(self) -> None:
        closed.append(type(self).__name__)


class AsyncConnection:
    async def close(self) -> None:
        closed.append(type(self).__name__)


class Shared(Connection):
    pass


class Broken:
    def __init__(self) -> None:
        raise OSError("down")


class Service:
    def __init__(self, connection: Connection, broken: Broken) -> None:
        pass


class AsyncService:
    def __init__(self, connection: AsyncConnection, broken: Broken) -> None:
        pass


class Fast:
    pass


class Slow:
    started = threading.Event()
    release = threading.Event()

    def __init__(self) -> None:
        self.started.set()
        self.release.wait(5)


class NeedsSlow:
    def __init__(self, fast: Fast, slow: Slow) -> None:
        pass


class ProductionTestCase(unittest.TestCase):
    def setUp(self) -> None:
        closed.clear()
        self.container = Container()


class SlowSingletonTest(ProductionTestCase):
    def test_does_not_delay_what_is_already_built(self) -> None:
        Slow.started.clear()
        Slow.release.clear()
        self.container.register(For(Fast), For(Slow), For(Fast).named("scoped").scoped())
        fast = self.container.resolve(Fast)
        builder = threading.Thread(target=self.container.resolve, args=(Slow,))
        builder.start()
        self.assertTrue(Slow.started.wait(5))

        found: list[object] = []
        reader = threading.Thread(target=lambda: found.append(self.container.resolve(Fast)))
        reader.start()
        reader.join(1)
        blocked = reader.is_alive()

        Slow.release.set()
        builder.join()
        reader.join()
        self.assertFalse(blocked)
        self.assertEqual(found, [fast])


class FailedBuildTest(ProductionTestCase):
    def fail_to_resolve(self, resolve: Callable[[type], object], service: type = Service) -> None:
        with self.assertRaisesRegex(OSError, "down"):
            resolve(service)

    def test_closes_what_it_created_whatever_the_lifestyle(self) -> None:
        for lifestyle in ("singleton", "scoped", "transient"):
            with self.subTest(lifestyle):
                closed.clear()
                container = Container()
                container.register(
                    For(Connection).transient(),
                    For(Broken),
                    getattr(For(Service), lifestyle)(),
                )
                with container.scope() as scope:
                    self.fail_to_resolve(scope.resolve)
                    # At once, not when the scope ends.
                    self.assertEqual(closed, ["Connection"])
                container.close()
                self.assertEqual(closed, ["Connection"])

    def test_transient_resolved_from_the_container(self) -> None:
        self.container.register(For(Connection).transient(), For(Broken), For(Service).transient())

        self.fail_to_resolve(self.container.resolve)

        self.assertEqual(closed, ["Connection"])

    def test_keeps_the_singletons_it_only_borrowed(self) -> None:
        self.container.register(
            For(Shared),
            For(Connection).using_factory(lambda: self.container.resolve(Shared)).transient(),
            For(Broken),
            For(Service),
        )

        self.fail_to_resolve(self.container.resolve)

        self.assertEqual(closed, [])
        self.container.close()
        self.assertEqual(closed, ["Shared"])

    def test_keeps_the_scoped_it_only_borrowed(self) -> None:
        def borrow(shared: Shared) -> Connection:
            return shared

        self.container.register(
            For(Shared).scoped(),
            For(Connection).using_factory(borrow).transient(),
            For(Broken),
            For(Service).transient(),
        )

        with self.container.scope() as scope:
            shared = scope.resolve(Shared)
            self.fail_to_resolve(scope.resolve)
            self.assertEqual(closed, [])
            self.assertIs(scope.resolve(Shared), shared)
        self.assertEqual(closed, ["Shared"])

    def test_a_borrowed_object_needs_externally_owned(self) -> None:
        shared = Shared()
        for externally_owned, expected in ((True, []), (False, ["Shared"])):
            with self.subTest(externally_owned=externally_owned):
                closed.clear()
                source = For(Connection).using_factory(lambda: shared).transient()
                if externally_owned:
                    source.externally_owned()
                container = Container()
                container.register(source, For(Broken), For(Service))

                self.fail_to_resolve(container.resolve)

                self.assertEqual(closed, expected)

    def test_keeps_a_singleton_built_on_the_way(self) -> None:
        self.container.register(For(Connection), For(Broken), For(Service))

        self.fail_to_resolve(self.container.resolve)

        self.assertEqual(closed, [])
        self.assertIs(self.container.resolve(Connection), self.container.resolve(Connection))

    def test_a_failing_close_does_not_hide_the_error(self) -> None:
        class Stubborn(Connection):
            def close(self) -> None:
                raise ValueError("stuck")

        self.container.register(
            For(Connection).implemented_by(Stubborn).transient(), For(Broken), For(Service)
        )

        with self.assertRaisesRegex(OSError, "down") as caught:
            self.container.resolve(Service)

        self.assertIn("stuck", caught.exception.__notes__[0])

    def test_async_resource_in_a_sync_build_waits_for_aclose(self) -> None:
        self.container.register(For(AsyncConnection).transient(), For(Broken), For(AsyncService))

        self.fail_to_resolve(self.container.resolve, AsyncService)
        self.assertEqual(closed, [])

        asyncio.run(self.container.aclose())
        self.assertEqual(closed, ["AsyncConnection"])

    def test_async_build_closes_at_once(self) -> None:
        async def connect() -> AsyncConnection:
            return AsyncConnection()

        for lifestyle in ("singleton", "scoped", "transient"):
            with self.subTest(lifestyle):
                closed.clear()
                container = Container()
                container.register(
                    For(AsyncConnection).using_factory(connect).transient(),
                    For(Broken),
                    getattr(For(AsyncService), lifestyle)(),
                )

                async def main() -> None:
                    async with container.scope() as scope:
                        with self.assertRaisesRegex(OSError, "down"):
                            await scope.resolve_async(AsyncService)
                        self.assertEqual(closed, ["AsyncConnection"])

                asyncio.run(main())

    def test_cancelled_build_closes_what_it_created(self) -> None:
        async def hang() -> Broken:
            await asyncio.sleep(5)
            raise AssertionError("not cancelled")

        self.container.register(
            For(AsyncConnection).transient(), For(Broken).using_factory(hang), For(AsyncService)
        )

        async def main() -> None:
            with self.assertRaises(TimeoutError):
                async with asyncio.timeout(0.05):
                    await self.container.resolve_async(AsyncService)

        asyncio.run(main())
        self.assertEqual(closed, ["AsyncConnection"])


class SignatureCacheTest(ProductionTestCase):
    def test_each_constructor_is_read_once(self) -> None:
        self.container.register(For(Fast).transient(), For(NeedsSlow).transient(), For(Slow))
        Slow.release.set()

        with mock.patch("di.container.inspect.signature", wraps=signature) as read:
            for _ in range(5):
                self.container.resolve(NeedsSlow)

        self.assertEqual(read.call_count, 3)

    def test_registering_or_overriding_reads_them_again(self) -> None:
        class Other(Fast):
            pass

        class Consumer:
            def __init__(self, items: list[Fast]) -> None:
                self.items = items

        self.container.register(For(Fast).transient(), For(Consumer).transient())
        count = lambda: len(self.container.resolve(Consumer).items)
        self.assertEqual(count(), 1)

        self.container.register(For(Fast).implemented_by(Other).transient())
        self.assertEqual(count(), 2)

        with self.container.override(For(Fast)):
            self.assertEqual(count(), 1)
        self.assertEqual(count(), 2)


if __name__ == "__main__":
    unittest.main()
