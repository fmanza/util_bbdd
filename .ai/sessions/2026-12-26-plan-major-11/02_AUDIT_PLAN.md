# AUDIT_PLAN: versión MAJOR 11.0.0

**Resultado: GO_CONDICIONAL.** Los cinco cambios son viables. Las decisiones D-1 a D-6 (apartado 7 del [plan](01_PLAN.md)) están tomadas. Para implementar hace falta
repetir las reproducciones sobre la última 10.x publicada. **Implementado y publicado en la 11.0.0** (2026-12-27); lo que sigue es la revisión previa.

**Aprobado el 2026-12-26**, D-1 a D-6 según lo recomendado. Queda como condición resolver el vaciado de `dump` en SQLite (apartado 2.1) y repetir las
reproducciones sobre la última 10.x.

**Ampliado el mismo día con M-5**, por decisión del usuario en la sesión de 6B a 6F. Su revisión está en el apartado 8. D-5 y D-6, aprobadas también.

## 1. Qué se ha comprobado

Todo sobre `71cde35a`, en una copia temporal. Los guiones que cita (`scripts/`) no se publican.

| Comprobación | Resultado |
|---|---|
| Engine de SQLite con las claves activas: sync, async y en memoria | Activas en los tres |
| `BulkCrud`: huérfana y cascada | Rechaza la huérfana; al borrar el padre se borran sus 2 hijas |
| Pruebas de `bulk` con las claves activas en todos los Engine | 2012 correctas, 0 fallos |
| Volcado de autorreferencia y de ciclo, **sin** adaptar `dump` | Fallan: 0 filas nuevas |
| Los mismos, con `dump` adaptado | Correctos, con y sin `truncate_target` |
| Pruebas de `dump` con las claves activas y sin adaptar | 639 correctas, 2 fallos |
| Pruebas de `dump` con el prototipo completo | 630 correctas, **11 fallos** (apartado 2) |
| Huella: el origen gana una columna que el destino tenía | Hoy no cambia; con el prototipo, sí |
| TLS como error: pruebas de conexión | 1269 correctas, 17 fallos: 14 fijan el aviso o aceptan esas combinaciones, y 3 son del cambio de SQLite |
| Clase del error con un puerto cerrado | PostgreSQL, MySQL, MariaDB y Oracle: como dice el plan |

## 2. Lo que la revisión cambió en el plan

1. **El vaciado perdía una protección.** Al apagar las claves durante todo el volcado, `dump/_cleanup.py` deja de ver que hay tablas hijas fuera del volcado y las deja
   huérfanas. Son 6 de los 11 fallos y reabriría DP-1. El plan exige ahora que el vaciado use el estado anterior.
   **Este punto está sin resolver en el prototipo**: es el de más riesgo de la 11.0.0.
2. **Los otros 5 fallos** son pruebas que fijan el comportamiento que se cambia: claves apagadas en SQLite, sin gestión de constraints, y la huella.
3. **El Engine escondía el código del error de TLS** y `build_conn_params()` no lo detectaba. Añadidos a M-2.
4. **M-4 no es cambiar una línea**: el mismo bloque recoge errores que no son de conexión.
5. **Reabrir un manager cerrado se quedó fuera.** La auditoría decía que el sync da error. Solo es cierto para las consultas: sus metadatos y su Engine sí funcionan
   tras `close()`, y una prueba lo fija.

## 3. Riesgos

| Riesgo | Gravedad | Mitigación |
|---|---|---|
| M-1: `BulkCrud` borra en cascada en SQLite sin que nadie lo espere | **Alta**: son datos | Primer punto de la guía de migración y del `CHANGELOG`; es lo que ya hacen los demás motores |
| M-1: `dump` deja huérfanas en tablas que no se vuelcan | **Alta** | Resolver el punto 2.1 antes de activar las claves; pruebas con `CASCADE`, `SET NULL` y `SET DEFAULT` |
| M-1: el Engine queda con las claves apagadas tras un fallo | Media | Encenderlas al devolver cada conexión; pruebas con error y con cancelación |
| M-1: otro hilo usa el mismo Engine durante el volcado | Media | Mismo límite que MariaDB hoy: documentarlo |
| M-2: conexiones guardadas que dejan de funcionar | Media | Aviso desde la 10.2.0; recuento previo en la web |
| M-3: huellas de 10.x que no coinciden | Baja: no se escribe nada | Nota en la guía |
| M-4: código que solo captura `DatabaseConfigurationError` | Media | Paso intermedio en la 10.8.0 |

## 4. Dependencias con otros planes

- **Parte 1 de la 10.8.0** (columnas `INVISIBLE` de Oracle): al leer más columnas, la huella de `dump` y la de `BulkPreview` cambian para esas tablas, y las dos prometen
  estabilidad entre versiones menores. No lo considero motivo de MAJOR: la fórmula es la misma y lo que cambia es el catálogo leído. Hay que decirlo en su `CHANGELOG`.
- **Parte 2 de la 10.8.0** toca `dump/_constraints.py` y `dump/orchestrator.py`, igual que M-1 y M-3: no hacerlas a la vez.
- **Los avisos previos solo estarán en una versión**, la 10.8.0: quien salte de la 10.7.0 a la 11.0.0 no los verá. La guía de migración tiene que bastar por sí sola.
- **Parte 1** cambia `sync_mgr.py`, donde va el paso 1 de M-4: por eso va en ella.
- El plan de funciones de vistas (`migrate`) no necesita MAJOR.

## 5. Simplificaciones

- Sin parámetro para apagar las claves: basta el evento de SQLAlchemy.
- Sin prefijo de versión en la huella: el error actual ya lleva a repetir la vista previa.
- Nada se retira solo por limpieza. Una MAJOR con cinco cambios es fácil de adoptar.

## 6. Vuelta atrás

Los commits de M-2, M-4 y M-5 se revierten solos. En M-1, primero el del Engine y después el de `dump`. No hay migraciones ni cambios en datos guardados, pero **las filas que
se borren en cascada no se recuperan** volviendo a la 10.x.

## 7. Sin comprobar

- La suite completa y `mypy` con el prototipo: solo los paquetes afectados, por la memoria del equipo.
- M-2 contra un servidor con TLS: se ha comprobado que el error salta antes de conectar, no más.
- M-4 en SQL Server.
- El paso intermedio de M-4 (`PoolOpeningError`): probado en la sesión de 6B a 6F, no aquí.
- La web con el prototipo, y cuántas conexiones guardadas tienen `tls_ca` sin un modo válido. No he mirado sus datos.
- El rendimiento de `PRAGMA foreign_key_check` con tablas grandes.

## 8. Revisión de M-5

| Comprobación (manager síncrono) | Resultado con el prototipo |
|---|---|
| `INSERT`, con y sin pool, e `INSERT … RETURNING` | Guardado en PostgreSQL 17 y MariaDB 11.4; también con el driver de MySQL (PyMySQL) contra MariaDB |
| `SELECT` y luego `INSERT`; fallo y luego `INSERT` | Guardado |
| Cambios pendientes del usuario y su `rollback()` | Se respetan: no queda nada guardado |
| `INSERT` con `read_only=True` | No se guarda, como hoy |
| `BEGIN`, dos `INSERT` y `COMMIT` o `ROLLBACK` | Se guardan los dos o ninguno |
| Pruebas unitarias de ejecutores, managers y consultas | 844 correctas, 0 fallos |

**Lo que la revisión cambió**
1. **La regla «confirmar solo si la llamada abrió la transacción» no bastaba**: un `SELECT` anterior dejaba la transacción abierta. Por eso cada llamada cierra también la de sus lecturas.
2. **El `BEGIN` del usuario se confirmaba al momento** y su `ROLLBACK` ya no deshacía nada. Lo detectaron dos pruebas existentes; se resolvió reconociendo esas sentencias.

**Riesgos**

| Riesgo | Gravedad | Mitigación |
|---|---|---|
| Quien confiaba en no confirmar para descartar escrituras ahora las guarda | **Alta**: son datos | Aviso en el log desde la 10.8.0 y primer punto de la guía, junto a la cascada de M-1 |
| Con PyMySQL y sin pool, un `INSERT … RETURNING` pendiente del usuario no se detecta y se confirmaría | Media | Documentarlo: el driver no lo informa |
| `SELECT … FOR UPDATE` deja de retener el bloqueo sin `BEGIN` | Media | Guía de migración |
| Un `BEGIN` dentro de un bloque de Oracle o SQL Server (`BEGIN … END`) no abre transacción | Media | Reconocerlo solo como sentencia de transacción en los motores donde lo es. El prototipo no lo distingue |

**Sin comprobar**: las consultas con nombre (`_execute_resolved`, D-5), que el prototipo no cambia; el manager asíncrono, un servidor MySQL, Oracle, SQL Server y HSQLDB; el `commit()` que falla, el plazo y la cancelación. SQLite ya guardaba y no cambia.
