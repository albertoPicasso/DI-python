# di

Contenedor de inyección de dependencias para Python, al estilo de Castle Windsor. Solo usa la librería estándar.

Requiere **Python 3.12 o superior**.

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

Si un servicio se registra dos veces, **gana el primer registro** y el segundo se ignora sin error.

### Qué recibe cada parámetro

Por orden de prioridad:

1. Si el tipo está registrado, se resuelve.
2. Si no, y el parámetro tiene valor por defecto, se usa ese valor.
3. Si no, y es `X | None` u `Optional[X]`, recibe `None`.
4. Si no, se lanza `ResolutionError`.

En `Annotated[X, ...]` se resuelve `X`. Los parámetros `*args` y `**kwargs` se ignoran. Las anotaciones escritas como texto (`"Repository"`) se convierten en la clase real.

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

Un transient resuelto directamente desde el contenedor no se guarda: cerrarlo es cosa de quien lo pide. El contenedor no hace `commit` ni `rollback`, y no admite `async def close()`.

Si un `close()` falla, los demás se ejecutan igual y al final se lanza un `ExceptionGroup`. Después de cerrar, `resolve` lanza `ResolutionError`.

### Errores

`register` lanza `RegistrationError` si la implementación no cumple el servicio:

- no es una clase que se pueda instanciar
- con un `ABC` o una clase, no hereda de él o le faltan métodos abstractos
- con un `Protocol`, le falta un método, no acepta las mismas llamadas o no coincide en `async`

`ResolutionError` indica por qué no se puede construir algo, con la cadena de dependencias:

- el servicio pedido o una dependencia no están registrados
- un parámetro no tiene anotación de tipo
- una anotación nombra un tipo que no existe
- no se puede inspeccionar el constructor (`For(dict)`)
- un scoped se pide sin scope, o un singleton depende de él
- hay una dependencia circular (`A → B → A`)

`container.validate()` revisa todos los registros sin crear ningún objeto. Conviene llamarlo al arrancar.

## Dónde llamar a `resolve`

Solo en el punto de entrada, sobre la raíz del grafo (el objeto principal de la aplicación, o el controller de cada petición web). No pases el contenedor a tus clases para que resuelvan dentro: sus dependencias dejarían de verse en el constructor.

## Limitaciones

- De un `Protocol` solo se comprueban los métodos: ni los atributos ni los tipos.
- En los genéricos no se comprueba el argumento de tipo (`Repository[int]`).
- No hay registro por convención: cada servicio se registra a mano.
- No hay fábricas, instancias ya creadas, valores fijos para parámetros, `override` ni `list[X]`.
- No admite cierre asíncrono.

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
| `domain/` | entidades, value objects, reglas y repositorios abstractos |
| `application/` | casos de uso y puertos (`Notifier`, `UnitOfWork`) |
| `infrastructure/` | base de datos y sesión en memoria, repositorios, log y avisos |
| `presentation/` | controllers, la raíz del grafo en cada petición |
| `composition.py` | registro en el contenedor |
| `lifestyles.py` | muestra qué instancias se comparten y un registro erróneo |
| `__main__.py` | arranque: `validate()` y un scope por petición |

| Ciclo | En el ejemplo | Por qué |
|---|---|---|
| Singleton | `Database`, `ConsoleNotifier` | los datos viven más que cualquier petición |
| Scoped | `Session`, `UnitOfWork`, repositorios | una transacción por petición |
| Transient | `ConsoleLog`, casos de uso, controllers | sin estado que compartir |

El dominio no depende de las otras capas ni del contenedor. Para cambiar una implementación, por ejemplo guardar en una base de datos, se escribe la clase nueva y se cambia su línea en `composition.py`.

## Estructura y tests

```
di/
├── container.py      registro y resolución
├── registration.py   For y Lifestyle
├── scope.py          Scope
├── lifetime.py       instancias guardadas y cierre
├── checks.py         comprobación de implementaciones
└── errors.py         RegistrationError y ResolutionError
```

```bash
python3 -m unittest
```
