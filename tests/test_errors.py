import unittest
from abc import ABC, abstractmethod
from typing import Awaitable, Protocol

from di import Container, For, RegistrationError, ResolutionError


class UserRepo(Protocol):
    table: str

    def get(self, user_id: int, fresh: bool = False) -> str: ...


class Clock(ABC):
    @abstractmethod
    def now(self) -> int: ...


class GoodRepo:
    def get(self, user_id: int, fresh: bool = False, extra: int = 0) -> str:
        return "user"


class FlexibleRepo:
    def get(self, *args, **kwargs) -> str:
        return "user"


class NoMethodRepo:
    pass


class MissingParameterRepo:
    def get(self, user_id: int) -> str:
        return "user"


class RenamedParameterRepo:
    def get(self, identifier: int, fresh: bool = False) -> str:
        return "user"


class ExtraRequiredRepo:
    def get(self, user_id: int, fresh: bool, extra: int) -> str:
        return "user"


class AttributeRepo:
    get = 5


class IncompleteClock(Clock):
    pass


class NotAClock:
    def now(self) -> int:
        return 0


class A:
    def __init__(self, b: "B") -> None:
        self.b = b


class B:
    def __init__(self, a: A) -> None:
        self.a = a


class Config:
    def __init__(self, url: str = "memory://") -> None:
        self.url = url


class PostgresRepo:
    def __init__(self, config: Config) -> None:
        self.config = config

    def get(self, user_id: int, fresh: bool = False) -> str:
        return "user"


class UserService:
    def __init__(self, repo: UserRepo) -> None:
        self.repo = repo


class Logger(Protocol):
    def log(self, *args: str, **kwargs: str) -> None: ...


class NoArgumentsLogger:
    def log(self) -> None:
        pass


class RequiredFlagRepo:
    def get(self, user_id: int, fresh: bool) -> str:
        return "user"


class StaticRepo:
    @staticmethod
    def get(user_id: int, fresh: bool = False) -> str:
        return "user"


class InheritedRepo(GoodRepo):
    pass


class Fetcher(Protocol):
    async def fetch(self) -> str: ...


class AsyncFetcher:
    async def fetch(self) -> str:
        return ""


class AwaitableFetcher:
    def fetch(self) -> Awaitable[str]:
        return AsyncFetcher().fetch()


class SyncFetcher:
    def fetch(self) -> str:
        return ""


class Reader(Protocol):
    def read(self) -> str: ...


class AsyncReader:
    async def read(self) -> str:
        return ""


class Repository[T](Protocol):
    def find(self) -> T: ...


class IntRepository:
    def find(self) -> int:
        return 1


class NeedsIntRepository:
    def __init__(self, repository: Repository[int]) -> None:
        self.repository = repository


class NeedsTextRepository:
    def __init__(self, repository: Repository[str]) -> None:
        self.repository = repository


class GenericTest(unittest.TestCase):
    def setUp(self) -> None:
        self.container = Container()
        self.container.register(For(Repository[int]).implemented_by(IntRepository))

    def test_resolves_a_generic_protocol(self) -> None:
        self.container.register(For(NeedsIntRepository))

        resolved = self.container.resolve(NeedsIntRepository)

        self.assertIsInstance(resolved.repository, IntRepository)

    def test_type_arguments_are_different_services(self) -> None:
        self.container.register(For(NeedsTextRepository))

        with self.assertRaisesRegex(ResolutionError, r"No registration for Repository\[str\]"):
            self.container.resolve(NeedsTextRepository)

    def test_generic_protocol_is_checked(self) -> None:
        with self.assertRaisesRegex(RegistrationError, "missing 'find'"):
            Container().register(For(Repository[int]).implemented_by(NoMethodRepo))


class RegistrationTest(unittest.TestCase):
    def test_accepts_compatible_implementations(self) -> None:
        for implementation in (GoodRepo, FlexibleRepo, StaticRepo, InheritedRepo):
            with self.subTest(implementation.__name__):
                Container().register(For(UserRepo).implemented_by(implementation))

    def test_rejects_incompatible_implementations(self) -> None:
        cases = [
            (UserRepo, NoMethodRepo, "missing 'get'"),
            (UserRepo, MissingParameterRepo, "incompatible parameters in 'get'"),
            (UserRepo, RenamedParameterRepo, "incompatible parameters in 'get'"),
            (UserRepo, ExtraRequiredRepo, "incompatible parameters in 'get'"),
            (UserRepo, RequiredFlagRepo, "incompatible parameters in 'get'"),
            (Logger, NoArgumentsLogger, "incompatible parameters in 'log'"),
            (Fetcher, SyncFetcher, "async mismatch in 'fetch'"),
            (Reader, AsyncReader, "async mismatch in 'read'"),
            (UserRepo, AttributeRepo, "'get' is not a method"),
            (UserRepo, UserRepo, "is a Protocol"),
            (Clock, Clock, "abstract, missing: now"),
            (Clock, IncompleteClock, "abstract, missing: now"),
            (Clock, NotAClock, "does not inherit from Clock"),
        ]
        for service, implementation, message in cases:
            with self.subTest(implementation.__name__):
                with self.assertRaisesRegex(RegistrationError, message):
                    Container().register(For(service).implemented_by(implementation))

    def test_async_methods(self) -> None:
        for implementation in (AsyncFetcher, AwaitableFetcher):
            with self.subTest(implementation.__name__):
                Container().register(For(Fetcher).implemented_by(implementation))

    def test_a_failed_call_registers_nothing(self) -> None:
        container = Container()

        with self.assertRaises(RegistrationError):
            container.register(For(Config), For(Clock))

        with self.assertRaises(ResolutionError):
            container.resolve(Config)


class ResolutionErrorTest(unittest.TestCase):
    def test_circular_dependency(self) -> None:
        container = Container()
        container.register(For(A), For(B))

        with self.assertRaisesRegex(ResolutionError, "Circular dependency: A → B → A"):
            container.resolve(A)

    def test_missing_registration_shows_the_whole_chain(self) -> None:
        container = Container()
        container.register(For(UserService), For(UserRepo).implemented_by(PostgresRepo))

        with self.assertRaisesRegex(ResolutionError, "UserService → PostgresRepo → Config"):
            container.resolve(UserService)


class ValidateTest(unittest.TestCase):
    def test_valid_container_creates_nothing(self) -> None:
        created = []

        class Tracked:
            def __init__(self) -> None:
                created.append(self)

        container = Container()
        container.register(For(Tracked), For(UserService), For(UserRepo).implemented_by(GoodRepo))

        container.validate()

        self.assertEqual(created, [])

    def test_reports_every_problem_at_once(self) -> None:
        container = Container()
        container.register(For(A), For(B), For(PostgresRepo))

        with self.assertRaises(ResolutionError) as context:
            container.validate()

        message = str(context.exception)
        self.assertEqual(message.count("Circular dependency"), 1)
        self.assertIn("No registration for Config", message)


if __name__ == "__main__":
    unittest.main()
