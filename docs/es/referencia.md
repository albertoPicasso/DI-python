# Referencia de la API

[Documentación](../README.md) · [Guía](guia.md) · **Referencia** · [Arquitectura](arquitectura.md) · [English](../en/reference.md)

Todo lo público se importa desde `di`:

```python
from di import Classes, Container, For, Lifestyle, RegistrationError, ResolutionError, Scope
```

## `Container`

| Miembro | Descripción |
|---|---|
| `register(*registrations)` | Añade registros `For` y `Classes`. Todo o nada: si uno se rechaza, no se añade ninguno. |
| `resolve(service, name=None)` | Devuelve el primer registro de `service`, o el que tenga ese nombre. |
| `await resolve_async(service, name=None)` | Como `resolve`, esperando las fábricas async. |
| `validate()` | Revisa todos los registros sin crear instancias. Lanza un solo `ResolutionError` con todos los problemas. |
| `scope()` | Devuelve un `Scope` nuevo. |
| `override(*registrations)` | Gestor de contexto (síncrono y asíncrono) que sustituye registros. |
| `close()` | Cierra lo que es del contenedor. Los scopes se cierran por su cuenta. |
| `await aclose()` | Como `close`, esperando lo que se cierra de forma asíncrona. |
| `with` / `async with` | Llama a `close` / `aclose` al salir. |

Notas:

- `register` copia cada `For`: modificarlo después no tiene efecto.
- Tras cerrar, `register` y `resolve` lanzan `ResolutionError`. Cerrar dos veces no hace nada.

## `For`

`For(service)` crea un registro singleton en el que el servicio se implementa a sí mismo. Todos los métodos devuelven el mismo objeto, así que se pueden encadenar.

### Qué se construye (como mucho uno)

| Método | Descripción |
|---|---|
| `implemented_by(cls)` | Construye `cls`. |
| `using_factory(callable)` | Llama a la función; sus parámetros se inyectan. Puede ser `async def`. |
| `instance(obj)` | Devuelve `obj`. Siempre singleton, no admite argumentos. |

### Opciones

| Método | Descripción |
|---|---|
| `depends_on(**values)` | Valores fijos para parámetros. Las llamadas se acumulan. |
| `named(name)` | Nombre para resolverlo. Único dentro de un servicio. |
| `externally_owned()` | El contenedor nunca lo cierra. **Obligatorio** en una fábrica que devuelva un objeto ajeno ([por qué](guia.md#fábricas-que-devuelven-algo-que-no-es-suyo)). |
| `singleton()` | Una instancia por contenedor (por defecto). |
| `scoped()` | Una instancia por scope. |
| `transient()` | Una instancia nueva cada vez. |

## `Classes`

```text
Classes.from_package(package: str).based_on(service: type)[.singleton() | .transient() | .scoped()]
```

Registra cada clase del paquete y sus subpaquetes que:

- está definida en el módulo donde se encuentra (las importadas se ignoran),
- no es abstracta ni un `Protocol`, y no es el propio servicio,
- hereda del servicio. Con un alias genérico como `Repo[int]`, debe declarar esa base exacta.

Falla si falta `based_on`, si el paquete no existe o si no encuentra nada.

## `Scope`

| Miembro | Descripción |
|---|---|
| `resolve(service, name=None)` | Como el del contenedor, con las instancias scoped de este scope. |
| `await resolve_async(service, name=None)` | Versión asíncrona. |
| `close()` / `await aclose()` | Cierra lo que es del scope. |
| `with` / `async with` | Cierra al salir. |

## `Lifestyle`

Un enumerado con `SINGLETON`, `TRANSIENT` y `SCOPED`.

## Qué recibe cada parámetro

Gana la primera regla que se cumpla:

| # | Condición | Recibe |
|---|---|---|
| 1 | El nombre está en `depends_on` | ese valor |
| 2 | El tipo está registrado | su primer registro |
| 3 | `Callable[[], X]` y `X` está registrado | una función que resuelve `X` |
| 4 | `list[X]` y `X` está registrado | todos los registros de `X` |
| 5 | El parámetro tiene valor por defecto | ese valor |
| 6 | `X \| None` u `Optional[X]` | `None` |
| 7 | en otro caso | `ResolutionError` |

- Las reglas 2 a 4 se aplican también a `X | None`.
- En `Annotated[X, ...]` se usa `X`.
- `*args` y `**kwargs` se ignoran, salvo que los valores de `depends_on` sí llegan a `**kwargs`.
- Se admiten parámetros solo posicionales.
- Las anotaciones escritas como texto se evalúan. Entrecomilla la anotación entera (`"Callable[[], Gateway]"`), no una parte.

## Errores

### `RegistrationError`, lo lanzan `register` y `override`

| Causa | Mensaje de ejemplo |
|---|---|
| No hereda | `Sms does not inherit from Notifier` |
| Falta un método del Protocol | `Silent does not implement Notifier: missing 'notify'` |
| Parámetros incompatibles | `X does not implement Y: incompatible parameters in 'save'` |
| Mezcla de sync y async (Protocol) | `X does not implement Y: async mismatch in 'save'` |
| Clase abstracta | `Repo is abstract, missing: get` |
| Dos orígenes | `Repo: use only one of implemented_by, using_factory or instance` |
| Instancia que no es singleton | `Repo: an instance can only be a singleton` |
| Nombre desconocido en `depends_on` | `Mailer has no parameter 'host'` |
| Nombre repetido | `Notifier already has a registration named 'sms'` |
| Override de algo no registrado | `Cannot override Clock: it is not registered` |
| Paquete sin implementaciones | `No implementation of PaymentMethod in 'shop.payments'` |

### `ResolutionError`, lo lanzan `resolve` y `validate`

Los mensajes incluyen la cadena de dependencias.

| Causa | Mensaje de ejemplo |
|---|---|
| No registrado | `No registration for Repo, required by parameter 'repo' of Service` |
| Sin anotación de tipo | `Missing type hint on parameter 'url' of Database` |
| Ciclo | `Circular dependency: A → B → A` |
| Scoped sin scope | `Session is scoped, resolve it from a scope` |
| Dependencia cautiva | `Singleton Cache cannot depend on scoped Session` |
| Necesita await | `create_pool needs await, use resolve_async` |
| Async a través de un `Callable` | `create_pool needs await, a Callable cannot build it` |
| Resultado de fábrica incorrecto | `Wrong result from factory: str is not a Database` |
| Cerrado | `The container is closed` |
| Scope caducado | `This scope was opened outside the current override, open a new one` |

Las excepciones de tus constructores y fábricas no se envuelven.

Un ejemplo que falla, con la cadena:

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

### Cierre

Cuando una construcción falla, lo que se había creado para ella se cierra en el momento, salvo los singletons, los scoped y lo marcado `externally_owned`. Se propaga la excepción original; si además falla un cierre, se le añade como nota.

| Excepción | Cuándo |
|---|---|
| `TypeError` | `close()` con recursos que necesitan `await` |
| `ExceptionGroup` | fallaron uno o varios `close()` |
| `RegistrationError` | cerrar el contenedor durante un `override` |
