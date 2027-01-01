# Guía de uso

[Documentación](../README.md) · **Guía** · [Referencia](referencia.md) · [Arquitectura](arquitectura.md) · [English](../en/guide.md)

`di` es un contenedor de inyección de dependencias para Python, al estilo de Castle Windsor. Necesita Python 3.12 o superior y solo usa la librería estándar.

## Índice

- [Ideas básicas](#ideas-básicas)
- [Tu primer contenedor](#tu-primer-contenedor)
- [Servicios e implementaciones](#servicios-e-implementaciones)
- [Fábricas, instancias y valores fijos](#fábricas-instancias-y-valores-fijos)
- [Varias implementaciones](#varias-implementaciones)
- [Registrar un paquete](#registrar-un-paquete)
- [Ciclos de vida y scopes](#ciclos-de-vida-y-scopes)
- [Crear una dependencia al usarla](#crear-una-dependencia-al-usarla)
- [Cierre de recursos](#cierre-de-recursos)
- [Async](#async)
- [Tests](#tests)
- [Verificadores de tipos](#verificadores-de-tipos)
- [Buenas prácticas](#buenas-prácticas)
- [Limitaciones](#limitaciones)

## Ideas básicas

| Término | Significado |
|---|---|
| Servicio | El tipo que alguien pide: una clase, un `ABC` o un `Protocol` |
| Implementación | La clase que se construye para un servicio |
| Registro | La regla que une ambos, escrita con `For` |
| Contenedor | Guarda los registros, construye los objetos y los cierra |
| Resolver | Pedir un servicio al contenedor |
| Ciclo de vida | Cuánto vive una instancia: singleton, scoped o transient |

Dos reglas marcan todo el diseño:

1. **Las clases no saben nada del contenedor.** Sin decoradores, sin clases base, sin imports. Una clase declara lo que necesita en su constructor.
2. **El registro es explícito.** Lo que se construye está escrito en un solo sitio, la raíz de composición.

## Tu primer contenedor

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

Registrar no crea nada. `resolve` lee las anotaciones del constructor, construye cada dependencia y después el objeto.

El orden de registro no importa para las dependencias: `Service` podría registrarse antes que `Repository`.

## Servicios e implementaciones

`For(Service)` significa que la clase se implementa a sí misma. `For(Service).implemented_by(Impl)` une una abstracción con una clase.

Con un `ABC` o una clase normal, la implementación debe heredar del servicio. Con un `Protocol` solo necesita tener los métodos:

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

`register` comprueba ambos casos, así que una implementación incorrecta falla al arrancar:

```python
from di import RegistrationError


class Silent:
    pass


try:
    Container().register(For(Notifier).implemented_by(Silent))
except RegistrationError as error:
    print(error)  # Silent does not implement Notifier: missing 'notify'
```

## Fábricas, instancias y valores fijos

Usa una **fábrica** cuando construir requiere algo más que llamar al constructor, una **instancia** cuando el objeto ya existe y `depends_on` para valores sueltos.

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

Los parámetros de una fábrica se resuelven como los de un constructor. Lo que devuelve se comprueba al crearlo.

## Varias implementaciones

Un servicio puede registrarse varias veces.

- `resolve(Service)` da el **primer** registro.
- `resolve(Service, name)` da el registrado con `.named(name)`.
- Un parámetro de tipo `list[Service]` recibe **todos**, en orden de registro.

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

## Registrar un paquete

`Classes` registra todas las clases concretas de un paquete que heredan de un servicio, subpaquetes incluidos. Así, añadir una implementación es solo añadir su archivo.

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

- Solo cuenta la **herencia explícita**, también con un `Protocol`.
- Las clases abstractas y los protocolos se ignoran.
- `.transient()` y `.scoped()` se aplican a todas.
- Una clase registrada además con `For` no se añade dos veces.
- El orden es por nombre de módulo y, dentro de un módulo, por definición.
- Los módulos se importan durante `register`. Un import roto no se oculta.

## Ciclos de vida y scopes

| Ciclo | Instancias | Úsalo para |
|---|---|---|
| `singleton()` (por defecto) | una por contenedor | configuración, pools de conexiones, cachés |
| `scoped()` | una por scope | sesión de base de datos, unidad de trabajo |
| `transient()` | una cada vez | objetos sin nada que compartir |

Un **scope** es una unidad de trabajo, como una petición web:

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

Reglas:

- Un servicio scoped solo se puede resolver desde un scope.
- Un singleton **no puede depender de un scoped**, ni siquiera a través de un transient: se lo quedaría después de cerrar el scope.
- Un singleton conserva los transient que recibió al construirse.
- Los singletons y scoped se crean bajo un candado, así que varios hilos que los pidan a la vez reciben el mismo objeto.

## Crear una dependencia al usarla

Normalmente `resolve` construye toda la cadena de dependencias. Un constructor que pide `Callable[[], X]` recibe en su lugar una función, y `X` se crea cuando se llama.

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

- Cada llamada es como un `resolve`: el ciclo de vida de `X` decide si recibes el mismo objeto.
- La función resuelve en el scope donde se construyó quien la recibe, y falla cuando ese scope se cierra.
- Un scoped pedido así por algo construido fuera de un scope falla **al llamar**.
- Un transient creado por una función que resuelve desde el contenedor (no desde un scope) **no lo cierra el contenedor**. Ciérralo tú.
- Nada que necesite `await` se puede aplazar.
- Solo funciones sin argumentos. Con varios registros recibes el primero.

La clase sigue sin importar nada de `di`: `Payment(lambda: FakeGateway())` funciona a mano. Esto retrasa la creación del objeto, no la importación de su módulo.

## Cierre de recursos

Todo lo que el contenedor crea y tiene un método `close()` o `aclose()` se cierra con su dueño, en **orden inverso al de creación**.

| Creado como | Lo cierra |
|---|---|
| Singleton, o un transient dentro del constructor de un singleton | `container.close()` |
| Scoped, o un transient resuelto en un scope | `scope.close()` |
| Transient resuelto directamente desde el contenedor | tú |
| `.instance(obj)` | `container.close()`, aunque nunca se haya resuelto |

Usa `.externally_owned()` para lo que cierras tú o compartes con otro:

```python
import sys
from io import TextIOBase

container = Container()
container.register(For(TextIOBase).instance(sys.stdout).externally_owned())
container.close()
print("stdout is still open")
```

Si la construcción de un objeto **falla**, lo que se había creado para él se cierra en el momento, así que reintentar no acumula conexiones. Los singletons y scoped se conservan, porque otros pueden usarlos. Las fábricas que entregan objetos ajenos necesitan [una precaución](#fábricas-que-devuelven-algo-que-no-es-suyo). La excepción: algo que solo se cierra con `await`, creado por un `resolve` síncrono, espera hasta `aclose()`.

El contenedor y el scope son gestores de contexto. Si un `close()` falla, los demás se ejecutan igual y al final se lanza un `ExceptionGroup`. El contenedor no hace `commit` ni `rollback`.

### Fábricas que devuelven algo que no es suyo

> **Regla:** si una fábrica devuelve un objeto que otro creó y va a cerrar, regístrala con `.externally_owned()`.

El contenedor da por hecho que lo que devuelve una fábrica es nuevo y que le toca cerrarlo. Con una fábrica `transient` que entregue un objeto compartido, un fallo al construir quien lo pedía **cierra el objeto compartido en el momento**, y deja de funcionar para todos los demás.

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

Sin `.externally_owned()`, el mismo código imprime `shared client closed` antes que `service down`.

| Lo que devuelve la fábrica | ¿Necesita `.externally_owned()`? |
|---|---|
| Un objeto nuevo | No. El contenedor debe cerrarlo |
| Un objeto de módulo o de terceros (un cliente compartido, un pool) | **Sí** |
| Un singleton de este contenedor, o un scoped del scope actual | No. El contenedor sabe que es prestado |
| Un objeto de otro contenedor | **Sí** |

Vale igual para las fábricas `async`. A una fábrica `singleton` o `scoped` no le afecta un fallo posterior, pero sí cierra lo que devolvió cuando se cierra el contenedor o el scope, así que la regla también se aplica.

## Async

Las fábricas pueden ser `async def`. Las clases no cambian, porque `__init__` no puede ser asíncrono.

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

- Si algo de la cadena tiene una fábrica async, usa `resolve_async`. `resolve` falla aunque el objeto ya exista, para que el resultado no dependa del orden de las llamadas.
- Las tareas que piden a la vez el mismo singleton o scoped reciben el mismo objeto.
- Las dependencias se crean una detrás de otra.
- `aclose()` espera a lo que lo necesita y llama a `close()` en el resto. `close()` con recursos asíncronos pendientes lanza `TypeError` **sin cerrar nada**.
- Un contenedor con fábricas async debe usarse desde un solo *event loop*.

## Tests

`override` sustituye registros dentro de un bloque:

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

- Sin nombre sustituye todos los registros del servicio; con `.named(...)`, solo ese.
- Los singletons se construyen de nuevo dentro del bloque y se cierran al salir.
- Dentro del bloque no se puede llamar a `register` ni a `close`.
- Los scopes y las funciones aplazadas solo funcionan en el bloque donde se crearon.
- No es seguro mientras otros hilos o tareas usan el contenedor.

Las clases también se pueden probar sin contenedor: llama al constructor con objetos falsos.

## Verificadores de tipos

El paquete está tipado: `resolve(Repository)` se ve como un `Repository`, y `For(Repository).implemented_by(EmailSender)` se señala antes de ejecutar.

| Verificador | Configuración |
|---|---|
| `pyright` (y Pylance en VS Code) | Ninguna |
| `mypy` | Desactivar `type-abstract` |

`mypy` rechaza pasar un `ABC` o un `Protocol` donde espera `type[T]`, que aquí es código correcto (`error: Only concrete class can be given...`). Desactiva esa comprobación en tu `pyproject.toml`:

```toml
[tool.mypy]
disable_error_code = ["type-abstract"]
```

Para comprobar el propio contenedor, desde la carpeta del proyecto:

```bash
uvx pyright
```

## Buenas prácticas

- Registra todo en una única raíz de composición.
- Llama a `validate()` al arrancar o en un test.
- Llama a `resolve` solo en el punto de entrada (el objeto de la aplicación, o un controller por petición). No pases el contenedor a tus clases.
- Depende de abstracciones donde esperes cambiar de implementación; en el resto, las clases concretas están bien.
- Usa un scope por unidad de trabajo.

## Limitaciones

- De un `Protocol` solo se comprueban los métodos: ni atributos, ni tipos de parámetros o de retorno.
- Con un `ABC`, Python solo comprueba que existan los métodos abstractos, no sus parámetros ni si son async.
- No se comprueban los argumentos de tipo de los genéricos (`Repository[int]`).
- Un parámetro del constructor no puede pedir una implementación por nombre.
- Una clase no puede envolver a otra del mismo servicio (decorador): se detecta como ciclo.
- El registro por paquete es la única convención; lo demás se registra a mano.
