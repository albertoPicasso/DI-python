# di

Contenedor de inyección de dependencias para Python, al estilo de Castle Windsor. Solo usa la librería estándar.

Requiere **Python 3.12 o superior**.

Documentación técnica completa, en [español](docs/es/guia.md) y en [inglés](docs/en/guide.md): [índice](docs/README.md).

## Uso rápido

```python
from abc import ABC, abstractmethod

from di import Container, For


class Repository(ABC):
    @abstractmethod
    def get(self) -> str: ...


class SqlRepository(Repository):
    def get(self) -> str:
        return "dato de SQL"


class Service:
    def __init__(self, repository: Repository) -> None:
        self.repository = repository


container = Container()
container.register(
    For(Repository).implemented_by(SqlRepository),
    For(Service),
)

service = container.resolve(Service)
print(service.repository.get())  # dato de SQL
```

`Service` no sabe nada del contenedor: solo declara en su constructor lo que necesita.

## Cómo funciona

Hay dos pasos:

1. **Registrar**: se le dice al contenedor qué construir cuando se pida un servicio. Todavía no se crea nada.
2. **Resolver**: el contenedor lee las anotaciones del constructor, construye cada dependencia (y las dependencias de estas) y devuelve el objeto.

### Registro

| Registro | Significado |
|---|---|
| `For(Service)` | `Service` se implementa a sí mismo |
| `For(Repository).implemented_by(SqlRepository)` | al pedir `Repository` se construye `SqlRepository` |
| `.singleton()` | una sola instancia por contenedor (**por defecto**) |
| `.transient()` | una instancia nueva cada vez |
| `.scoped()` | una instancia por scope |
| `.using_factory(crear)` | el objeto lo construye una función |
| `.instance(objeto)` | se devuelve un objeto ya creado |
| `.depends_on(url="...")` | valores fijos para parámetros |
| `.named("sms")` | nombre para pedir esta implementación |
| `.externally_owned()` | el contenedor no la cierra |

El servicio puede ser una clase normal, un `ABC` o un `Protocol`, también genérico (`Repository[int]`). Con un `Protocol` la implementación no necesita heredar de él:

```python
from typing import Protocol

from di import Container, For


class Notifier(Protocol):
    def notify(self, message: str) -> None: ...


class ConsoleNotifier:  # no hereda de Notifier
    def notify(self, message: str) -> None:
        print(message)


container = Container()
container.register(For(Notifier).implemented_by(ConsoleNotifier))
container.resolve(Notifier).notify("hola")  # hola
```

### Fábricas, instancias y varias implementaciones

```python
from di import Container, For


class Config:
    def __init__(self, url: str) -> None:
        self.url = url


class Notifier:
    def __init__(self, sender: str) -> None:
        self.sender = sender


class Sms(Notifier):
    pass


class App:
    def __init__(self, notifiers: list[Notifier]) -> None:
        self.notifiers = notifiers


def create_notifier(config: Config) -> Notifier:
    return Notifier(config.url)


container = Container()
container.register(
    For(Config).instance(Config("smtp://local")),
    For(Notifier).using_factory(create_notifier),
    For(Notifier).implemented_by(Sms).named("sms").depends_on(sender="+34"),
    For(App),
)

print(container.resolve(Notifier).sender)         # smtp://local
print(container.resolve(Notifier, "sms").sender)  # +34
print(len(container.resolve(App).notifiers))      # 2
```

- Los parámetros de una fábrica se resuelven como los de un constructor, y su resultado se comprueba al crearlo.
- Con varios registros de un servicio, **gana el primero**. Los demás se piden por nombre o con un parámetro `list[Servicio]`. Repetir un nombre es un error.

### Registrar un paquete entero

```python
from di import Classes, Container

container = Container()
container.register(Classes.from_package("shop.payments").based_on(PaymentMethod))
```

Registra todas las clases concretas de `shop.payments`, subpaquetes incluidos, que **heredan** de `PaymentMethod`. Así, añadir una implementación es solo crear su archivo. Quien las necesite pide `list[PaymentMethod]` y elige:

```python
class Checkout:
    def __init__(self, methods: list[PaymentMethod]) -> None:
        self._methods = methods

    def pay(self, kind: str) -> None:
        next(m for m in self._methods if m.handles(kind)).pay()
```

- Cumplir un `Protocol` solo por la forma no basta: hay que heredar de él.
- `.transient()` y `.scoped()` se aplican a todas. Para cambiar solo una, regístrala además con `For`.
- El orden es por nombre de módulo y, dentro de él, por definición.
- Escanear importa los módulos del paquete, una sola vez, al registrar.

### Override para tests

```python
with container.override(For(Repository).implemented_by(FakeRepository)):
    service = container.resolve(Service)  # usa el falso
```

Sin nombre sustituye todos los registros del servicio; con `.named(...)`, solo ese. Dentro del bloque los singletons se crean de nuevo y se cierran al salir, así ninguno se queda con la dependencia sustituida. No se puede usar desde varios hilos a la vez, y cada scope solo sirve en el mismo bloque en que se abrió. Tampoco se puede cerrar el contenedor dentro.

### Qué recibe cada parámetro

Por orden de prioridad:

1. Si tiene un valor fijado con `depends_on`, lo recibe.
2. Si el tipo está registrado, se resuelve; si es `list[X]` y `X` lo está, recibe todas sus implementaciones; si es `Callable[[], X]` y `X` lo está, recibe una función que lo resuelve.
3. Si no, y el parámetro tiene valor por defecto, se usa ese valor.
4. Si no, y es `X | None` u `Optional[X]`, recibe `None`.
5. Si no, se lanza `ResolutionError`.

En `Annotated[X, ...]` se resuelve `X`. Los parámetros `*args` y `**kwargs` se ignoran, salvo los valores de `depends_on`, que sí llegan a `**kwargs`. Las anotaciones escritas como texto (`"Repository"`) se convierten en la clase real.

### Crear una dependencia al usarla

Si un constructor pide `Callable[[], X]`, recibe una función en lugar del objeto, y `X` no se crea hasta que se llama.

```python
from collections.abc import Callable

class Gateway:
    def charge(self, total: int) -> None:
        print(f"charged {total}")

class Checkout:
    def __init__(self, gateway: Callable[[], Gateway]) -> None:
        self.gateway = gateway

    def pay(self, total: int) -> None:
        if total > 0:
            self.gateway().charge(total)  # Gateway is created here

container = Container()
container.register(For(Gateway), For(Checkout))
container.resolve(Checkout).pay(10)
```

- Cada llamada es como un `resolve`: un singleton o un scoped devuelven el mismo objeto, y un transient uno nuevo.
- La función resuelve en el mismo scope donde se creó quien la recibe. Con ese scope cerrado, falla.
- Un singleton tampoco puede quedarse con algo `scoped` a través de una función.
- `validate()` comprueba también lo que crea la función, y los ciclos siguen siendo un error.
- No sirve para nada que necesite `await`.

La clase no importa nada del inyector. Esto retrasa la creación del objeto, no la importación de su módulo.

### Ciclos de vida

| Ciclo | Cuántas instancias | Úsalo para |
|---|---|---|
| Singleton | una por contenedor | configuración, pools, cachés |
| Scoped | una por scope | sesión de base de datos, unidad de trabajo |
| Transient | una cada vez | objetos sin nada que compartir |

Un singleton conserva las dependencias que recibió al crearse, aunque estén registradas como transient.

La creación de singletons y scoped está protegida con un candado (`RLock`), así que se crean una sola vez aunque varios hilos los pidan a la vez.

### Scopes

Un scope es una unidad de trabajo, como una petición web: lo registrado como `.scoped()` se crea una vez dentro de él.

```python
from di import Container, For


class Session:
    def close(self) -> None:
        print("sesión cerrada")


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
container.validate()

with container.scope() as scope:
    orders = scope.resolve(Orders)
    users = scope.resolve(Users)
    print(orders.session is users.session)  # True
# al salir: sesión cerrada
```

Un scoped solo se puede resolver desde un scope, y un singleton no puede depender de él, ni siquiera a través de un transient.

### Cierre de recursos

Al salir del scope se llama a `close()`, en orden inverso al de creación, en todo lo que creó y lo tenga. Cualquier método llamado `close` se considera de limpieza y se invoca sin argumentos. `container.close()` (o `with Container() as container`) hace lo mismo con los singletons.

Una instancia registrada con `.instance(...)` es del contenedor: se cierra aunque nunca se haya resuelto. Usa `.externally_owned()` si la cierras tú o la compartes con otro contenedor.

Si la construcción de un objeto falla, lo que se había creado para él se cierra en el momento. Por eso **una fábrica que devuelva un objeto ajeno** (un cliente o un pool compartido) **debe registrarse con `.externally_owned()`**: sin ello, un fallo puede cerrarlo para todos. [Detalle y ejemplo](docs/es/guia.md#fábricas-que-devuelven-algo-que-no-es-suyo).

Un transient resuelto directamente desde el contenedor no se guarda: cerrarlo es cosa de quien lo pide. El contenedor no hace `commit` ni `rollback`.

Si un `close()` falla, los demás se ejecutan igual y al final se lanza un `ExceptionGroup`. Después de cerrar, `resolve` lanza `ResolutionError`.

### Async

Las fábricas pueden ser `async def`. Las clases no cambian: un `__init__` no puede ser asíncrono.

```python
import asyncio

from di import Container, For


class Pool:
    async def close(self) -> None:
        print("pool cerrado")


class Repo:
    def __init__(self, pool: Pool) -> None:
        self.pool = pool


async def create_pool() -> Pool:
    return Pool()


async def main() -> None:
    container = Container()
    container.register(
        For(Pool).using_factory(create_pool),
        For(Repo).transient(),
    )
    async with container:
        async with container.scope() as scope:
            await scope.resolve_async(Repo)
    # al salir: pool cerrado


asyncio.run(main())
```

- Si algo de la cadena tiene una fábrica `async`, hay que usar `resolve_async`. `resolve` da error aunque el objeto ya esté creado, para no depender del orden de las llamadas.
- Solo cuenta como asíncrona una fábrica `async def`, también dentro de un `partial` o como `__call__`.
- Varias tareas que piden a la vez el mismo singleton o scoped reciben el mismo objeto.
- Las dependencias se crean una detrás de otra.
- `await container.aclose()`, `async with` y `await scope.aclose()` esperan a `aclose()` o `async def close()`, y llaman a `close()` en lo demás.
- `close()` con algún recurso asíncrono pendiente lanza `TypeError` sin cerrar nada.
- Un contenedor con fábricas asíncronas se usa desde un solo *event loop*.
- Con recursos asíncronos, usa `async with container.override(...)`.

### Errores

`register` lanza `RegistrationError` si la implementación no cumple el servicio:

- no es una clase que se pueda instanciar
- con un `ABC` o una clase, no hereda de él o le faltan métodos abstractos
- con un `Protocol`, le falta un método, no acepta las mismas llamadas o no coincide en `async`
- se mezclan `implemented_by`, `using_factory` e `instance`, o una instancia no es singleton
- `depends_on` nombra un parámetro que no existe
- se repite un nombre para el mismo servicio

`ResolutionError` indica por qué no se puede construir algo, con la cadena de dependencias:

- el servicio pedido o una dependencia no están registrados
- un parámetro no tiene anotación de tipo
- una anotación nombra un tipo que no existe
- no se puede inspeccionar el constructor (`For(dict)`)
- un scoped se pide sin scope, o un singleton depende de él
- una fábrica devuelve algo que no cumple el servicio
- `resolve` se usa con algo que necesita `await`
- hay una dependencia circular (`A → B → A`)

`container.validate()` revisa todos los registros sin crear ningún objeto. Conviene llamarlo al arrancar.

## Verificadores de tipos

Con `pyright` (o Pylance) no hay que configurar nada. `mypy` rechaza pasar un `ABC` o un `Protocol` como `type[T]`; desactívalo en tu `pyproject.toml`:

```toml
[tool.mypy]
disable_error_code = ["type-abstract"]
```

Para comprobar el contenedor: `uvx pyright`.

## Dónde llamar a `resolve`

Solo en el punto de entrada, sobre la raíz del grafo (el objeto principal de la aplicación, o el controller de cada petición web). No pases el contenedor a tus clases para que resuelvan dentro: sus dependencias dejarían de verse en el constructor.

## Limitaciones

- De un `Protocol` solo se comprueban los métodos: ni los atributos ni los tipos.
- En los genéricos no se comprueba el argumento de tipo (`Repository[int]`).
- El registro por paquete es la única convención; lo demás se registra a mano.
- Un parámetro no puede pedir una implementación por su nombre; solo `resolve` o `list[X]`.
- Una clase no puede envolver a otra del mismo servicio (decorador): se detecta como ciclo.

## Ejemplos

Desde la carpeta del proyecto:

```bash
python3 -m example_ddd    # aplicación con Clean Architecture y DDD
```

### `example_ddd`

```
presentation ──► application ──► domain ◄── infrastructure
```

| Carpeta o archivo | Contenido |
|---|---|
| `domain/` | entidades, value objects, reglas, repositorios y `PaymentMethod` |
| `application/` | casos de uso y puertos (`Notifier`, `UnitOfWork`) |
| `infrastructure/` | configuración, base de datos y sesión en memoria, repositorios, log y avisos |
| `presentation/` | controllers, la raíz del grafo en cada petición |
| `composition.py` | registro en el contenedor |
| `override_demo.py` | sustituye los avisos con `override`, como haría un test |
| `async_demo.py` | fábrica `async` y recurso compartido por dos tareas |
| `lifestyles.py` | muestra qué instancias se comparten y un registro erróneo |
| `__main__.py` | arranque: `validate()` y un scope por petición |

| Ciclo | En el ejemplo | Por qué |
|---|---|---|
| Singleton | `Database`, los avisos, `Settings` | los datos viven más que cualquier petición |
| Scoped | `Session`, `UnitOfWork`, repositorios | una transacción por petición |
| Transient | `ConsoleLog`, casos de uso, controllers | sin estado que compartir |

| Función | En el ejemplo |
|---|---|
| Instancia | `Settings`, y `sys.stdout` con `.externally_owned()` |
| Fábrica | `open_database` crea la `Database` a partir de `Settings` |
| Valor fijo | el remitente de `EmailNotifier`, con `depends_on` |
| Registro por paquete | los métodos de pago de `infrastructure/payments`; cada uno dice cuál atiende |
| Varias implementaciones | `PlaceOrder` recibe `list[Notifier]`; el de correo se pide también como `"email"` |
| `override` | `RecordingNotifier` guarda los avisos en vez de enviarlos |

El dominio no depende de las otras capas ni del contenedor. Para cambiar una implementación, por ejemplo guardar en una base de datos, se escribe la clase nueva y se cambia su línea en `composition.py`.

## Estructura y tests

```
di/
├── container.py      registro y resolución
├── registration.py   For y Lifestyle
├── scope.py          Scope
├── lifetime.py       instancias guardadas y cierre, síncrono y asíncrono
├── checks.py         comprobación de implementaciones
├── scanning.py       Classes: registro por paquete
└── errors.py         RegistrationError y ResolutionError
```

```bash
python3 -m unittest
```
