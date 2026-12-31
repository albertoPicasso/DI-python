import time
import unittest
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

from di import Container, For, ResolutionError


class UserRepo(Protocol):
    def get(self, user_id: int) -> str: ...


class Clock(ABC):
    @abstractmethod
    def now(self) -> int: ...


class FixedClock(Clock):
    def now(self) -> int:
        return 42


class MemoryRepo:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock

    def get(self, user_id: int) -> str:
        return f"user {user_id}"


class OtherRepo:
    def get(self, user_id: int) -> str:
        return "other"


class UserService:
    def __init__(self, repo: UserRepo) -> None:
        self.repo = repo


class WithDefaults:
    def __init__(self, repo: UserRepo | None, retries: int = 3, *args, **kwargs) -> None:
        self.repo = repo
        self.retries = retries


class ForwardReference:
    def __init__(self, clock: "Clock") -> None:
        self.clock = clock


class Misspelled:
    def __init__(self, clock: "Clok") -> None:  # noqa: F821
        self.clock = clock


class PositionalOnly:
    def __init__(self, clock: Clock, /) -> None:
        self.clock = clock


class NeedsText:
    def __init__(self, url: str) -> None:
        self.url = url


class Untyped:
    def __init__(self, something) -> None:
        self.something = something


class ContainerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.container = Container()
        self.container.register(
            For(Clock).implemented_by(FixedClock),
            For(UserRepo).implemented_by(MemoryRepo),
            For(UserService),
        )

    def test_resolves_the_whole_chain(self) -> None:
        service = self.container.resolve(UserService)

        self.assertIsInstance(service.repo, MemoryRepo)
        self.assertEqual(service.repo.clock.now(), 42)

    def test_singleton_is_the_default(self) -> None:
        first = self.container.resolve(UserService)

        self.assertIs(first, self.container.resolve(UserService))
        self.assertIs(first.repo, self.container.resolve(UserRepo))

    def test_transient_creates_a_new_instance_each_time(self) -> None:
        container = Container()
        container.register(
            For(Clock).implemented_by(FixedClock),
            For(MemoryRepo).transient(),
        )

        first = container.resolve(MemoryRepo)
        second = container.resolve(MemoryRepo)

        self.assertIsNot(first, second)
        self.assertIs(first.clock, second.clock)

    def test_first_registration_wins(self) -> None:
        self.container.register(For(UserRepo).implemented_by(OtherRepo))

        self.assertIsInstance(self.container.resolve(UserRepo), MemoryRepo)

    def test_containers_do_not_share_singletons(self) -> None:
        other = Container()
        other.register(For(Clock).implemented_by(FixedClock))

        self.assertIsNot(other.resolve(Clock), self.container.resolve(Clock))

    def test_optional_and_default_parameters(self) -> None:
        container = Container()
        container.register(For(WithDefaults))

        instance = container.resolve(WithDefaults)

        self.assertIsNone(instance.repo)
        self.assertEqual(instance.retries, 3)

    def test_optional_is_resolved_when_registered(self) -> None:
        self.container.register(For(WithDefaults))

        self.assertIsInstance(self.container.resolve(WithDefaults).repo, MemoryRepo)

    def test_string_annotations_and_positional_only(self) -> None:
        self.container.register(For(ForwardReference), For(PositionalOnly))

        self.assertIsInstance(self.container.resolve(ForwardReference).clock, FixedClock)
        self.assertIsInstance(self.container.resolve(PositionalOnly).clock, FixedClock)

    def test_errors_name_what_is_missing(self) -> None:
        cases = {
            NeedsText: "No registration for str, required by parameter 'url'",
            Untyped: "Missing type hint",
            Misspelled: "Clok",
        }
        for service, message in cases.items():
            with self.subTest(service.__name__):
                self.container.register(For(service))
                with self.assertRaisesRegex(ResolutionError, message):
                    self.container.resolve(service)

    def test_unregistered_service(self) -> None:
        with self.assertRaisesRegex(ResolutionError, "No registration for OtherRepo"):
            self.container.resolve(OtherRepo)

    def test_singleton_is_created_once_across_threads(self) -> None:
        created = []

        class Slow:
            def __init__(self) -> None:
                time.sleep(0.01)
                created.append(self)

        container = Container()
        container.register(For(Slow))

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: container.resolve(Slow), range(8)))

        self.assertEqual(len(created), 1)


if __name__ == "__main__":
    unittest.main()
