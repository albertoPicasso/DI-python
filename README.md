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

El servicio puede ser una clase normal, un `ABC` o un `Protocol`.

Si un servicio se registra dos veces, **gana el primer registro** y el segundo se ignora sin error.

### Qué recibe cada parámetro

Por orden de prioridad:

1. Si el tipo está registrado, se resuelve.
2. Si no, y el parámetro tiene valor por defecto, se usa ese valor.
3. Si no, y es `X | None` u `Optional[X]`, recibe `None`.
4. Si no, se lanza `ResolutionError`.

Los parámetros `*args` y `**kwargs` se ignoran. Las anotaciones escritas como texto (`"Repository"`) se convierten en la clase real.

### Ciclos de vida

```python
container.resolve(Service) is container.resolve(Service)  # True si es singleton
```

Un singleton conserva las dependencias que recibió al crearse, aunque estén registradas como transient.

La creación de singletons está protegida con un candado (`RLock`), así que se crean una sola vez aunque varios hilos los pidan a la vez.

### Errores

`register` lanza `RegistrationError` si la implementación no cumple el servicio:

- con un `ABC` o una clase, no hereda de él o le faltan métodos abstractos
- con un `Protocol`, le falta un método, no acepta las mismas llamadas o no coincide en `async`

`ResolutionError` indica por qué no se puede construir algo, con la cadena de dependencias:

- el servicio pedido o una dependencia no están registrados
- un parámetro no tiene anotación de tipo
- una anotación nombra un tipo que no existe
- hay una dependencia circular (`A → B → A`)

`container.validate()` revisa todos los registros sin crear ningún objeto. Conviene llamarlo al arrancar.

## Dónde llamar a `resolve`

Solo en el punto de entrada, sobre la raíz del grafo (una `App`, o el controller de cada petición web). No pases el contenedor a tus clases para que resuelvan dentro: sus dependencias dejarían de verse en el constructor.

## Limitaciones

- De un `Protocol` solo se comprueban los métodos: ni los atributos ni los tipos.
- En los genéricos no se comprueba el argumento de tipo (`Repository[int]`).
- No hay registro por convención: cada servicio se registra a mano.
- No hay ciclo de vida *scoped* (por petición).
- No libera recursos: no llama a `close` ni a nada parecido.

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
| `application/` | casos de uso y puertos (`Notifier`) |
| `infrastructure/` | repositorios en memoria y avisos por consola |
| `presentation/` | controllers y `App`, la raíz del grafo |
| `composition.py` | registro en el contenedor |
| `__main__.py` | arranque, con un solo `resolve` |

El dominio no depende de las otras capas ni del contenedor. Para cambiar una implementación, por ejemplo guardar en una base de datos, se escribe la clase nueva y se cambia su línea en `composition.py`.

## Estructura y tests

```
di/
├── container.py      registro y resolución
├── registration.py   For y Lifestyle
├── checks.py         comprobación de implementaciones
└── errors.py         RegistrationError y ResolutionError
```

```bash
python3 -m unittest
```
