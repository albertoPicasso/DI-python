# User guide

[Documentation](../README.md) · **Guide** · [Reference](reference.md) · [Architecture](architecture.md) · [Español](../es/guia.md)

`di` is a dependency injection container for Python, in the style of Castle Windsor. It needs Python 3.12 or later and only the standard library.

## Contents

- [Core ideas](#core-ideas)
- [Your first container](#your-first-container)
- [Services and implementations](#services-and-implementations)
- [Factories, instances and fixed values](#factories-instances-and-fixed-values)
- [Several implementations](#several-implementations)
- [Registering a package](#registering-a-package)
- [Lifestyles and scopes](#lifestyles-and-scopes)
- [Creating a dependency on first use](#creating-a-dependency-on-first-use)
- [Closing resources](#closing-resources)
- [Async](#async)
- [Testing](#testing)
- [Type checkers](#type-checkers)
- [Good practices](#good-practices)
- [Limitations](#limitations)

## Core ideas

| Term | Meaning |
|---|---|
| Service | The type someone asks for: a class, an `ABC` or a `Protocol` |
| Implementation | The class that gets built for a service |
| Registration | The rule that links both, written with `For` |
| Container | Holds the registrations, builds objects and closes them |
| Resolve | Ask the container for a service |
| Lifestyle | How long an instance lives: singleton, scoped or transient |

Two rules shape the whole design:

1. **Classes know nothing about the container.** No decorators, no base classes, no imports. A class declares what it needs in its constructor.
2. **Registration is explicit.** What gets built is written in one place, the composition root.

## Your first container

```python
from abc import ABC, abstractmethod

from di import Container, For


class Repository(ABC):
    @abstractmethod
    def get(self) -> str: ...


class SqlRepository(Repository):
    def get(self) -> str:
        return "data from SQL"


class Service:
    def __init__(self, repository: Repository) -> None:
        self.repository = repository


container = Container()
container.register(
    For(Repository).implemented_by(SqlRepository),
    For(Service),
)
container.validate()

service = container.resolve(Service)
print(service.repository.get())  # data from SQL
```

Registering creates nothing. `resolve` reads the type hints of the constructor, builds each dependency, and then the object.

The order of registration does not matter for dependencies: `Service` could be registered before `Repository`.

## Services and implementations

`For(Service)` means that the class implements itself. `For(Service).implemented_by(Impl)` links an abstraction to a class.

With an `ABC` or a normal class, the implementation must inherit from the service. With a `Protocol` it only needs to have the methods:

```python
from typing import Protocol


class Notifier(Protocol):
    def notify(self, message: str) -> None: ...


class ConsoleNotifier:  # does not inherit from Notifier
    def notify(self, message: str) -> None:
        print(message)


container = Container()
container.register(For(Notifier).implemented_by(ConsoleNotifier))
container.resolve(Notifier).notify("hello")  # hello
```

Both are checked by `register`, so a wrong implementation fails at startup:

```python
from di import RegistrationError


class Silent:
    pass


try:
    Container().register(For(Notifier).implemented_by(Silent))
except RegistrationError as error:
    print(error)  # Silent does not implement Notifier: missing 'notify'
```

## Factories, instances and fixed values

Use a **factory** when building needs more than calling the constructor, an **instance** when the object already exists, and `depends_on` for plain values.

```python
class Settings:
    def __init__(self, url: str) -> None:
        self.url = url


class Database:
    def __init__(self, url: str, timeout: int) -> None:
        self.url = url
        self.timeout = timeout


class Mailer:
    def __init__(self, sender: str) -> None:
        self.sender = sender


def open_database(settings: Settings) -> Database:
    return Database(settings.url, timeout=30)


container = Container()
container.register(
    For(Settings).instance(Settings("sqlite://")),
    For(Database).using_factory(open_database),
    For(Mailer).depends_on(sender="shop@example.com"),
)

print(container.resolve(Database).url)    # sqlite://
print(container.resolve(Mailer).sender)   # shop@example.com
```

Factory parameters are resolved like constructor parameters. What the factory returns is checked when it is created.

## Several implementations

A service can be registered many times.

- `resolve(Service)` gives the **first** registration.
- `resolve(Service, name)` gives the one registered with `.named(name)`.
- A parameter of type `list[Service]` receives **all** of them, in registration order.

```python
class Channel:
    pass


class Email(Channel):
    pass


class Sms(Channel):
    pass


class Alerts:
    def __init__(self, channels: list[Channel]) -> None:
        self.channels = channels


container = Container()
container.register(
    For(Channel).implemented_by(Email),
    For(Channel).implemented_by(Sms).named("sms"),
    For(Alerts),
)

print(type(container.resolve(Channel)).__name__)         # Email
print(type(container.resolve(Channel, "sms")).__name__)  # Sms
print(len(container.resolve(Alerts).channels))           # 2
```

## Registering a package

`Classes` registers every concrete class of a package that inherits from a service, subpackages included. Adding an implementation is then just adding its file.

```python
from di import Classes

from example_ddd.domain.payment_method import PaymentMethod


class Checkout:
    def __init__(self, methods: list[PaymentMethod]) -> None:
        self._methods = methods

    def method_for(self, kind: str) -> PaymentMethod:
        return next(method for method in self._methods if method.handles(kind))


container = Container()
container.register(
    Classes.from_package("example_ddd.infrastructure.payments").based_on(PaymentMethod),
    For(Checkout),
)
print(type(container.resolve(Checkout).method_for("paypal")).__name__)  # PaypalPayment
```

- Only **explicit inheritance** counts, also for a `Protocol`.
- Abstract classes and protocols are skipped.
- `.transient()` and `.scoped()` apply to all of them.
- A class also registered with `For` is not added twice.
- The order is by module name and, inside a module, by definition.
- The modules are imported during `register`. A broken import is not hidden.

## Lifestyles and scopes

| Lifestyle | Instances | Use it for |
|---|---|---|
| `singleton()` (default) | one per container | settings, connection pools, caches |
| `scoped()` | one per scope | database session, unit of work |
| `transient()` | one every time | objects with nothing to share |

A **scope** is a unit of work, such as a web request:

```python
class Session:
    def close(self) -> None:
        print("session closed")


class Orders:
    def __init__(self, session: Session) -> None:
        self.session = session


class Users:
    def __init__(self, session: Session) -> None:
        self.session = session


container = Container()
container.register(
    For(Session).scoped(),
    For(Orders).transient(),
    For(Users).transient(),
)

with container.scope() as scope:
    orders = scope.resolve(Orders)
    users = scope.resolve(Users)
    print(orders.session is users.session)  # True
# session closed
```

Rules:

- A scoped service can only be resolved from a scope.
- A singleton **cannot depend on a scoped service**, not even through a transient: it would keep it after the scope ends.
- A singleton keeps the transients it received when it was built.
- Singletons and scoped instances are created under a lock, so threads asking at once get the same object.

## Creating a dependency on first use

Normally the whole dependency chain is built by `resolve`. A constructor that asks for `Callable[[], X]` receives a function instead, and `X` is created when the function is called.

```python
from collections.abc import Callable


class Gateway:
    def __init__(self) -> None:
        print("connecting")

    def charge(self, total: int) -> None:
        print(f"charged {total}")


class Payment:
    def __init__(self, gateway: Callable[[], Gateway]) -> None:
        self.gateway = gateway

    def pay(self, total: int) -> None:
        if total > 0:
            self.gateway().charge(total)


container = Container()
container.register(For(Gateway), For(Payment))
payment = container.resolve(Payment)  # no Gateway yet
payment.pay(0)                        # still none
payment.pay(10)                       # connecting, charged 10
```

- Each call is like a `resolve`: the lifestyle of `X` decides whether you get the same object.
- The function resolves in the scope that built the consumer, and fails once that scope is closed.
- A scoped service asked this way by something built outside a scope fails **when called**.
- A transient created by a function that resolves from the container (not from a scope) **is not closed by the container**. Close it yourself.
- Anything that needs `await` cannot be deferred.
- Only callables without arguments. With several registrations you get the first.

The class still imports nothing from `di`: `Payment(lambda: FakeGateway())` works by hand. This delays creating the object, not importing its module.

## Closing resources

Anything the container creates that has a `close()` or `aclose()` method is closed with its owner, in **reverse creation order**.

| Created as | Closed by |
|---|---|
| Singleton, or a transient inside a singleton's constructor | `container.close()` |
| Scoped, or a transient resolved in a scope | `scope.close()` |
| Transient resolved straight from the container | you |
| `.instance(obj)` | `container.close()`, even if never resolved |

Use `.externally_owned()` for what you close yourself or share with someone else:

```python
import sys
from io import TextIOBase

container = Container()
container.register(For(TextIOBase).instance(sys.stdout).externally_owned())
container.close()
print("stdout is still open")
```

If building an object **fails**, whatever had been created for it is closed at once, so retrying does not pile up connections. Singletons and scoped instances stay, as others may use them. Factories that hand out objects of others need [one precaution](#factories-that-return-something-that-is-not-theirs). The exception: something that only closes with `await`, created by a sync `resolve`, stays until `aclose()`.

Both the container and the scope are context managers. If a `close()` fails, the rest still run and an `ExceptionGroup` is raised at the end. The container does not commit or roll back transactions.

### Factories that return something that is not theirs

> **Rule:** if a factory returns an object that someone else created and will close, register it with `.externally_owned()`.

The container assumes that what a factory returns is new, and that it has to close it. With a `transient` factory that handed out a shared object, a failure while building whatever asked for it **closes the shared object at once**, and everyone else using it breaks.

```python
class Client:
    def close(self) -> None:
        print("shared client closed")


shared = Client()  # created and closed by someone else


def borrow() -> Client:
    return shared


class Broken:
    def __init__(self) -> None:
        raise OSError("service down")


class Job:
    def __init__(self, client: Client, broken: Broken) -> None:
        pass


container = Container()
container.register(
    For(Client).using_factory(borrow).transient().externally_owned(),
    For(Broken),
    For(Job),
)
try:
    container.resolve(Job)
except OSError as error:
    print(error)  # service down, and the shared client is still open
```

Without `.externally_owned()` the same code prints `shared client closed` before `service down`.

| What the factory returns | Needs `.externally_owned()`? |
|---|---|
| A new object | No. The container should close it |
| A module-level or third-party object (a shared client, a pool) | **Yes** |
| A singleton of this container, or a scoped instance of the current scope | No. The container knows it is borrowed |
| An object owned by another container | **Yes** |

The same applies to `async` factories. A `singleton` or `scoped` factory is not affected by a later failure, but it still closes what it returned when the container or the scope closes, so the rule holds for them too.

## Async

Factories can be `async def`. Classes do not change, as `__init__` cannot be asynchronous.

```python
import asyncio


class Pool:
    async def close(self) -> None:
        print("pool closed")


class Repo:
    def __init__(self, pool: Pool) -> None:
        self.pool = pool


async def create_pool() -> Pool:
    return Pool()


async def main() -> None:
    container = Container()
    container.register(For(Pool).using_factory(create_pool), For(Repo).transient())
    async with container:
        async with container.scope() as scope:
            await scope.resolve_async(Repo)
    # pool closed


asyncio.run(main())
```

- If anything in the chain has an async factory, use `resolve_async`. `resolve` fails even if the object already exists, so the result does not depend on call order.
- Tasks asking at once for the same singleton or scoped instance get the same object.
- Dependencies are created one after another.
- `aclose()` awaits what needs it and calls `close()` on the rest. `close()` with async resources pending raises `TypeError` **without closing anything**.
- A container with async factories must be used from a single event loop.

## Testing

`override` replaces registrations inside a block:

```python
class Clock:
    def now(self) -> str:
        return "real time"


class FakeClock(Clock):
    def now(self) -> str:
        return "12:00"


class Report:
    def __init__(self, clock: Clock) -> None:
        self.clock = clock


container = Container()
container.register(For(Clock), For(Report))

with container.override(For(Clock).implemented_by(FakeClock)):
    print(container.resolve(Report).clock.now())  # 12:00
print(container.resolve(Report).clock.now())      # real time
```

- Without a name it replaces every registration of the service; with `.named(...)`, only that one.
- Singletons are built again inside the block and closed when it ends.
- Inside the block you cannot call `register` or `close`.
- Scopes and deferred functions only work in the block where they were created.
- It is not safe while other threads or tasks use the container.

Classes can also be tested without a container at all: call the constructor with fakes.

## Type checkers

The package is typed: `resolve(Repository)` is seen as a `Repository`, and `For(Repository).implemented_by(EmailSender)` is reported before running.

| Checker | Setup |
|---|---|
| `pyright` (and Pylance in VS Code) | Nothing |
| `mypy` | Turn off `type-abstract` |

`mypy` rejects passing an `ABC` or a `Protocol` where it expects `type[T]`, which is correct code here (`error: Only concrete class can be given...`). Turn that check off in your `pyproject.toml`:

```toml
[tool.mypy]
disable_error_code = ["type-abstract"]
```

To check the container itself, from the project folder:

```bash
uvx pyright
```

## Good practices

- Register everything in one composition root.
- Call `validate()` at startup or in a test.
- Call `resolve` only at the entry point (the application object, or a controller per request). Do not pass the container into your classes.
- Depend on abstractions where you expect to swap implementations; concrete classes are fine elsewhere.
- Use one scope per unit of work.

## Limitations

- For a `Protocol`, only methods are checked: not attributes, nor parameter or return types.
- For an `ABC`, Python only checks that abstract methods exist, not their parameters or whether they are async.
- Type arguments of generics are not checked (`Repository[int]`).
- A constructor parameter cannot ask for an implementation by name.
- A class cannot wrap another one of the same service (decorator): it is reported as a cycle.
- Package registration is the only convention; the rest is registered by hand.
