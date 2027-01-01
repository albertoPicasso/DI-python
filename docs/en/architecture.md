# Architecture

[Documentation](../README.md) · [Guide](guide.md) · [Reference](reference.md) · **Architecture** · [Español](../es/arquitectura.md)

For those who maintain or extend the container.

## Modules

```mermaid
flowchart LR
    container --> registration
    container --> scanning
    container --> checks
    container --> lifetime
    container --> scope
    scanning --> registration
    checks --> registration
    scope --> lifetime
```

| File | Responsibility |
|---|---|
| `di/registration.py` | `For` and `Lifestyle`: plain data with a fluent interface |
| `di/container.py` | registering, resolving, graph analysis, `validate`, `override` |
| `di/scope.py` | `Scope`, a thin view of the container with its own `Lifetime` |
| `di/lifetime.py` | cached instances, locks and closing |
| `di/checks.py` | does an implementation fulfill a service? |
| `di/scanning.py` | `Classes`: package registration |
| `di/errors.py` | the two exceptions |

## State of a container

| Attribute | Content |
|---|---|
| `_registrations` | `{service: [registrations]}`; the first is the default |
| `_root` | the `Lifetime` of singletons |
| `_analysis` | cache: does building this registration need `await`? |
| `_plans` | cache: what each constructor receives, so signatures are read once |
| `_overridden` | stack of what each active override set aside |
| `_loop` | event loop the async graphs belong to |

The key of a registration is the exact type object, so `Repo`, `Repo[int]` and `Repo[str]` are different services.

## Registering

1. `Classes` scans are expanded into `For` objects, skipping what is already registered.
2. Each `For` is copied and checked.
3. A new dictionary is built and swapped in, so a failure leaves the container untouched.
4. Both caches are replaced.
5. Instances registered as owned are tracked for closing.

## Resolving

```mermaid
flowchart TD
    A[resolve] --> B[find the first or named registration]
    B --> C{"analyse the graph:<br/>cycle? missing? needs await?"}
    C -- problem --> E[ResolutionError]
    C -- ok --> D{lifestyle}
    D -- transient --> F[build]
    D -- singleton --> G[cached in the container]
    D -- scoped --> H[cached in the scope]
    G --> F
    H --> F
    F --> I[resolve the arguments, recursively]
    I --> J[call the class or factory]
    J --> K[track it if it can be closed]
```

The whole graph is analysed **before anything is built**. Missing registrations and cycles are therefore found without side effects, and two async tasks cannot deadlock by waiting for each other's lock inside a cycle.

Captive dependencies are detected while building, because they depend on where the resolve started.

### Reading a constructor

`_arguments` is the single place that turns a signature into dependencies, with `inspect.signature(target, eval_str=True)`. `resolve` and `validate` share it, so both apply the same rules.

### Scope and owner

`_resolve` carries two lifetimes:

- `scope`: where scoped instances come from. A singleton is built with `scope=None`, which is what makes a captive dependency impossible.
- `owner`: who closes the transients created on the way.

### Deferred dependencies

For `Callable[[], X]`, `_provider` returns a closure that remembers the registration of `X`, the consumer's scope and the current root. Calling it runs `_resolve`. The captive check runs when the function is **created**, so a singleton fails at resolve time and not on the first call.

The analysis follows these edges too (cycles and missing registrations are still errors), but they never make the consumer need `await`.

## Concurrency

- Each `Lifetime` has one reentrant thread lock, held while a singleton or scoped instance is built. Instances already built are read without it, so they are published only once fully tracked.
- The async path uses one `asyncio.Lock` per registration and lifetime, so unrelated services are built concurrently.
- Whatever does not need `await` goes through the sync path, also inside `resolve_async`.
- `register` and `override` are meant for startup and tests, not for concurrent use.

## Closing

`Lifetime` remembers closeable objects by identity, so an object provided twice is closed once. Closing takes the list, marks the lifetime closed and walks it in reverse. An object built while its lifetime was being closed is closed immediately and the resolve fails.

While something is being built, what it creates is held in a `Pending`. On success its lifetime adopts it; on failure it is closed in reverse order, skipping what was only borrowed.

An object already owned by a longer-lived lifetime is not taken again. This lets a factory hand out a shared resource without a scope closing it.

## Design decisions

| Decision | Reason |
|---|---|
| Manual registration, no decorators | classes stay independent of the container |
| Constructor injection from type hints | dependencies are visible in the signature |
| The first registration wins | predictable default, as in Castle |
| `ABC` and `Protocol` both supported | inheritance or structure, as each project prefers |
| Package registration requires inheritance | matching by shape would pick up unrelated classes |
| No commit or rollback | transactions belong to the application |
| `Callable[[], X]` for laziness | standard type, explicit, no proxy objects |

## Working on the code

```bash
python3 -m unittest
```

```bash
python3 -m example_ddd
```

Tests use only `unittest`, and are grouped by feature in `tests/`. To add a rule about what a parameter receives, change `_argument` in `di/container.py`: `resolve`, `validate` and the async analysis pick it up.
