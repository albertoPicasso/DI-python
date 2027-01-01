import asyncio
import unittest

from di import Container, For, RegistrationError, ResolutionError

events: list[str] = []


class Pool:
    async def close(self) -> None:
        await asyncio.sleep(0)
        events.append("pool closed")


class Session:
    def __init__(self, pool: Pool) -> None:
        self.pool = pool

    async def aclose(self) -> None:
        events.append("session closed")


class Repo:
    def __init__(self, session: Session) -> None:
        self.session = session

    def close(self) -> None:
        events.append("repo closed")


class Plain:
    pass


class Both:
    def close(self) -> None:
        events.append("close")

    async def aclose(self) -> None:
        events.append("aclose")


class X:
    def __init__(self, y: "Y") -> None:
        self.y = y


class Y:
    def __init__(self, x: X) -> None:
        self.x = x


async def create_pool() -> Pool:
    events.append("creating pool")
    await asyncio.sleep(0.01)
    return Pool()


async def create_session(pool: Pool) -> Session:
    return Session(pool)


async def create_x(y: Y) -> X:
    return X(y)


async def create_y(x: X) -> Y:
    return Y(x)


async def create_wrong() -> object:
    return Plain()


def make_container() -> Container:
    container = Container()
    container.register(
        For(Pool).using_factory(create_pool),
        For(Session).using_factory(create_session).scoped(),
        For(Repo).scoped(),
        For(Plain),
    )
    return container


class AsyncTestCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        events.clear()


class ResolveAsyncTest(AsyncTestCase):
    async def test_resolves_a_mixed_chain(self) -> None:
        container = make_container()
        async with container.scope() as scope:
            repo = await scope.resolve_async(Repo)

            self.assertIs(repo.session.pool, await container.resolve_async(Pool))
            self.assertIs(repo, await scope.resolve_async(Repo))

    async def test_resolves_synchronous_chains_too(self) -> None:
        container = make_container()

        self.assertIs(await container.resolve_async(Plain), container.resolve(Plain))

    async def test_concurrent_tasks_share_one_singleton(self) -> None:
        container = make_container()

        pools = await asyncio.gather(*(container.resolve_async(Pool) for _ in range(20)))

        self.assertEqual(len({id(pool) for pool in pools}), 1)
        self.assertEqual(events, ["creating pool"])

    async def test_concurrent_tasks_share_one_scoped(self) -> None:
        container = make_container()
        async with container.scope() as scope:
            first, second = await asyncio.gather(
                scope.resolve_async(Session), scope.resolve_async(Session)
            )

            self.assertIs(first, second)

    async def test_transient_async_factory(self) -> None:
        container = Container()
        container.register(For(Pool).using_factory(create_pool).transient())

        first, second = await asyncio.gather(
            container.resolve_async(Pool), container.resolve_async(Pool)
        )

        self.assertIsNot(first, second)

    async def test_async_dependencies_in_a_list(self) -> None:
        class Consumer:
            def __init__(self, pools: list[Pool]) -> None:
                self.pools = pools

        container = Container()
        container.register(For(Pool).using_factory(create_pool), For(Consumer))

        consumer = await container.resolve_async(Consumer)

        self.assertIsInstance(consumer.pools[0], Pool)

    async def test_sync_resolve_fails_without_building_anything(self) -> None:
        class Needs:
            def __init__(self, plain: Plain, session: Session) -> None:
                pass

        created = []
        container = make_container()
        container.register(For(Needs).transient())

        with container.scope() as scope:
            with self.assertRaisesRegex(ResolutionError, "Needs → create_session"):
                scope.resolve(Needs)

        self.assertEqual(events, [])

    async def test_sync_resolve_never_returns_an_async_singleton(self) -> None:
        container = make_container()
        await container.resolve_async(Pool)

        with self.assertRaisesRegex(ResolutionError, "needs await"):
            container.resolve(Pool)

    async def test_two_tasks_entering_a_cycle_do_not_deadlock(self) -> None:
        container = Container()
        container.register(For(X).using_factory(create_x), For(Y).using_factory(create_y))

        async with asyncio.timeout(1):
            results = await asyncio.gather(
                container.resolve_async(X), container.resolve_async(Y), return_exceptions=True
            )

        for result in results:
            self.assertRegex(str(result), "Circular dependency")

    async def test_wrong_result_from_an_async_factory(self) -> None:
        container = Container()
        container.register(For(Pool).using_factory(create_wrong))

        with self.assertRaisesRegex(ResolutionError, "Plain is not a Pool"):
            await container.resolve_async(Pool)

    async def test_a_cancelled_creation_is_taken_over(self) -> None:
        container = make_container()
        first = asyncio.create_task(container.resolve_async(Pool))
        second = asyncio.create_task(container.resolve_async(Pool))
        await asyncio.sleep(0)

        first.cancel()

        self.assertIsInstance(await second, Pool)
        self.assertEqual(events, ["creating pool", "creating pool"])

    async def test_captive_dependency(self) -> None:
        container = make_container()

        class Keeper:
            def __init__(self, session: Session) -> None:
                pass

        container.register(For(Keeper))

        async with container.scope() as scope:
            with self.assertRaisesRegex(ResolutionError, "cannot depend on scoped"):
                await scope.resolve_async(Keeper)

    async def test_scoped_needs_a_scope(self) -> None:
        with self.assertRaisesRegex(ResolutionError, "is scoped"):
            await make_container().resolve_async(Session)


class AsyncCloseTest(AsyncTestCase):
    async def test_closes_everything_in_reverse_order(self) -> None:
        async with make_container() as container:
            async with container.scope() as scope:
                await scope.resolve_async(Repo)
            self.assertEqual(events[1:], ["repo closed", "session closed"])

        self.assertEqual(events[1:], ["repo closed", "session closed", "pool closed"])

    async def test_sync_close_closes_nothing_when_something_needs_await(self) -> None:
        container = make_container()
        scope = container.scope()
        await scope.resolve_async(Repo)

        with self.assertRaisesRegex(TypeError, r"Session\), use aclose"):
            scope.close()
        self.assertEqual(events, ["creating pool"])

        await scope.aclose()
        self.assertEqual(events[1:], ["repo closed", "session closed"])

    async def test_aclose_wins_over_a_plain_close(self) -> None:
        container = Container()
        container.register(For(Both))
        container.resolve(Both)

        await container.aclose()

        self.assertEqual(events, ["aclose"])

    async def test_cancelling_the_close_still_closes_the_rest(self) -> None:
        class Slow:
            async def close(self) -> None:
                await asyncio.sleep(10)

        container = Container()
        container.register(For(Pool), For(Slow))
        container.resolve(Pool)
        container.resolve(Slow)
        closing = asyncio.create_task(container.aclose())
        await asyncio.sleep(0)

        closing.cancel()

        with self.assertRaises(asyncio.CancelledError):
            await closing
        self.assertEqual(events, ["pool closed"])

    async def test_a_failing_close_does_not_stop_the_others(self) -> None:
        class Broken:
            async def close(self) -> None:
                raise RuntimeError("boom")

        container = Container()
        container.register(For(Pool), For(Broken))
        container.resolve(Pool)
        container.resolve(Broken)

        with self.assertRaises(ExceptionGroup):
            await container.aclose()

        self.assertEqual(events, ["pool closed"])

    async def test_built_while_closing_is_closed(self) -> None:
        container = make_container()
        resolving = asyncio.create_task(container.resolve_async(Pool))
        await asyncio.sleep(0)

        await container.aclose()

        with self.assertRaisesRegex(ResolutionError, "container is closed"):
            await resolving
        self.assertEqual(events, ["creating pool", "pool closed"])


    async def test_nothing_is_handed_out_after_closing(self) -> None:
        async def create_plain() -> Plain:
            await asyncio.sleep(0.01)
            return Plain()

        container = Container()
        container.register(For(Plain).using_factory(create_plain))
        resolving = asyncio.create_task(container.resolve_async(Plain))
        await asyncio.sleep(0)

        await container.aclose()

        with self.assertRaisesRegex(ResolutionError, "container is closed"):
            await resolving


class AsyncOverrideTest(AsyncTestCase):
    async def test_replaces_and_closes_inside_the_block(self) -> None:
        container = make_container()
        real = await container.resolve_async(Pool)

        async with container.override(For(Pool).using_factory(create_pool)):
            self.assertIsNot(await container.resolve_async(Pool), real)
            with self.assertRaisesRegex(RegistrationError, "while an override"):
                await container.aclose()

        self.assertEqual(events[-1], "pool closed")
        self.assertIs(await container.resolve_async(Pool), real)

    async def test_dependents_are_analysed_again_inside(self) -> None:
        class Consumer:
            def __init__(self, pool: Pool) -> None:
                self.pool = pool

        container = make_container()
        container.register(For(Consumer).transient())
        await container.resolve_async(Consumer)

        with container.override(For(Pool).instance(Pool()).externally_owned()):
            self.assertIsInstance(container.resolve(Consumer), Consumer)

    async def test_what_needs_await_can_change_inside(self) -> None:
        container = make_container()
        await container.resolve_async(Pool)

        with container.override(For(Pool).instance(Pool()).externally_owned()):
            self.assertIsInstance(container.resolve(Pool), Pool)

        with self.assertRaisesRegex(ResolutionError, "needs await"):
            container.resolve(Pool)


class EventLoopTest(unittest.TestCase):
    def test_one_event_loop_per_container(self) -> None:
        container = make_container()
        asyncio.run(container.resolve_async(Pool))

        with self.assertRaisesRegex(ResolutionError, "another event loop"):
            asyncio.run(container.resolve_async(Pool))


if __name__ == "__main__":
    unittest.main()
