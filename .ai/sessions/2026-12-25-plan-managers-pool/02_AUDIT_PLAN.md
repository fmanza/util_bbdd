# Managers y pool: AUDIT_PLAN

**Resultado: GO_CONDICIONAL.** La solución está probada en un prototipo, fuera del repositorio. Para implementar hace falta:

1. ~~Tu respuesta a D-1, D-2, D-3 y D-4.~~ **Aprobado el 25 de diciembre de 2026: las cuatro, según lo recomendado.**
2. La 10.4.0 fusionada. Se repiten las reproducciones sobre ella antes de tocar nada.

## Decisiones

| Id | Decisión | Recomiendo | Alternativa |
|---|---|---|---|
| D-1 | Qué hace `read_only=True` si la conexión tiene cambios sin confirmar. Hoy los borra sin avisar | **Dar un error y no tocar nada**. Quien lo reciba confirma o deshace antes | Solo documentarlo: no se rechaza ninguna llamada, pero se siguen perdiendo datos |
| D-2 | Qué hacer en MariaDB síncrono y SQL Server, donde no se puede saber si hay cambios pendientes | **Dejarlo como está y documentarlo**: ahí la pérdida sigue siendo posible | En MariaDB, rechazar siempre que haya una transacción abierta. Es más seguro, pero basta un `SELECT` previo para que falle `read_only=True`. En SQL Server no sirve: fallaría siempre |
| D-3 | Si el Engine de SQLite comprueba las claves foráneas, como ya hace el gestor. Afecta a `BulkCrud` y a `dump` | **Documentarlo ahora y activarlas en la próxima MAJOR**, con `dump` adaptado. Hasta entonces, `BulkCrud` sigue aceptando filas huérfanas en SQLite. `lock_timeout` sí se arregla ya | Activarlas en esta versión: se rechazan las huérfanas, pero cambian borrados y volcados (ver abajo) |
| D-4 | Cuándo se publica. El borrador del bloque 6 ya usa la 10.7.0 | **Empezar en cuanto esté la 10.4.0, a la vez que los bloques 4 y 5, y usar el siguiente número libre al cerrar**. Siempre antes de la entrega 6E | Esperar a los bloques 4 y 5 y quedarse la 10.7.0: las entregas del bloque 6 se corren un número |

### Qué pasaría al activar ya las claves foráneas (D-3)

Medido con SQLite:

- **Borrar un padre con `ON DELETE CASCADE` mediante `BulkCrud` borraría también sus hijas, sin error.** Hoy no las toca. En la prueba, 200 filas.
- **Volcar a SQLite una tabla que se referencia a sí misma fallaría** y dejaría 0 filas. Hoy funciona.
- Fallarían 2 pruebas de `dump` de 612, y ninguna de las 1873 de `bulk`. La velocidad no cambia: 200 000 filas en 0,85 s y 0,84 s.
- `util_bbdd_web` lo notaría en sus cargas y volcados a SQLite.

## Qué se comprobó con el prototipo

| Comprobación | Resultado |
|---|---|
| Los seis casos y los tres añadidos | Corregidos, salvo las claves foráneas de FAC-1 (D-3) |
| 5 arranques a la vez | 1 pool, 0 sin cerrar, 5 tablas visibles |
| Primera tarea cancelada durante el arranque | Las demás siguen, con 1 pool |
| Mismo gestor en dos `asyncio.run()` | Funciona |
| `read_only=True` tras un `SELECT`, tras `commit()` y dos seguidas (MySQL y MariaDB async; en PostgreSQL, los casos principales) | Se acepta |
| Pruebas del área | 183 pasan, 4 fallan (las del apartado 3 del plan) y 1 se omite. Tras el último ajuste de `init()` solo repetí las 72 de los gestores: pasan |

## Riesgos funcionales

- **Rechazos nuevos sin cambios reales**: un `BEGIN` a mano sin escrituras y, en MySQL y MariaDB async, un `SELECT` seguido de un `SET`. El driver no los distingue. El error dirá qué hacer.
- **`close()` async puede esperar** a que termine el arranque en curso, como mucho lo que dure el plazo de conexión. Con `connect_timeout=0` no hay plazo. Hoy no espera, y por eso deja el pool abierto.
- **`close()` cambia de excepción** si falla el Engine: `DatabaseOperationError` en lugar de `RuntimeError`. Es lo documentado, y el error original queda en `__cause__`.

## Riesgos técnicos

- **Bloqueo consigo mismo**: `asyncio.Lock` y `threading.Lock` no se pueden tomar dos veces. `close()` y la creación del Engine no deben llamar a `init()` con el cerrojo ya tomado. Habrá una prueba con plazo para ello.
- **Gestores creados sin `__init__`**: seis ficheros de pruebas los construyen con `__new__`. `close()` no puede dar por hecho que el cerrojo existe.
- **Error compartido**: se relanza la misma excepción en varias tareas, y su traza se alarga. No afecta al resultado.
- **PostgreSQL**: una consulta más por llamada, solo si ya hay una transacción abierta. Sin ella no hay coste.
- **COR-09**: si varios hilos leen el catálogo a la vez por primera vez, cada uno puede repetir el diagnóstico de charset (8 consultas). Después se reutiliza.

## Simplificaciones

- El cerrojo async cubre solo arranque, cierre y Engine. Las consultas no se turnan.
- En COR-09 se copia lo que ya hace la variante async, sin cerrojos ni una caché por conexión.
- `connection_status` se corrige sin comprobar el servidor.
- No se añade un parámetro para las claves foráneas: se quedaría obsoleto en la próxima MAJOR.

## Orden y vuelta atrás

Orden: 1, 2, 3, 4, 5, 6 y 7. Solo el 2 depende de otro, el 1. El 3 y el 4 tocan `_catalog_executor.py`, así que van seguidos. Cada commit se puede revertir solo, salvo el 1, que exige revertir antes el 2. No hay cambios de datos ni de configuración.

## Sin probar

- **Oracle, SQL Server y HSQLDB**: por lectura del código y de los drivers. En Oracle me apoyo en `transaction_in_progress`.
- **COR-05 y COR-09 con motores reales**: solo con SQLite y drivers simulados.
- **La suite completa** con el prototipo: no la he pasado, por la memoria del equipo.
