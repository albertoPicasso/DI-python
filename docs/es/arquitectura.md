# Arquitectura

[Documentación](../README.md) · [Guía](guia.md) · [Referencia](referencia.md) · **Arquitectura** · [English](../en/architecture.md)

Para quien mantenga o amplíe el contenedor.

## Módulos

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

| Archivo | Responsabilidad |
|---|---|
| `di/registration.py` | `For` y `Lifestyle`: datos con una interfaz fluida |
| `di/container.py` | registro, resolución, análisis del grafo, `validate`, `override` |
| `di/scope.py` | `Scope`, una vista del contenedor con su propio `Lifetime` |
| `di/lifetime.py` | instancias guardadas, candados y cierre |
| `di/checks.py` | ¿una implementación cumple un servicio? |
| `di/scanning.py` | `Classes`: registro por paquete |
| `di/errors.py` | las dos excepciones |

## Estado de un contenedor

| Atributo | Contenido |
|---|---|
| `_registrations` | `{servicio: [registros]}`; el primero es el que se usa por defecto |
| `_root` | el `Lifetime` de los singletons |
| `_analysis` | caché: ¿construir este registro necesita `await`? |
| `_plans` | caché: qué recibe cada constructor, para leer las firmas una sola vez |
| `_overridden` | pila con lo que apartó cada override activo |
| `_loop` | *event loop* al que pertenecen los grafos async |

La clave de un registro es el objeto tipo exacto, así que `Repo`, `Repo[int]` y `Repo[str]` son servicios distintos.

## Registro

1. Los escaneos de `Classes` se expanden en objetos `For`, saltando lo ya registrado.
2. Cada `For` se copia y se comprueba.
3. Se construye un diccionario nuevo y se sustituye de golpe, así que un fallo deja el contenedor intacto.
4. Se sustituyen las dos cachés.
5. Las instancias registradas como propias se anotan para cerrarlas.

## Resolución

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

En ese diagrama, *analyse the graph* recorre **todo el grafo antes de construir nada**. Así los registros que faltan y los ciclos se detectan sin efectos secundarios, y dos tareas async no pueden bloquearse esperando cada una el candado de la otra dentro de un ciclo.

Las dependencias cautivas se detectan al construir, porque dependen de dónde empezó el `resolve`.

### Lectura de un constructor

`_arguments` es el único sitio que convierte una firma en dependencias, con `inspect.signature(target, eval_str=True)`. Lo comparten `resolve` y `validate`, así que aplican las mismas reglas.

### Scope y dueño

`_resolve` lleva dos ciclos de vida:

- `scope`: de dónde salen las instancias scoped. Un singleton se construye con `scope=None`, y eso es lo que impide una dependencia cautiva.
- `owner`: quién cierra los transient creados por el camino.

### Dependencias aplazadas

Para `Callable[[], X]`, `_provider` devuelve una *closure* que recuerda el registro de `X`, el scope del consumidor y la raíz actual. Llamarla ejecuta `_resolve`. La comprobación de cautivas se hace al **crear** la función, así que un singleton falla al resolver y no en la primera llamada.

El análisis también recorre estas aristas (los ciclos y los registros que faltan siguen siendo errores), pero nunca hacen que el consumidor necesite `await`.

## Concurrencia

- Cada `Lifetime` tiene un candado de hilos reentrante, tomado mientras se construye un singleton o un scoped. Lo ya construido se lee sin él, así que solo se publica cuando está anotado del todo.
- El camino async usa un `asyncio.Lock` por registro y ciclo de vida, así que los servicios sin relación se construyen a la vez.
- Lo que no necesita `await` va por el camino síncrono, también dentro de `resolve_async`.
- `register` y `override` están pensados para el arranque y los tests, no para uso concurrente.

## Cierre

`Lifetime` recuerda los objetos que se pueden cerrar por identidad, así que un objeto entregado dos veces se cierra una. Al cerrar toma la lista, se marca como cerrado y la recorre al revés. Un objeto construido mientras se cerraba su ciclo de vida se cierra de inmediato y el `resolve` falla.

Mientras se construye algo, lo que va creando se guarda en un `Pending`. Si termina bien, su ciclo de vida lo adopta; si falla, se cierra en orden inverso, saltando lo que solo era prestado.

Un objeto que ya pertenece a un ciclo de vida más largo no se vuelve a tomar. Así una fábrica puede entregar un recurso compartido sin que un scope lo cierre.

## Decisiones de diseño

| Decisión | Motivo |
|---|---|
| Registro manual, sin decoradores | las clases no dependen del contenedor |
| Inyección por constructor a partir de las anotaciones | las dependencias se ven en la firma |
| Gana el primer registro | valor por defecto predecible, como en Castle |
| Se admiten `ABC` y `Protocol` | herencia o estructura, según prefiera cada proyecto |
| El registro por paquete exige herencia | comparar por la forma recogería clases sin relación |
| Sin `commit` ni `rollback` | las transacciones son cosa de la aplicación |
| `Callable[[], X]` para aplazar | tipo estándar, explícito, sin objetos proxy |

## Trabajar en el código

```bash
python3 -m unittest
```

```bash
python3 -m example_ddd
```

Los tests usan solo `unittest` y están agrupados por funcionalidad en `tests/`. Para añadir una regla sobre lo que recibe un parámetro, cambia `_argument` en `di/container.py`: la recogen `resolve`, `validate` y el análisis async.
