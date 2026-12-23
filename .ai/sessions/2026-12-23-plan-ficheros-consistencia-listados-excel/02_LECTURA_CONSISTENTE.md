# Lectura consistente en el volcado: PLAN + AUDIT_PLAN (util_bbdd 9.10.0, web 3.14.0)

Marco común: [00_PLAN_GENERAL.md](00_PLAN_GENERAL.md). Diseño, motores y fuentes: [borrador del ADR](02_ADR_BORRADOR_lectura_consistente.md).

# PLAN

## Objetivo

Que se pueda pedir un volcado en el que todas las tablas correspondan al mismo instante del origen.

**Requisito**: tema 1 publicado, al menos S2.

## Cómo se lee hoy

| Lectura | Dónde | Conexión |
|---|---|---|
| Tabla completa y su muestra | `dump/orchestrator.py:1528` | Una por tabla |
| Mínimo y máximo de la PK | `dump/orchestrator.py:1595` | Otra |
| Muestra para el tamaño de lote, con rangos | `dump/orchestrator.py:1624` | Otra |
| Cada rango | `dump/orchestrator.py:1633` | Una por rango, a la vez |
| `COUNT(*)` | `dump/orchestrator.py:2278` | Otra, antes de leer |
| Comprobar si un texto cabe | `dump/orchestrator.py:1399` | Otra, solo al planificar |
| Copia dentro del servidor | `dump/_server_copy.py:77` | La del **destino** |

- El paralelo reparte tablas en hilos (`dump/orchestrator.py:1791`).
- La lectura va adelantada en otro hilo (`dump/_source_reader.py:84`), pero sobre la misma conexión.
- `dump/` no cambia el aislamiento en ningún sitio.
- La guía ya avisa del problema: «No hay una foto única del origen», en `docs/guides/dump_guide.md`.

**Prueba hecha**: con SQLite y una escritura entre dos tablas, el volcado da `success`, `row_difference = 0` y una fila huérfana en el destino.

## Historias

### Librería

| ID | Historia |
|---|---|
| H1 | `DumpConfig.read_consistency` (`"off"` o `"snapshot"`), junto a las opciones de `dump/_models.py:226-259` |
| H2 | `dump/_source_snapshot.py`: abre la foto, entrega conexiones de lectura y la cierra. Con `"off"` hace lo mismo que hoy |
| H3 | Todas las lecturas de la tabla anterior piden su conexión a H2 |
| H4 | Modo compartido en PostgreSQL. Bloquea las tablas en `ACCESS SHARE` antes de fijar la foto y cuenta la conexión extra al calcular los hilos |
| H5 | Modo de conexión única en MySQL, MariaDB, SQL Server, Oracle y SQLite. Baja a una tabla y un rango |
| H6 | Error `DUMP_CONSISTENT_READ_UNAVAILABLE`, con motor y motivo, antes de tocar el destino |
| H7 | `plan()` avisa: se leerá de una en una (`CONSISTENT_READ_SERIALIZED`) o hay tablas que no son InnoDB (`CONSISTENT_READ_NON_TRANSACTIONAL`) |
| H8 | El resultado y el Excel dicen si se aplicó y en qué modo. `server_copy` gana el valor `"consistent_read"` |
| H9 | ADR-007 en `docs/adr/`, `docs/api/dump.md` y la guía, con la alternativa del *database snapshot* |

### Web

| ID | Historia |
|---|---|
| H10 | Opción en la vista previa del volcado, con su explicación. Pasa por `backend/app/integrations/util_bbdd/dump.py:132` |
| H11 | Textos de los avisos nuevos y del modo aplicado en el resultado. OpenAPI, ayuda en español e inglés y ADR-009 |

La web no decide nada: muestra lo que diga `plan()`.

## Fases

| Fase | Contenido | Puerta |
|---|---|---|
| F0 | Prueba en rojo en los seis motores: escritura entre dos tablas y entre dos rangos. Medida de partida | Falla por la fila huérfana |
| F1 | H1, H2, H3 y H6, con `"off"` | Suite en verde y mismo SQL que hoy |
| F2 | H4 y H5 | La prueba de F0 pasa con `"snapshot"` |
| F3 | H7 y H8. Medida de rendimiento | **Te enseño los números y decides C-3 y C-4** |
| F4 | H9, AUDIT_CODE y publicación de la 9.10.0 | Tu confirmación |
| F5 | H10 y H11. Web 3.14.0 | Suites, E2E y tu confirmación |

## Rendimiento: qué se pregunta y cómo se mide

| Pregunta | Qué se compara |
|---|---|
| ¿Cuesta algo con la opción apagada? | 9.9.2 frente a 9.10.0 con `"off"`. Esperado: nada |
| ¿Cuánto cuesta la foto en sí? | `"off"` frente a `"snapshot"`, una tabla cada vez, en los cinco servidores |
| ¿Cuánto se pierde al no poder ir en paralelo? | `"off"` con 4 tablas frente a `"snapshot"`, en MySQL, MariaDB, SQL Server y Oracle |
| ¿Se conserva el paralelo en PostgreSQL? | `"off"` y `"snapshot"`, ambos con 4 tablas |
| ¿Cuánto se pierde sin copia en el servidor? | `"auto"` frente a `"snapshot"` en el mismo servidor |

Banco actual, varias tablas de tamaño desigual, tres repeticiones y mediana. Se mide en fases cortas y sin otra carga. No se da ninguna cifra por adelantado.

## Criterios de aceptación

- Con `"snapshot"`, ninguna escritura posterior a la foto aparece en el destino, en los seis motores.
- Con `"off"`, el SQL enviado y el resultado no cambian.
- Si se pierde la conexión de la foto, las tablas pendientes quedan en `error`. **Nunca** se vuelve a conectar en silencio.
- SQL Server sin `ALLOW_SNAPSHOT_ISOLATION`: error con el nombre de la opción. La librería no la activa.
- Tras un error, una cancelación o un final normal no queda ninguna transacción abierta en el origen.
- `row_difference` no da diferencias por escrituras en el origen.

## Pruebas

- **Unitarias** (SQLite): todas las lecturas pasan por H2, orden de apertura y cierre, avisos y errores.
- **Integración**: la de F0 en cada motor, fallo a mitad de tabla, cancelación, conexión cortada, tabla MyISAM y origen y destino en el mismo servidor.
- **Web**: la opción llega a la librería; textos en los dos idiomas; E2E de la vista previa.

## Compatibilidad

MINOR. Campo nuevo con el comportamiento actual por defecto y un valor nuevo en `server_copy`. Quien lo compare con una lista cerrada debe añadirlo, y se dice en el CHANGELOG.

# AUDIT_PLAN

## Contraste con el código y la documentación

| Afirmación | Resultado |
|---|---|
| Cada tabla usa su conexión | **Confirmado**: cinco `source_engine.connect()` en `dump/orchestrator.py`, más el recuento |
| No hay aviso para el usuario | **Falso, corregido**: la guía de volcado ya lo tiene. La prueba demuestra que falta decir que sin FK no se nota |
| `row_difference` delata el problema | **Falso, corregido**: en la prueba da `0`, porque recuento y lectura de cada tabla son casi seguidos |
| Se puede reutilizar `executors/_read_only.py` | **Descartado**: pone solo lectura, pero no fija el instante en PostgreSQL ni SQL Server |
| SQLAlchemy admite `SNAPSHOT` en SQL Server | **Confirmado** en la 2.1.10 instalada |
| Oracle necesita permisos | **Corregido**: solo con `AS OF SCN`. `SET TRANSACTION READ ONLY` no los pide |
| En PostgreSQL basta con bloquear las tablas al tomar la foto | **Corregido**: la documentación exige bloquear antes de la primera lectura |
| Leer con una sola conexión basta | **Incompleto, corregido**: `_read_chunks` (`dump/_source_reader.py:22`) no cierra el cursor. Si una tabla falla a mitad, la siguiente encontraría la conexión ocupada. H5 debe cerrarlo |

## Riesgos

| Tipo | Riesgo | Mitigación |
|---|---|---|
| Datos | Un `TRUNCATE` en PostgreSQL deja ver la tabla vacía sin error | Bloqueo `ACCESS SHARE` antes de fijar la foto (H4) y prueba |
| Datos | Tablas MyISAM fuera de la foto | Aviso en el plan; el tipo de tabla se lee desde `metadata/` (ADR-003) |
| Origen | La transacción larga retiene *undo*, versiones o filas muertas | Opción apagada, aviso en la pantalla y en la guía |
| Origen | En MySQL y PostgreSQL, un `ALTER` del origen espera al final del volcado | Se documenta |
| Funcional | Oracle: `ORA-01555` en volcados largos | Tabla en `error` con causa y solución |
| Funcional | PostgreSQL con tiempo máximo de inactividad en transacción cierra la conexión que guarda la foto | Se detecta. Si basta con desactivarlo solo en esa sesión, se hace (**PENDIENTE DE VERIFICAR** en F0) |
| Funcional | SQLite con origen y destino en el mismo fichero: el lector bloquea al que escribe | Error al planificar |
| Funcional | SQL Server con origen y destino en la misma base: desactivar constraints es DDL y puede tumbar la foto | Prueba específica en F0; si falla, error al planificar |
| Técnico | Un error de SQL en PostgreSQL invalida su transacción | Cada tabla importa la foto en su propia transacción |
| Rendimiento | Pérdida del paralelo en cinco motores | Se mide y decides tú (C-3) |

## Simplificaciones aplicadas

- Un solo valor (`"snapshot"`), no uno por mecanismo: el motor decide.
- Sin `AS OF SCN`, sin bloqueo global en MySQL y sin réplicas.
- El recuento de la vista previa de la web no entra: es de otro momento y solo informa.

## Decisiones

| ID | Decisión | Recomendación |
|---|---|---|
| C-1 | Opcional o por defecto | **Opcional** |
| C-2 | Si no se puede garantizar | **Error** antes de tocar el destino |
| C-3 | Una tabla cada vez en cinco motores | **Aceptarlo**, con la medida delante |
| C-4 | `AS OF SCN` en Oracle | **No ahora** |
| C-5 | Sin copia dentro del servidor con esta opción | **Sí** |

## Veredicto: GO_CONDICIONAL

Condiciones: aprobar el ADR, responder C-1 a C-5 y cerrar en F0 los tres puntos por verificar: tiempo máximo en PostgreSQL, SQL Server en la misma base y *database snapshot*.
