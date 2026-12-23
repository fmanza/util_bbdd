# bulk: PLAN + AUDIT_PLAN (util_bbdd 9.5.0, web 3.9.0)

Origen: [INFORME_BULK.md](../2026-12-22-auditoria-modulos/INFORME_BULK.md). Marco común: [00_PLAN_GENERAL.md](00_PLAN_GENERAL.md).

# PLAN

## Objetivo

Que lo que hay en el fichero sea lo que se guarda, por cualquiera de las vías de escritura, y que un UPDATE normal no falle por la clave primaria.

## Fases

### F0. Pruebas en rojo

| Prueba | Dónde |
|---|---|
| Mismas filas por las tres vías de SQL Server (OPENJSON, `executemany`, tabla temporal u OPENJSON del UPDATE) y mismo resultado | `tests/integration/test_bulk_write_paths.py` (nuevo) |
| UPDATE de respaldo sin la PK en el `SET` | `tests/unit/bulk/` con SQLite: basta inspeccionar la sentencia |
| Contador de la PK con ids borrados, tabla nueva, truncada y vaciada con DELETE, en los 5 motores | `tests/integration/` |
| CSV y Excel con `01234`, `NA`, `True`, entero con vacíos y DECIMAL largo | `tests/unit/bulk/test_tabular_files.py` (nuevo), con SQLite; y una de extremo a extremo en la web |

Se cambian **a propósito** las pruebas que hoy fijan el fallo: `tests/unit/bulk/test_pk_sync.py` espera `RESEED, 0` (líneas 263-276 y 345).

### F1. Correcciones de la librería sin API nueva

| ID | Cambio | Ficheros |
|---|---|---|
| B-12 | Quitar la columna original del registro al crear el alias de la PK | `bulk/crud.py` (`blocks()`, ~1604) |
| B-6 | Se resuelve en parte con B-12 (la clave ya no cambia). Con claves repetidas según el destino, aviso | `bulk/crud.py`, `_execution/mssql_update.py`, `staging_update.py` |
| B-1 | Con pymssql y `executemany`, `DATETIME2` como texto ISO. **No** en `DATETIME` ni `SMALLDATETIME`: más de tres decimales dan error 241 | `_execution/insert_strategies.py`, `mssql_datetime.py` |
| B-4 | Recortar también las claves del DELETE y el SQL generado, como dice la documentación | `bulk/crud.py`, `_execution/delete_strategies.py` |
| B-5 | Aviso en el log si se truncan nanosegundos | `bulk/normalize.py` |
| B-11 | `reflect_table`: confirmar el fallo con un nombre con punto y, si existe, corregirlo | `bulk/crud.py` |

B-3 (JSON con `NaN`) no se toca: hoy da un error claro.

### F2. Contador de la clave (B-9, D-20)

Regla nueva en `_support/pk_sync.py`:

1. **Tabla vacía**: no se toca el contador.
2. **Con filas**: solo avanza. Si el contador ya va por delante del máximo, se deja.
3. **Excepción**: el volcado con vaciado previo puede retroceder, porque sustituye la tabla entera (parámetro interno, que usará `dump`).

Antes de escribirlo, comprobar por motor cómo se lee el valor actual. En MySQL 8, `information_schema` puede devolver un valor en caché.

### F3. Opciones nuevas de la librería

| ID | Cambio |
|---|---|
| B-2 | `timezone_policy: "naive" \| "utc"` en las opciones de ejecución, con los nombres que ya usa `dump`. Por defecto `"naive"`: no cambia nada |
| B-2 | Aviso en `BulkCrud.preview` si hay fechas con zona hacia una columna sin zona |
| B-8 | `on_error="isolate"` decide también por número de error: 1292, 3819 y 4025 en MySQL/MariaDB; 220, 241, 245, 2628 y 8115 en SQL Server. Lista cerrada en `_support/rejects.py` |
| B-10 | Restaurar solo los triggers que estaban activos y diario de recuperación en la carga paralela. El código de activación es común con `dump` (D-5) |

### F4. Ficheros y tipos en la librería (B-13, W-1)

Hoy la librería recibe un `DataFrame` ya interpretado y la web decide cómo leerlo. Pasa a hacerlo la librería (nombres propuestos):

| API nueva | Qué hace |
|---|---|
| `read_tabular(path, kind, …)` y su versión por bloques | Lee CSV y Excel sin interpretar: CSV con `dtype=str, keep_default_na=False`; Excel con `dtype=object, keep_default_na=False`, que conserva el tipo de cada celda. El motor de Excel es un parámetro; `openpyxl` ya es dependencia |
| `coerce_to_table` en las opciones de `BulkCrud` | Convierte cada columna al tipo del destino. **Activada por defecto** (decisión del usuario). Quien pasa un `DataFrame` con tipos no nota nada |
| `BulkPreview.unconvertible` | Valores que no se pueden convertir, por columna |
| `target_identity(db_type, conn_params)` en `connection` | Identidad normalizada del destino (motor, host, puerto, base), sin conectar y sin usuario ni contraseña |

**Reglas de conversión**

| Destino | Regla |
|---|---|
| Texto | Tal cual. Solo la celda vacía es NULL |
| Entero, decimal, coma flotante | Conversión exacta (`int`, `Decimal`, `float`). Los marcadores actuales (`NA`, `null`…) siguen siendo NULL |
| Lógico | `True`/`False` y `1`/`0` |
| Fecha y hora | Solo ISO completo; lo demás sigue como texto y lo interpreta el motor, como hoy |
| Cualquier otro | Texto |

Un valor que no se puede convertir se envía como está: el motor lo rechaza y «Apartar filas» lo recoge. La conversión se aplica igual en vista previa, recuento de coincidencias, carga en serie y carga paralela.

### F5. Auditoría y publicación de 9.5.0

### F6. Web 3.9.0

| ID | Cambio | Ficheros |
|---|---|---|
| B-13 | Sustituir su lectura de CSV y Excel por la de la librería y activar `coerce_to_table`. Los topes, la detección de codificación y separador y Parquet siguen aquí | `domain/uploads/files.py`, `integrations/util_bbdd/bulk.py` |
| B-13 | Mostrar los valores no convertibles de la vista previa | contrato OpenAPI y pantalla |
| B-2, B-8 | Opción de zona horaria y texto real de «Apartar filas» | formulario y `carga.md` |
| W-1 | Bloqueo de escrituras con `target_identity`, no por alias; también entre proyectos | `domain/runs/targets.py`, enmienda de ADR-008 |
| G-2 | Rechazar `server_side_copy="auto"` hasta la 3.10.0 | `domain/runs/operations.py` |

## Fuera de alcance

- UPDATE con un `dict` por fila y tabla temporal por lote: sin medir; solo si F0 demuestra que pesan (G-3).
- División de `crud.py`.

# AUDIT_PLAN

## Medidas previas (hechas para este plan)

| Prueba | Resultado |
|---|---|
| Excel, celda de texto `01234`, con la lectura actual | `1234` con calamine y con openpyxl |
| Excel con `dtype=object, keep_default_na=False` | `'01234'`, `'NA'`, enteros y fechas correctos con los dos motores |
| CSV de 500 000 filas y 4 columnas | 0,08 s hoy; 0,44 s como texto |
| Convertir 500 000 valores | 0,31 s a entero; 0,46 s a `Decimal` |

Las medidas se hicieron con pandas 3.1.2 en el entorno de la web. El coste añadido es de alrededor de un segundo por cada 500 000 filas y pasada, y la web hace 2 o 3 pasadas. En SQL Server se compensa: los datos tipados se insertan unas 5 veces más rápido. En los demás motores hay que medirlo en F0.

## Riesgos

| Tipo | Riesgo | Mitigación |
|---|---|---|
| Funcional | Quien hoy cuenta con que `NA` sea NULL en columnas de texto verá `NA` | Nota destacada en el CHANGELOG y en la guía; decisión B-D1 |
| Funcional | Los DELETE y UPDATE con claves de texto como `01234` pasan a encontrar filas que antes no | Es el resultado correcto; la vista previa ya muestra las coincidencias |
| Funcional | Quien repetía cargas esperando que la PK retrocediera tendrá saltos en los ids | Documentado; los huecos ya son normales en estos motores |
| Funcional | Aislar errores nuevos puede apartar todas las filas si falla una columna entera | Ya existe `max_rejects`; la vista previa avisa antes |
| Técnico | Más memoria con texto: 32 MB frente a 22 MB en la prueba | Lectura por bloques en CSV; el Excel se mide en F0 con el límite del worker |
| Técnico | Los lotes con tipos mezclados pueden cambiar de vía de escritura | La prueba de las tres vías de F0 |
| Técnico | W-1 compara host y puerto: dos nombres DNS del mismo servidor no se detectan | Se documenta; mejora lo actual sin prometer más |
| Seguridad | Mostrar en la vista previa valores no convertibles | Solo recuento y columna, no el valor; nada en logs |
| Contratos | API pública nueva que habrá que mantener bajo SemVer | Superficie mínima: una función de lectura, una opción, un campo y una función de identidad |
| Seguridad | `read_tabular` abre ficheros sin los topes de la web | Se documenta que no valida entradas no confiables; la web sigue validando **antes** de llamarla |
| Seguridad | `target_identity` podría filtrar datos de conexión | Excluye usuario y secretos; la web guarda y compara solo su resumen SHA-256 |
| Contratos | Opciones nuevas en sync y paralelo | Mismo objeto de opciones; sin métodos nuevos en los Protocol |

## Simplificaciones aplicadas

- Sin opción «leer como antes»: mantener dos lecturas duplicaría las pruebas para conservar un fallo.
- La lectura y la conversión viven solo en la librería, sin copia en la web.
- La librería no detecta codificación ni separador: los recibe. La web ya lo hace al validar el fichero.

## Decisiones

| ID | Decisión | Recomendación |
|---|---|---|
| B-D1 | `NA`, `null` y similares en columnas de **texto** | **Guardarlos tal cual**; solo la celda vacía es NULL |
| B-D2 | Zona horaria por defecto | **No cambiarla** y avisar. Pasar a UTC por defecto rompería cargas actuales |
| B-D3 | Contador de la PK | **Solo avanza**, salvo volcado con vaciado |
| B-D5 | `coerce_to_table` por defecto en la librería | **Desactivada**; la web la activa siempre |
| B-D4 | Bloqueo de escrituras entre proyectos (W-1) | **Sí**, con un mensaje que no revele el otro proyecto |

## Veredicto: GO_CONDICIONAL

Condiciones: aprobar B-D1 a B-D5, y que F0 reproduzca B-12, B-13 y B-9 antes de tocar código.

## Decisiones del usuario (2026-12-22)

| ID | Respuesta |
|---|---|
| B-D1 | Tal cual en columnas de texto; solo la celda vacía es NULL |
| B-D2 | Hora local por defecto, con aviso y opción UTC |
| B-D3 | Solo avanza, salvo volcado con vaciado |
| B-D4 | Bloqueo por base real, también entre proyectos |
| B-D5 | **Activada** por defecto en la librería (contra la recomendación) |
| G-2 | La web 3.9.0 rechaza la copia en servidor |

**Consecuencia de B-D5**: para seguir siendo MINOR, la conversión solo actúa sobre texto que va a una columna que no es de texto y solo si es exacta. No toca valores tipados. Los marcadores de NULL (`NA`…) son una opción aparte, vacía por defecto en la librería; la web los pasa.

## Implementación en la librería (2026-12-22)

Rama `feat/bulk-9.5.0`, sin publicar. Cambios respecto al plan, por lo medido contra los motores:

- **B-8**: 241, 245 y 8114 quedan **fuera** de la lista. SQL Server deshace la transacción entera y no hay SAVEPOINT al que volver. `BulkPreview.unconvertible` los anticipa.
- **B-12**: la PK se quita al enviar la sentencia fila a fila, no en `blocks()`: las vías por conjuntos leen `record[pk]`.
- **B-1**: también afectaba al INSERT con `insert_via_openjson=False`.
- **B-10**: también en Oracle: `ENABLE VALIDATE` activaba las constraints que ya estaban desactivadas.
- **Diario**: una carga con el diario de otra pendiente falla, para no perder qué había que reactivar.

Coste de la conversión (300 000 filas, 5 columnas): nada con datos tipados; unos 2 µs por fila si todo es texto.

Añadido durante la adaptación de la web: `BulkCrud.preview_from_chunks` (el recorrido por bloques estaba en la web), `read_tabular` admite un `ExcelFile` abierto y el SQL en seco escribe como cadena un texto que no es un número (antes, `CompileError`).

## Implementación en la web (2026-12-22)

Rama `feat/bulk-3.9.0`, sin publicar. Probada con la librería local por `PYTHONPATH`; la versión fijada sigue siendo la 9.4.0, así que **la rama no funciona sola hasta publicar la 9.5.0** (ADR-006).

- Lectura en `integrations/util_bbdd/tabular.py`; topes y detección siguen en `domain/uploads/files.py`.
- W-1: `domain/runs/targets.py` compara `target_identity` de todos los proyectos. Límite: en MySQL/MariaDB cuenta la base de la conexión, no el schema elegido al lanzar.
- G-2: `server_side_copy="auto"` da 422 y el formulario no la ofrece (`ubw_hidden`).
- Tiempo, 200 000 filas y 5 columnas en SQLite: vista previa de 0,35 a 0,91 s; insertar, de 0,7 a 1,2 s; actualizar, de 1,3 a 2,2 s.
- Recorrido fichero → vista previa → insertar, actualizar y borrar igual en PostgreSQL, MySQL, MariaDB, SQL Server y Oracle.
- Sin ejecutar: E2E de Playwright (la imagen instala la librería publicada) y revisión visual en el navegador.

Pendiente al publicar: librería (versión, README, `docs/index.md`, `docs/roadmap.md`, `docs/architecture.md`, `troubleshooting.md`), después web (`pyproject.toml`, `uv.lock`, versión, `.ai/product.md`, ROADMAP) y sus E2E.

## Directrices para Futuras IAs

- **[bulk/coerce]**: `_support/coerce.py` es el único punto que convierte texto al tipo de la columna; `dump` lo desactiva.
- **[bulk/update]**: los lotes llevan la PK original y su alias `pk_<col>`; toda sentencia fila a fila pasa por `row_update_params`.
- **[bulk/mssql]**: todo `executemany` de SQL Server pasa por `legacy_datetimes_as_driver`.
- **[bulk/constraints]**: `integrity_restore_sql` se calcula antes de desactivar. `dump` aún usa `ENABLE … ALL` (D-5, 9.6.0).
- **[pruebas]**: `tests/unit/test_bulk_crud_helpers.py` falla si se ejecuta sin otros módulos delante (ya pasaba en 9.4.0); la batería completa pasa.
- **[pruebas]**: con el conector `mariadb`, la URL de `UTIL_BBDD_TEST_MARIADB_URL` no admite `?charset=`.
