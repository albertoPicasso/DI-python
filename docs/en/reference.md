# API reference

[Documentation](../README.md) · [Guide](guide.md) · **Reference** · [Architecture](architecture.md) · [Español](../es/referencia.md)

Everything public is imported from `di`:

```python
from di import Classes, Container, For, Lifestyle, RegistrationError, ResolutionError, Scope
```

## `Container`

| Member | Description |
|---|---|
| `register(*registrations)` | Adds `For` and `Classes` registrations. All or nothing: if one is rejected, none is added. |
| `resolve(service, name=None)` | Returns the first registration of `service`, or the one with that name. |
| `await resolve_async(service, name=None)` | Like `resolve`, awaiting async factories. |
| `validate()` | Checks every registration without creating instances. Raises one `ResolutionError` with all the problems found. |
| `scope()` | Returns a new `Scope`. |
| `override(*registrations)` | Context manager (sync and async) that replaces registrations. |
| `close()` | Closes what the container owns. Scopes are closed on their own. |
| `await aclose()` | Like `close`, awaiting what closes asynchronously. |
| `with` / `async with` | Calls `close` / `aclose` on exit. |

Notes:

- `register` copies each `For`: changing it afterwards has no effect.
- After closing, `register` and `resolve` raise `ResolutionError`. Closing twice is harmless.

## `For`

`For(service)` creates a singleton registration in which the service implements itself. Every method returns the same object, so calls can be chained.

### What gets built (use at most one)

| Method | Description |
|---|---|
| `implemented_by(cls)` | Builds `cls`. |
| `using_factory(callable)` | Calls the function; its parameters are injected. May be `async def`. |
| `instance(obj)` | Returns `obj`. Always a singleton, takes no arguments. |

### Options

| Method | Description |
|---|---|
| `depends_on(**values)` | Fixed values for parameters. Calls accumulate. |
| `named(name)` | Name to resolve it by. Unique within a service. |
| `externally_owned()` | The container never closes it. **Required** for a factory that returns an object of someone else ([why](guide.md#factories-that-return-something-that-is-not-theirs)). |
| `singleton()` | One instance per container (default). |
| `scoped()` | One instance per scope. |
| `transient()` | A new instance every time. |

## `Classes`

```text
Classes.from_package(package: str).based_on(service: type)[.singleton() | .transient() | .scoped()]
```

Registers each class found in the package and its subpackages that:

- is defined in the module where it is found (imports are ignored),
- is neither abstract nor a `Protocol`, and is not the service itself,
- inherits from the service. For a generic alias such as `Repo[int]`, it must declare that exact base.

It fails if `based_on` is missing, the package does not exist or nothing is found.

## `Scope`

| Member | Description |
|---|---|
| `resolve(service, name=None)` | Like the container's, with scoped instances of this scope. |
| `await resolve_async(service, name=None)` | Async version. |
| `close()` / `await aclose()` | Closes what the scope owns. |
| `with` / `async with` | Closes on exit. |

## `Lifestyle`

An enum with `SINGLETON`, `TRANSIENT` and `SCOPED`.

## What each parameter receives

The first rule that applies wins:

| # | Condition | Receives |
|---|---|---|
| 1 | The name is in `depends_on` | that value |
| 2 | The type is registered | its first registration |
| 3 | `Callable[[], X]` and `X` is registered | a function that resolves `X` |
| 4 | `list[X]` and `X` is registered | every registration of `X` |
| 5 | The parameter has a default | the default |
| 6 | `X \| None` or `Optional[X]` | `None` |
| 7 | otherwise | `ResolutionError` |

- Rules 2 to 4 also apply to `X | None`.
- In `Annotated[X, ...]`, `X` is used.
- `*args` and `**kwargs` are ignored, except that `depends_on` values reach `**kwargs`.
- Positional-only parameters are supported.
- Annotations written as text are evaluated. Quote the whole annotation (`"Callable[[], Gateway]"`), not a part of it.

## Errors

### `RegistrationError`, raised by `register` and `override`

| Cause | Example message |
|---|---|
| Not inheriting | `Sms does not inherit from Notifier` |
| Missing Protocol method | `Silent does not implement Notifier: missing 'notify'` |
| Incompatible parameters | `X does not implement Y: incompatible parameters in 'save'` |
| Sync and async mixed (Protocol) | `X does not implement Y: async mismatch in 'save'` |
| Abstract class | `Repo is abstract, missing: get` |
| Two sources | `Repo: use only one of implemented_by, using_factory or instance` |
| Instance not a singleton | `Repo: an instance can only be a singleton` |
| Unknown `depends_on` name | `Mailer has no parameter 'host'` |
| Repeated name | `Notifier already has a registration named 'sms'` |
| Override of something unknown | `Cannot override Clock: it is not registered` |
| Empty package | `No implementation of PaymentMethod in 'shop.payments'` |

### `ResolutionError`, raised by `resolve` and `validate`

Messages include the dependency chain.

| Cause | Example message |
|---|---|
| Not registered | `No registration for Repo, required by parameter 'repo' of Service` |
| No type hint | `Missing type hint on parameter 'url' of Database` |
| Cycle | `Circular dependency: A → B → A` |
| Scoped without scope | `Session is scoped, resolve it from a scope` |
| Captive dependency | `Singleton Cache cannot depend on scoped Session` |
| Needs await | `create_pool needs await, use resolve_async` |
| Async through a `Callable` | `create_pool needs await, a Callable cannot build it` |
| Bad factory result | `Wrong result from factory: str is not a Database` |
| Closed | `The container is closed` |
| Stale scope | `This scope was opened outside the current override, open a new one` |

Exceptions raised by your own constructors and factories are not wrapped.

A failing example, with the chain:

```python
from di import Container, For, ResolutionError


class Repo:
    def __init__(self, url: str) -> None:
        self.url = url


class Service:
    def __init__(self, repo: Repo) -> None:
        self.repo = repo


container = Container()
container.register(For(Repo), For(Service))
try:
    container.resolve(Service)
except ResolutionError as error:
    print(error)
    # No registration for str, required by parameter 'url' of Repo
    #   Service → Repo → str
```

### Closing

When a construction fails, what had been created for it is closed at once, except singletons, scoped instances and what is `externally_owned`. The original exception propagates; if closing also fails, that is added to it as a note.

| Exception | When |
|---|---|
| `TypeError` | `close()` with resources that need `await` |
| `ExceptionGroup` | one or more `close()` calls failed |
| `RegistrationError` | closing the container during an `override` |
