import io
import unittest
from typing import Protocol
from unittest.mock import Mock

from di import Container, For, RegistrationError, ResolutionError

closed: list[object] = []


class Closeable:
    def close(self) -> None:
        closed.append(self)


class Config(Closeable):
    def __init__(self, url: str = "default") -> None:
        self.url = url


class Repo(Protocol):
    def get(self, user_id: int) -> str: ...


class SqlRepo(Closeable):
    def __init__(self, config: Config, url: str, retries: int = 3) -> None:
        self.config = config
        self.url = url
        self.retries = retries

    def get(self, user_id: int) -> str:
        return "sql"


class FakeRepo:
    def get(self, user_id: int) -> str:
        return "fake"


class Service:
    def __init__(self, repo: Repo) -> None:
        self.repo = repo


class Notifier(Protocol):
    def notify(self, message: str) -> None: ...


class Email:
    def notify(self, message: str) -> None:
        pass


class Sms:
    def notify(self, message: str) -> None:
        pass


class Broadcast:
    def __init__(self, notifiers: list[Notifier]) -> None:
        self.notifiers = notifiers


class Session(Closeable):
    pass


def create_repo(config: Config) -> SqlRepo:
    return SqlRepo(config, config.url)


def create_wrong(config: Config) -> object:
    return Email()


async def create_async() -> SqlRepo: ...


class ProviderTestCase(unittest.TestCase):
    def setUp(self) -> None:
        closed.clear()
        self.container = Container()


class FactoryTest(ProviderTestCase):
    def test_factory_parameters_are_resolved(self) -> None:
        self.container.register(For(Config), For(Repo).using_factory(create_repo))

        repo = self.container.resolve(Repo)

        self.assertIs(repo.config, self.container.resolve(Config))
        self.assertIs(repo, self.container.resolve(Repo))
        self.container.close()
        self.assertEqual(closed, [repo, repo.config])

    def test_factory_respects_the_lifestyle(self) -> None:
        self.container.register(For(Config), For(Repo).using_factory(create_repo).transient())

        self.assertIsNot(self.container.resolve(Repo), self.container.resolve(Repo))

    def test_validate_checks_factory_parameters(self) -> None:
        self.container.register(For(Repo).using_factory(create_repo))

        with self.assertRaisesRegex(ResolutionError, "required by parameter 'config' of create_repo"):
            self.container.validate()

    def test_wrong_factory_result(self) -> None:
        self.container.register(For(Config), For(Repo).using_factory(create_wrong))

        with self.assertRaisesRegex(ResolutionError, "Wrong result from factory.*missing 'get'"):
            self.container.resolve(Repo)

    def test_rejects_invalid_factories(self) -> None:
        cases = [
            (For(Repo).using_factory(create_async), "async factories"),
            (For(Repo).using_factory(5), "not callable"),
            (For(Repo).using_factory(create_repo).implemented_by(SqlRepo), "only one of"),
        ]
        for registration, message in cases:
            with self.subTest(message):
                with self.assertRaisesRegex(RegistrationError, message):
                    self.container.register(registration)

    def test_forwarding_does_not_close_what_outlives_the_scope(self) -> None:
        def forward(session: Session) -> Closeable:
            return session

        self.container.register(For(Session), For(Closeable).using_factory(forward).transient())

        with self.container.scope() as scope:
            scope.resolve(Closeable)

        self.assertEqual(closed, [])

    def test_an_object_provided_twice_is_closed_once(self) -> None:
        def forward(session: Session) -> Closeable:
            return session

        self.container.register(
            For(Session).scoped(), For(Closeable).using_factory(forward).scoped()
        )

        with self.container.scope() as scope:
            session = scope.resolve(Closeable)

        self.assertEqual(closed, [session])


class InstanceTest(ProviderTestCase):
    def test_returns_the_instance_and_closes_it(self) -> None:
        config = Config()
        self.container.register(For(Config).instance(config))

        self.assertIs(self.container.resolve(Config), config)
        self.container.close()
        self.assertEqual(closed, [config])

    def test_closed_even_if_never_resolved(self) -> None:
        config = Config()
        self.container.register(For(Config).instance(config))

        self.container.close()

        self.assertEqual(closed, [config])

    def test_externally_owned_is_left_open(self) -> None:
        stream = io.StringIO()
        self.container.register(For(io.StringIO).instance(stream).externally_owned())

        self.container.resolve(io.StringIO)
        self.container.close()

        self.assertFalse(stream.closed)

    def test_externally_owned_applies_to_classes_too(self) -> None:
        self.container.register(For(Config).externally_owned())
        self.container.resolve(Config)

        self.container.close()

        self.assertEqual(closed, [])

    def test_accepts_mocks(self) -> None:
        mock = Mock(spec=FakeRepo)
        self.container.register(For(Repo).instance(mock).externally_owned())

        self.assertIs(self.container.resolve(Repo), mock)

    def test_rejects_invalid_instances(self) -> None:
        cases = [
            (For(Repo).instance(Email()), "missing 'get'"),
            (For(Config).instance(Email()), "Email is not a Config"),
            (For(Config).instance(Config()).transient(), "only be a singleton"),
            (For(Config).instance(Config()).depends_on(url="x"), "takes no arguments"),
        ]
        for registration, message in cases:
            with self.subTest(message):
                with self.assertRaisesRegex(RegistrationError, message):
                    self.container.register(registration)


class DependsOnTest(ProviderTestCase):
    def test_fixed_values_win_over_registrations_and_defaults(self) -> None:
        own = Config("own")
        self.container.register(
            For(Config),
            For(Repo).implemented_by(SqlRepo).depends_on(config=own, url="db://", retries=9),
        )

        repo = self.container.resolve(Repo)

        self.assertEqual((repo.config, repo.url, repo.retries), (own, "db://", 9))

    def test_fixed_values_for_factories(self) -> None:
        self.container.register(For(Config).using_factory(Config).depends_on(url="db://"))

        self.assertEqual(self.container.resolve(Config).url, "db://")

    def test_unknown_parameter_name(self) -> None:
        with self.assertRaisesRegex(RegistrationError, "SqlRepo has no parameter 'uri'"):
            self.container.register(For(Repo).implemented_by(SqlRepo).depends_on(uri="x"))


class MultipleImplementationTest(ProviderTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.container.register(
            For(Notifier).implemented_by(Email),
            For(Notifier).implemented_by(Sms).named("sms"),
            For(Broadcast),
        )

    def test_first_by_default_and_by_name(self) -> None:
        self.assertIsInstance(self.container.resolve(Notifier), Email)
        self.assertIsInstance(self.container.resolve(Notifier, "sms"), Sms)
        with self.container.scope() as scope:
            self.assertIsInstance(scope.resolve(Notifier, "sms"), Sms)

    def test_list_receives_all_and_shares_singletons(self) -> None:
        notifiers = self.container.resolve(Broadcast).notifiers

        self.assertEqual([type(n) for n in notifiers], [Email, Sms])
        self.assertIs(notifiers[1], self.container.resolve(Notifier, "sms"))

    def test_unknown_and_repeated_names(self) -> None:
        with self.assertRaisesRegex(ResolutionError, "No registration for Notifier named 'fax'"):
            self.container.resolve(Notifier, "fax")
        with self.assertRaisesRegex(RegistrationError, "already has a registration named 'sms'"):
            self.container.register(For(Notifier).implemented_by(Sms).named("sms"))

    def test_list_without_registrations(self) -> None:
        container = Container()
        container.register(For(Broadcast))

        with self.assertRaisesRegex(ResolutionError, r"No registration for list\[Notifier\]"):
            container.validate()

    def test_validate_checks_every_implementation(self) -> None:
        self.container.register(For(Repo).implemented_by(FakeRepo))
        self.container.register(For(Repo).implemented_by(SqlRepo).named("sql"))

        with self.assertRaisesRegex(ResolutionError, "required by parameter 'config' of SqlRepo"):
            self.container.validate()

    def test_scoped_item_in_a_list_is_a_captive_dependency(self) -> None:
        container = Container()
        container.register(
            For(Notifier).implemented_by(Email),
            For(Notifier).implemented_by(Sms).scoped(),
            For(Broadcast),
        )

        with self.assertRaisesRegex(ResolutionError, "Broadcast cannot depend on scoped Sms"):
            container.validate()


class OverrideTest(ProviderTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.container.register(
            For(Config),
            For(Repo).implemented_by(SqlRepo).depends_on(url="db://"),
            For(Service),
        )

    def test_replaces_inside_the_block_only(self) -> None:
        real = self.container.resolve(Service)

        with self.container.override(For(Repo).implemented_by(FakeRepo)):
            self.assertIsInstance(self.container.resolve(Service).repo, FakeRepo)

        self.assertIs(self.container.resolve(Service), real)

    def test_nothing_built_inside_survives(self) -> None:
        with self.container.override(For(Repo).implemented_by(FakeRepo)):
            temporary = self.container.resolve(Config)

        self.assertEqual(closed, [temporary])
        self.assertIsInstance(self.container.resolve(Service).repo, SqlRepo)
        self.assertIsNot(self.container.resolve(Config), temporary)

    def test_restores_when_the_block_raises(self) -> None:
        with self.assertRaises(KeyError):
            with self.container.override(For(Repo).implemented_by(FakeRepo)):
                raise KeyError

        self.assertIsInstance(self.container.resolve(Repo), SqlRepo)

    def test_can_be_nested(self) -> None:
        fake, other = FakeRepo(), FakeRepo()
        with self.container.override(For(Repo).instance(fake)):
            with self.container.override(For(Repo).instance(other)):
                self.assertIs(self.container.resolve(Repo), other)
            self.assertIs(self.container.resolve(Repo), fake)

    def test_original_instances_are_not_closed_by_the_override(self) -> None:
        config = Config()
        container = Container()
        container.register(For(Config).instance(config), For(Session))

        def forward(original: Config) -> Closeable:
            return original

        container.register(For(Closeable).using_factory(forward))
        with container.override(For(Session)):
            container.resolve(Closeable)

        self.assertEqual(closed, [])

    def test_named_override_replaces_only_that_one(self) -> None:
        container = Container()
        container.register(
            For(Notifier).implemented_by(Email),
            For(Notifier).implemented_by(Sms).named("sms"),
        )
        fake = Mock(spec=Sms)

        with container.override(For(Notifier).instance(fake).named("sms")):
            self.assertIsInstance(container.resolve(Notifier), Email)
            self.assertIs(container.resolve(Notifier, "sms"), fake)

    def test_rejects_unknown_services_and_registering_inside(self) -> None:
        with self.assertRaisesRegex(RegistrationError, "it is not registered"):
            with self.container.override(For(Session)):
                pass
        with self.container.override(For(Repo).implemented_by(FakeRepo)):
            with self.assertRaisesRegex(RegistrationError, "while an override is active"):
                self.container.register(For(Session))


if __name__ == "__main__":
    unittest.main()
