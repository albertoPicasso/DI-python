import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from di import Container, For, ResolutionError

closed: list[str] = []


class Closeable:
    def close(self) -> None:
        closed.append(type(self).__name__)


class Pool(Closeable):
    pass


class Session(Closeable):
    def __init__(self, pool: Pool) -> None:
        self.pool = pool


class Orders:
    def __init__(self, session: Session) -> None:
        self.session = session


class Users:
    def __init__(self, session: Session) -> None:
        self.session = session


class Checkout(Closeable):
    def __init__(self, orders: Orders, users: Users) -> None:
        self.orders = orders
        self.users = users


class Temp(Closeable):
    pass


class NeedsTemp:
    def __init__(self, temp: Temp) -> None:
        self.temp = temp


class Middle:
    def __init__(self, session: Session) -> None:
        self.session = session


class Report:
    def __init__(self, middle: Middle) -> None:
        self.middle = middle


class Broken:
    def close(self) -> None:
        raise RuntimeError("boom")


class AsyncClose:
    async def close(self) -> None:
        pass


class ScopeTest(unittest.TestCase):
    def setUp(self) -> None:
        closed.clear()
        self.container = Container()
        self.container.register(
            For(Pool),
            For(Session).scoped(),
            For(Orders).transient(),
            For(Users).transient(),
            For(Checkout).scoped(),
        )

    def test_one_instance_per_scope(self) -> None:
        with self.container.scope() as first, self.container.scope() as second:
            checkout = first.resolve(Checkout)
            other = second.resolve(Checkout)

            self.assertIs(checkout.orders.session, checkout.users.session)
            self.assertIs(checkout, first.resolve(Checkout))
            self.assertIsNot(checkout.orders.session, other.orders.session)
            self.assertIs(checkout.orders.session.pool, other.orders.session.pool)

    def test_closes_in_reverse_order_and_keeps_singletons(self) -> None:
        with self.container.scope() as scope:
            scope.resolve(Checkout)

        self.assertEqual(closed, ["Checkout", "Session"])

        self.container.close()

        self.assertEqual(closed, ["Checkout", "Session", "Pool"])

    def test_closes_when_the_block_raises(self) -> None:
        with self.assertRaises(KeyError):
            with self.container.scope() as scope:
                scope.resolve(Session)
                raise KeyError

        self.assertEqual(closed, ["Session"])

    def test_closing_twice_closes_once(self) -> None:
        scope = self.container.scope()
        scope.resolve(Session)

        scope.close()
        scope.close()

        self.assertEqual(closed, ["Session"])

    def test_cannot_resolve_after_closing(self) -> None:
        scope = self.container.scope()
        scope.close()
        with self.assertRaisesRegex(ResolutionError, "scope is closed"):
            scope.resolve(Session)

        open_scope = self.container.scope()
        self.container.close()
        for resolver in (self.container, open_scope):
            with self.assertRaisesRegex(ResolutionError, "container is closed"):
                resolver.resolve(Pool)

    def test_scoped_needs_a_scope(self) -> None:
        with self.assertRaisesRegex(ResolutionError, "Session is scoped.*\n.*Orders → Session"):
            self.container.resolve(Orders)


class TransientTest(unittest.TestCase):
    def setUp(self) -> None:
        closed.clear()
        self.container = Container()
        self.container.register(For(Temp).transient(), For(NeedsTemp))

    def test_scope_closes_its_transients(self) -> None:
        with self.container.scope() as scope:
            scope.resolve(Temp)
            scope.resolve(Temp)

        self.assertEqual(closed, ["Temp", "Temp"])

    def test_container_does_not_keep_loose_transients(self) -> None:
        self.container.resolve(Temp)

        self.container.close()

        self.assertEqual(closed, [])

    def test_transient_of_a_singleton_lives_with_it(self) -> None:
        with self.container.scope() as scope:
            scope.resolve(NeedsTemp)

        self.assertEqual(closed, [])

        self.container.close()

        self.assertEqual(closed, ["Temp"])


class CaptiveDependencyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.container = Container()
        self.container.register(
            For(Pool),
            For(Session).scoped(),
            For(Middle).transient(),
            For(Report),
        )
        self.message = "Singleton Report cannot depend on scoped Session\n.*Report → Middle → Session"

    def test_resolve_rejects_it_even_inside_a_scope(self) -> None:
        with self.container.scope() as scope:
            with self.assertRaisesRegex(ResolutionError, self.message):
                scope.resolve(Report)

    def test_validate_reports_it(self) -> None:
        with self.assertRaisesRegex(ResolutionError, self.message):
            self.container.validate()


class CloseErrorTest(unittest.TestCase):
    def test_a_failing_close_does_not_stop_the_others(self) -> None:
        closed.clear()
        container = Container()
        container.register(For(Temp), For(Broken), For(AsyncClose))
        for service in (Temp, Broken, AsyncClose):
            container.resolve(service)

        with self.assertRaises(ExceptionGroup) as context:
            container.close()

        self.assertEqual(
            [type(error) for error in context.exception.exceptions], [TypeError, RuntimeError]
        )
        self.assertEqual(closed, ["Temp"])


class ScopeThreadTest(unittest.TestCase):
    def test_scoped_is_created_once_across_threads(self) -> None:
        created = []

        class Slow:
            def __init__(self) -> None:
                time.sleep(0.01)
                created.append(self)

        container = Container()
        container.register(For(Slow).scoped())

        with container.scope() as scope, ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: scope.resolve(Slow), range(8)))

        self.assertEqual(len(created), 1)


if __name__ == "__main__":
    unittest.main()
