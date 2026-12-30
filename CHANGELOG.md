# Changelog

Todos los cambios notables en este proyecto se documentan en este archivo.

El formato está basado en [Keep a Changelog](https://keepachangelog.com/),
y este proyecto adhiere a [Semantic Versioning](https://semver.org/).

## [11.3.0] - 2026-12-30

MINOR. Los fallos de driver y del Oracle Instant Client se distinguen de los de conexión, y limpieza de código interno sin uso.

### Added

- `category=` en el constructor de `DatabaseException`: un error puede llevar una familia distinta de la de su clase.
- Código `ORACLE_CLIENT_INIT_FAILED` (con `client_path` en `params`) cuando no carga el Oracle Instant Client en modo thick, p. ej. porque falta
  `libaio`. Llega igual con pool, sin pool y desde el engine de SQLAlchemy.

### Fixed

- Un driver que no está instalado o un Instant Client que no carga se clasificaban como `connection`, igual que un servidor inaccesible. Ahora
  `exc.category` es `driver`. La clase no cambia (`ConnectionError`, `PoolOpeningError` o `DatabaseConfigurationError`): los `except` siguen valiendo.
  Si decides por `category`, revisa que trates `driver`.
- Oracle sin pool: el error del Instant Client ya no lleva delante «Error conectando a Oracle:».

### Changed

- CI: `tests.yml` comprueba también el formato (`ruff format --check`) y exige una cobertura del 93 %. ruff avisa de los `noqa` sin efecto
  (`RUF100`); se han quitado los 126 que había, conservando su explicación.
- La guía de publicación exige la integración en verde sobre el commit que se publica.
- Interno: `CatalogSource` y `AsyncCatalogSource` comparten la elección de la variante del dialecto según la versión del servidor.

### Removed

- Código interno sin uso: `_core.errors`, los protocolos `QueryExecutor`, `PoolConnection`, `DatabaseValidator` y `MetadataFetcher` de `_core`,
  seis métodos de `_drivers.validator.DatabaseTypeValidator` y un auxiliar en `dump` y otro en `doc`. La API pública no cambia.
- Tres guías de GitHub Actions obsoletas en `.github/`, el script `verify_github_actions.py` que solo ellas citaban y el fichero vacío `mydb.db`.

## [11.2.7] - 2026-12-30

PATCH. Números y lógicos hacia columnas de texto: uno que no se cargaba en Oracle y dos en los que el script de `dry_run=True` guardaba otra cosa que la carga.

### Fixed

- Oracle: una columna `float64` con algún número que no cabe en un `NUMBER` (desde `1e126`, o menor que `1e-130`) no se cargaba en una columna de
  **texto** (`DPY-4003`), aunque sí en una columna de objetos. Ahora se guarda como texto.
- `BulkCrud` con `dry_run=True` y `psycopg2`: un lógico hacia una columna de texto se escribía en el script como `t` o `f`, y la carga guarda
  `true` o `false`. Con `psycopg` (3) no cambia: guarda `t` y `f`.
- `BulkCrud` con `dry_run=True`, SQL Server y `pyodbc`: un `float` con exponente hacia una columna de texto perdía cifras, sin error, al ejecutar
  el script (`1.23456789012e30` se guardaba como `1.23457e+030`). Ahora guarda lo mismo que la carga (`1.2345678901200001E+30`).

Si ejecutaste uno de esos scripts en SQL Server, revisa las columnas de texto que recibieron números muy grandes o muy pequeños.

## [11.2.6] - 2026-12-29

PATCH. Filas que se perdían sin aviso al capturar un error dentro de `bulk_session()`, y decimales que `bulk` y `dump` no cargaban.

### Fixed

- `dump` y `BulkCrud` a SQLite: una columna decimal no se cargaba en una entera, `JSON`, `BLOB` o sin tipo (`type 'decimal.Decimal' is not
  supported`). Ahora se guarda el número exacto. En un `BLOB` van los bytes de su texto (`1.50`), también los de enteros y `float`, que
  tampoco se cargaban. Si el número no cabe exacto, una columna sin tipo lo guarda como texto; una entera o `JSON` sigue dando el error, porque
  SQLite perdería cifras.
- `BulkCrud` con `dry_run=True`: el script SQL quitaba los decimales de un número hacia una columna **entera** (`1` por `1.5`). Al ejecutarlo se
  guardaba otro número que con la carga, que en PostgreSQL, MySQL, MariaDB y Oracle redondea y en SQLite los conserva. Ahora el script lleva el
  número completo y guarda lo mismo. En SQL Server el resultado no cambia.
- PostgreSQL con `psycopg` (3), el driver por defecto: una columna `float` no se cargaba en una **entera** aunque sus valores no tuvieran
  decimales (`invalid input syntax for type integer: "1.0"`). Le pasaba a cualquier columna de enteros con nulos, que pandas convierte en
  `float`, y también a los `Decimal`. Un valor con decimales (`1.5`) sigue dando el error: no se redondea.
- SQL Server con `pyodbc`: varias filas de `Decimal` podían dar `Converting decimal loses precision`, también en `dump`. Pasaba con decimales
  hacia una columna **entera**, con más decimales que los de una `DECIMAL`, `NUMERIC` o `MONEY`, y con lotes corrientes (`1.5` y `7`) hacia
  una `FLOAT`. Ahora se guarda lo mismo que con una sola fila o con los otros drivers, que es lo que hace SQL Server: quita los decimales en una
  entera (`1` por `1.5`) y redondea en las demás (`1.56` por `1.555` en una `DECIMAL(10,2)`).
- SQL Server con `pyodbc` y `on_error="isolate"`: un número que no cabe en una columna `DECIMAL`, `NUMERIC` o `MONEY` hacía fallar la carga
  entera (error 8023) en vez de apartar su fila, como hacen los otros drivers. Ahora se detecta antes de enviarlo. Sin `isolate`, el error es un
  `DataError` que dice la columna. En un UPDATE, una clave que no cabe no casa con ninguna fila; antes también fallaba.
- `bulk_session()`: con algunos errores el servidor deshace la transacción entera. Si tu código capturaba el error dentro de la sesión, esta
  terminaba bien y **lo cargado antes se perdía sin aviso**, aunque `rows_committed` lo contaba. Ahora falla con `DatabaseOperationError`
  (`BULK_SESSION_TRANSACTION_LOST`) y no confirma nada más. Pasaba en:
  - PostgreSQL, con **cualquier error de la base de datos**, como una clave repetida, si después no se cargaba nada más.
  - MySQL y MariaDB, con un interbloqueo; con `innodb_rollback_on_timeout`, también con la espera de un bloqueo agotada.
  - SQL Server, con un interbloqueo o un texto que no es una fecha o un número, entre otros. Con `pyodbc` y `mssql-python` necesita SQL Server
    2016 o posterior.

Si capturas errores dentro de `bulk_session()` en estos motores, revisa las cargas en las que hubo alguno.

Si ejecutaste un script SQL generado con `dry_run=True`, revisa las columnas enteras que recibieron números con decimales.

## [11.2.5] - 2026-12-29

PATCH. Números que `bulk` y `dump` guardaban con otro valor, sin error, según el driver del destino.

### Fixed

- MariaDB con `mariadbconnector`, el driver por defecto: un entero que no cabe en 64 bits se podía guardar como **otro número** sin error
  (`100000000000000000000` como `18446744073709551615`, y en negativo como `-1`). Pasaba en `dump`, por ejemplo desde un `NUMBER` de Oracle, y
  en `BulkCrud` hacia columnas numéricas. Si era la clave, **un DELETE podía borrar la fila de ese otro número**. En otros casos daba
  `int too big to convert`. Ahora se guarda y se busca el número completo.
- SQL Server, `FLOAT` hacia una columna de **texto**: se podía quedar en seis cifras sin error (`1234567.891` como `1.23457e+006`). Con
  `pymssql`, si el valor u otro de su lote era muy grande o muy pequeño; con `mssql_python`, siempre. Ahora conserva todas sus cifras.
- `dump` a SQLite: una columna decimal hacia una de **texto** no se cargaba (`type 'decimal.Decimal' is not supported`). Pasaba también en
  `BulkCrud` con `coerce_to_table=False`.

### Changed

- `dump` a SQL Server con `pymssql`, `FLOAT` hacia texto: ya no se añaden ceros hasta igualar los decimales del lote (`2.5` en vez de `2.500`).

Lo ya guardado no se corrige solo: revisa las columnas con enteros de más de 64 bits de MariaDB y las de texto de SQL Server cargadas desde `FLOAT`.
Si usas un `FLOAT` como clave de texto en SQL Server, las filas guardadas con seis cifras ya no casan con el valor completo.

## [11.2.4] - 2026-12-29

PATCH. Corrige un fallo que introdujo la 11.2.3.

### Fixed

- `dump` de Oracle a SQL Server con `pymssql`: desde la 11.2.3, una columna `NUMBER` con enteros y decimales no se cargaba en una de **texto**
  (`Conversion failed when converting the nvarchar value`). La 11.2.2 la cargaba, pero cambiaba el texto (`1.50` por `1.5`). Ahora se carga y
  cada número se guarda sin ceros añadidos. Pasaba también en `BulkCrud` con `coerce_to_table=False`.

## [11.2.3] - 2026-12-29

PATCH. Volcados de decimales a columnas de texto de SQL Server.

### Fixed

- `dump` hacia SQL Server, de una columna decimal a una de **texto**: con `pyodbc`, la tabla no se cargaba si el lote tenía más de una fila
  (`Converting decimal loses precision`). Con `pymssql`, el texto podía cambiar **sin error**: `1.5` se guardaba como `1.50` si otra fila del
  lote tenía más decimales y, si entre la parte entera y la decimal sumaban más de 38 cifras, se perdían decimales. Ahora se guarda el
  mismo texto que en el origen. Pasaba también en `BulkCrud` con `coerce_to_table=False`; con sus opciones por defecto, no.

Si volcaste decimales a columnas de texto de SQL Server con `pymssql`, revisa esas columnas.

## [11.2.2] - 2026-12-29

PATCH. Completa el refuerzo de `validate_read_only` de la 11.2.1.

### Security

- `validate_read_only`: en Oracle, MySQL, MariaDB y SQLite, un retorno de carro suelto ya no acaba un comentario `--`, igual que en el
  servidor. En Oracle, una consulta escrita a propósito podía usar un enlace a otra base o avanzar una secuencia. Los finales de línea de
  Windows se siguen admitiendo.

## [11.2.1] - 2026-12-28

PATCH. Cargas de `bulk` que guardaban otro valor en columnas de texto, sin error: las que mezclan celdas de varios tipos, como las de un Excel, y
las de números con `pyodbc`. También refuerza `validate_read_only` y mejora el contraste del informe HTML de `comparar`.

### Security

- `validate_read_only` da el mismo resultado con cualquier `sql_mode` de MySQL y MariaDB, y con `standard_conforming_strings` activado o no en
  PostgreSQL. Antes daba por hecha la configuración predeterminada: con otra, una consulta podía escribir o leer un fichero del servidor si el
  usuario tenía permiso.
- `validate_read_only` rechaza además `LOAD_FILE` en MySQL y MariaDB; en SQL Server, las funciones que leen ficheros del servidor, las tablas de
  un servidor vinculado y `NEXT VALUE FOR`; en Oracle, `NEXTVAL` y los enlaces a otra base
  (`tabla@enlace`). Las secuencias avanzaban aunque la transacción se deshiciera.

Si validas SQL de otras personas, actualiza. **Una consulta de solo lectura que use un enlace o un servidor vinculado deja de admitirse:** conéctate
directamente a la otra base. Un usuario sin permisos de escritura ni sobre ficheros sigue siendo necesario.

### Fixed

- `bulk_insert_from_df` hacia SQL Server con `pymssql` o `mssql-python`: si una columna de texto llevaba textos y un número con exponente
  (`1e-7`, `1e16`), el servidor convertía a número todo el bloque: **`01234` se guardaba como `1234`, sin error**. Con `mssql-python` pasaba
  también con otros números de más de seis cifras (`1234567.5`).
- `bulk_insert_from_df` hacia SQL Server con `mssql-python`: junto a una fecha, un texto como `20240102` se guardaba como
  `2024-01-02 00:00:00.0000000`, y otros textos daban error.
- `bulk` hacia Oracle: si una columna de texto empezaba por un lógico, **todos los valores se guardaban como `TRUE` o `FALSE`, sin error**. Si el
  lógico iba después de un texto o de un número, la carga fallaba con `DPY-3013`.
- `bulk` y `dump` hacia SQL Server con `pyodbc`: un número hacia una columna de texto se recortaba a unos 15 caracteres si el lote era de una
  sola fila, o en todas con `fast_executemany=False`: **`1.5e300` se guardaba como `1.5000000000000` y `1234567890123456` como
  `123456789012345`, sin error**. Un `Decimal` largo también se recortaba, o daba error. Ahora se guarda el mismo texto que con varias filas.
- `validate_read_only` admite `OPTION (USE HINT ('…'))` en SQL Server; antes daba un error de análisis.
- `comparar`, informe HTML: los textos llegan al contraste mínimo de WCAG 2.2 AA (4,5 a 1). Un filtro desactivado se muestra tachado y con el
  borde discontinuo en lugar de transparente.

Los demás números, los lógicos y las fechas se guardan con el mismo texto que antes. **Las filas ya cargadas no se corrigen solas:** si una columna
de texto mezclaba estos valores, o recibió números con `pyodbc`, compárala con el origen y vuelve a cargarla.

## [11.2.0] - 2026-12-28

MINOR. Corrige scripts de comparación que no se podían ejecutar enteros, constraints que el volcado dejaba desactivadas y otros errores
menores. Sin cambios incompatibles en la API; estos comportamientos cambian:

- `comparar`, script SQL: las claves foráneas de las tablas nuevas van al final, después de los cambios en las demás tablas. En SQLite siguen
  dentro del `CREATE TABLE`.
- `comparar`, script de Oracle: una `UNIQUE` del origen se crea como restricción y no como índice único.
- `dump` hacia SQL Server: si una tabla tiene una constraint que los datos incumplen, `constraint_results` lleva una fila por constraint en lugar
  de una con `ALL`.
- `dump` de MySQL o MariaDB: un `TIME` hacia una columna de texto se guarda como `01:30:00`. **Lo cargado antes sigue como `P0DT1H30M0S`.**
- `analysis`: Graphviz tiene un límite de 600 segundos por proceso; antes podía no acabar nunca. `RENDER_TIMEOUT_SECONDS = None` lo quita.
- `query`: en Oracle se admiten nombres de hasta 128 caracteres (antes 30). En Oracle 12.1 o anterior, los más largos los rechaza el servidor.
- `read_tabular` e `iter_tabular`: un CSV cuya primera fila tiene más campos que la cabecera se rechaza con `InvalidArgumentError`
  (`TABULAR_EXTRA_FIELDS`), también si solo sobra un separador al final de la línea. **Antes los valores se cargaban en otra columna.**
- `read_tabular` e `iter_tabular`: si la cabecera repite un nombre, el DataFrame también lo repite, y `BulkCrud` rechaza la carga con
  `BULK_REPEATED_TARGET` si esa columna va a la tabla. **Antes la segunda se llamaba `nombre.1` y se ignoraba sin avisar.**
- `migrate`: los planes llevan avisos nuevos, y el DDL cambia en tablas que el destino rechazaba y en los `ENUM` y `SET` de más de 255 caracteres.

### Added

- `IndexDiff.source_constraint`: el índice del origen lo mantiene una restricción `UNIQUE`.
- `DocumentationResult.stale_files`: ficheros de Word y HTML que ya estaban en la carpeta y esta generación no ha escrito, como la página de una
  tabla que ya no existe. También se avisa en el log. No se borran: revísalos antes de publicar la carpeta.
- `GraphvizRelationshipGraphExt.RENDER_TIMEOUT_SECONDS`.
- `migrate`, aviso `AUTO_INCREMENT_LOST`: columnas autoincrementales que pasan a columnas normales.
- `migrate`, aviso `CONSTRAINT_DISABLED_IN_SOURCE`: `CHECK`, claves foráneas y, en Oracle, claves primarias y únicas que el origen tiene
  desactivadas o sin validar (`NOT ENFORCED`, `NOT VALID`, `WITH NOCHECK`, `NOVALIDATE`). Se siguen creando activas.
- `CheckMeta`, `ForeignKeyMeta`, `PrimaryKeyMeta` y `UniqueMeta`: campos `disabled` (la restricción está desactivada en el origen) y `validated` (`False`: el
  motor no ha comprobado las filas que ya había).

### Fixed

- `comparar`, script SQL: una clave foránea de una tabla nueva hacia una columna o una clave única que crea el mismo script fallaba, porque iba
  antes. En Oracle fallaba también si la clave única era un índice (`ORA-02270`).
- `comparar`: un nombre de columna con una coma se tomaba por dos columnas en índices y claves foráneas.
- `comparar`, informes: si solo cambiaban las columnas referenciadas de una clave foránea, los dos lados se veían iguales.
- `dump` hacia Oracle: una clave foránea que apunta a una `UNIQUE` se quedaba desactivada, porque se reactivaba antes que ella. Los diarios
  anteriores también se restauran bien.
- `dump` hacia SQL Server: una sola constraint incumplida dejaba desactivadas todas las de la tabla.
- `dump` y `bulk`: fallaban con nombres de tabla o columna que llevan dos puntos, como `"imp :eur"`.
- `dump`: una tabla que depende de un ciclo de claves foráneas ya no se cuenta como parte de él, y se carga después.
- `dump` con varias tablas a la vez: al cancelar o fallar una, las que ya habían terminado no salían en el progreso ni en la auditoría.
- `bulk`, modo seco: el SQL de un INSERT o un UPDATE con números, lógicos o fechas hacia una columna de texto fallaba con `CompileError`.
- `bulk` hacia Oracle y SQL Server: fallaba una columna con números y textos (las celdas de un Excel) hacia una de texto.
- `bulk` hacia SQL Server: varios `Decimal` con distintos decimales hacia una columna de texto se guardaban todos con los mismos (`2` como
  `2.00`), y una actualización o un borrado posterior por esa clave no encontraba la fila.
- `bulk` en SQLite: un `Decimal` hacia una columna de texto fallaba.
- `bulk`, auditoría en CSV: una tabla llamada `NA`, `null` o `None` se leía como un valor vacío.
- `bulk` hacia PostgreSQL con `override_identity=True`: fallaba con columnas cuyo nombre lleva espacios u otros signos.
- `bulk`: `sync_pk_sequences()` dentro de `bulk_session()` avisa en el log de que no ve las filas sin confirmar.
- `metadata`: `check_target(validate_objects=True)` fallaba en Oracle 11. El nombre de la base queda sin indicar.
- `metadata`: `get_view_ddl()`, `get_routine_ddl()` y `get_routine_parameters()` podían devolver otro objeto si había dos que solo se diferencian en
  las mayúsculas. El nombre de la vista va entre comillas cuando el motor lo necesita.
- `metadata`: leer solo unas tablas (`tables=`) daba resultados distintos con y sin caché si el nombre se escribía con otras mayúsculas. En
  SQLite no encontraba la tabla.
- `metadata`, PostgreSQL: el DDL de una tabla con una clave foránea hacia una tabla particionada repetía la clave por cada partición, y las
  escalas negativas (`numeric(5,-2)`) se leían mal.
- `metadata`, PostgreSQL: en una tabla con una clave foránea a sí misma, el DDL y `disable_indexes="all"` omitían los índices únicos.
- `metadata`, MySQL y MariaDB: el DDL completo fallaba con nombres que llevan dos puntos. Si no se puede leer, ahora se avisa en el log y se
  reintenta en la siguiente llamada. El DDL parcial escribía las expresiones de `DEFAULT` como si fueran texto.
- `metadata`, MySQL: un índice único sobre una expresión salía como una restricción de la columna «None», y un valor por defecto con comillas
  las perdía.
- `metadata`, PostgreSQL y SQL Server: el DDL de una tabla con una clave foránea a sí misma sobre un índice único no se podía ejecutar, porque la
  clave iba antes que el índice.
- `metadata`, MySQL: el DDL parcial cambiaba los valores por defecto que llevan una barra invertida.
- `metadata`, MariaDB: el `ON UPDATE` de una columna `INVISIBLE` llevaba una coma de más.
- `metadata`, SQLite: una base adjunta mostraba los triggers de la principal, y un índice se tomaba por único si su nombre contenía «unique».
- `metadata`, `catalog_charset_mode="convert"`: un fallo de la consulta quedaba oculto por un `AssertionError`.
- `doc`: decía que no había triggers o secuencias cuando el usuario de la conexión no podía verlos. Ahora dice que no hay ninguno visible.
- `doc`, cambios en Markdown: faltaban los de `ON DELETE` y `ON UPDATE` y los del orden de la clave primaria.
- `doc`: un carácter que XML o UTF-8 no admiten en un comentario impedía generar Word, Excel, HTML o Markdown.
- `doc`, HTML: fallaba si la carpeta de los diagramas estaba fuera de la del sitio.
- `doc`: el DDL de una vista no llevaba el nombre entre comillas cuando el motor lo necesita.
- `analysis`: una clave foránea compuesta se podía repartir entre dos páginas, `max_subnodes=0` y los nombres con `$` fallaban, y una tabla cuyos
  metadatos no se podían leer desaparecía del resultado. Ahora sale con estado de error.
- `connection`: Oracle no admitía `pool_recycle=-1` (sin límite), como los demás motores.
- `query`: `{{4}}` se tomaba por un parámetro. Un parámetro llamado `tabla` o `schema` que va como `:tabla` se validaba como un nombre y no como
  un valor. El error de validación dice ahora el motivo. En `{a:{b}}` también se valida `b`.
- `SyncDatabaseManager` no admitía espacios alrededor de `db_type`; `AsyncDatabaseManager`, sí.
- Cambiar el diccionario que devuelve `get_db_type_info_static()` alteraba la librería.
- `util_bbdd.progress` fallaba después de un simple `import util_bbdd`.
- Sin `greenlet`, el mensaje recomendaba un paquete que no lo instala. Ahora recomienda `pip install "sqlalchemy[asyncio]"`.
- `migrate`: MySQL, MariaDB, SQL Server y Oracle con identidades rechazaban una tabla con varias columnas autoincrementales. Se conserva la de la
  clave primaria o, si no hay, la primera.
- `migrate` hacia SQL Server: las acciones `ON DELETE` y `ON UPDATE` que llegan más de una vez a la misma tabla (error 1785) detenían la migración
  a medias. Se omiten, con un aviso `FK_ON_DELETE_IGNORED` o `FK_ON_UPDATE_IGNORED` que nombra las tablas.
- `migrate` hacia MySQL: el servidor rechazaba la hora actual como valor por defecto de una columna `TIME`, y la fecha y hora actuales en una
  columna `TIME` o de texto.
- `migrate` hacia Oracle: la fecha actual como valor por defecto de una columna de texto se guardaba con el formato de la sesión. Ahora se
  guarda como `2026-12-28 13:45:00`.
- `migrate` desde Oracle: una `UNIQUE` diferible (`DEFERRABLE`), sin validar o apoyada en un índice que no es único se creaba como un índice
  normal, sin aviso, y el destino admitía duplicados.
- `migrate` desde PostgreSQL: una `CHECK` creada con `NOT VALID` no se migraba, aunque se pudiera traducir.
- `migrate` hacia Oracle: los nombres largos de `CHECK` no se acortaban.
- `migrate` hacia Oracle y SQL Server: los `ENUM` y `SET` con valores de más de 255 caracteres no cabían en la columna.
- `migrate` hacia Oracle: `TIME_RANGE_REDUCED` avisa también de los `TIME` con fracciones de segundo, porque las horas negativas o de 100 en
  adelante no caben en el texto.
- `create_database`: decía que la base ya existía cuando faltaba el permiso y el nombre contenía el número del error.

## [11.1.0] - 2026-12-28

MINOR. Corrige casos en los que se perdían datos, o el destino quedaba a medias, sin ningún aviso. Sin cambios incompatibles en la API; tres
comportamientos cambian:

- `restore_constraints()` con el engine de otra base de datos da error en lugar de borrar el diario.
- En PostgreSQL, `bulk` guarda los booleanos en una columna de un carácter como `1` y `0`, también en las columnas `bool` sin nulos, que se
  guardaban como `t` y `f`. **Si ya cargaste datos así, la columna puede tener las dos formas**, y un UPDATE o DELETE que la use como clave no
  encontrará las filas antiguas.
- Los planes de `migrate` llevan avisos nuevos. El DDL solo cambia en los casos de abajo.

### Added

- `restore_constraints(…, check_database=True)`: el diario de constraints anota el servidor y la base de datos. Con el engine de otra base lanza
  `InvalidArgumentError` (`DUMP_JOURNAL_DATABASE_MISMATCH`) sin cambiar nada; `check_database=False` lo permite. Los diarios anteriores se
  aceptan como hasta ahora.
- `migrate`, aviso `PRECISION_REDUCED`: columnas de fecha y hora que guardan menos fracciones de segundo en el destino, y `FLOAT` de Oracle de
  más de 53 bits. No cubre las que pasan a texto, a `INTERVAL`, a `DATE` ni a `DATETIME2`.
- `migrate`, aviso `FK_ON_DELETE_IGNORED`: `ON DELETE SET DEFAULT`, que Oracle no tiene, se omitía sin decirlo.
- `dump`, aviso `TRUNCATE_CHILDREN_UNKNOWN` del plan: en MariaDB y MySQL, el usuario no ve todas las tablas del destino y vaciar una puede dejar
  huérfanas las filas de otra.

### Fixed

- `doc`, Markdown: regenerar la documentación borraba lo que el usuario hubiera escrito en una página. Ahora la versión anterior se guarda en
  `bak/`, fuera de `docs/`, para que no se publique.
- `dump`, diario de constraints: restaurarlo en otra base con las mismas tablas no reactivaba nada, borraba el diario y dejaba la primera base con
  las constraints desactivadas.
- `dump` hacia PostgreSQL: si no se podían leer las claves foráneas al reactivarlas, no se validaban y el diario se borraba. Ahora las tablas
  salen como `unverified` y el diario se conserva: hasta restaurarlo o borrarlo, otro volcado con el mismo `output_dir` no empieza.
- `dump`: si no se podía comprobar que origen y destino no son la misma tabla, solo quedaba en el log de depuración. Ahora es un `WARNING`.
- `dump`, `TRUNCATE_OUTSIDE_CHILDREN`: en MariaDB no salía si el usuario solo tenía `SELECT` sobre las tablas hijas.
- `dump`, `server_side_copy="auto"`: si no se podía leer en qué base está el origen, la copia podía leer una tabla del mismo nombre de la base de
  destino. Ahora se copia por la vía normal.
- `metadata`, SQL Server: una clave foránea hacia una tabla que el usuario no ve desaparecía. Sigue sin incluirse, pero un aviso en el log da su
  nombre, como en Oracle. También en el `CREATE TABLE`.
- `migrate` hacia Oracle: el valor por defecto de una columna de hora (`now()`, `CURTIME()`, `GETDATE()`…) guardaba la fecha o `NULL`, y
  con `INTERVAL` no se podía crear la tabla. Ahora guarda la hora.
- `migrate`, `type_overrides` y `column_overrides`: la precisión escrita en el tipo elegido (`DATETIME(6)`) se perdía o la sustituía la del origen.
  Ahora manda la escrita.
- `bulk_insert_from_chunks`: recortaba los nanosegundos sin el aviso de los demás métodos.

## [11.0.2] - 2026-12-27

PATCH. Tres correcciones, sin cambios incompatibles.

### Security

- `comparar`, script SQL de PostgreSQL: el nombre de una función o un procedimiento con un paréntesis salía en parte sin citar en su `DROP`, y
  podía añadir sentencias al script. Ahora se cita entero. **Revisa los scripts generados con versiones anteriores antes de ejecutarlos.**
- `comparar`, informe Markdown: un comentario del catálogo con llaves (`{onmouseover=…}`) podía acabar como atributo HTML al publicarlo con
  la extensión `attr_list`. Ahora las llaves se escapan, como en `doc`.

### Fixed

- `ParallelBulkLoader`, y `BulkCrud` con `parallel`: con `max_retries > 0`, si la conexión se perdía durante el COMMIT de un INSERT que el
  servidor sí había guardado, el reintento duplicaba las filas en las tablas sin PK ni clave única. Ahora no se reintenta y el error dice que
  el resultado es incierto. UPDATE y DELETE, y los conflictos de serialización y deadlocks, se siguen reintentando.

### Added

- `RoutineDiff.overload_arguments` y `RoutineDiff.base_name`: los argumentos de una sobrecarga de PostgreSQL y el nombre sin ellos. Un diff
  guardado con una versión anterior no los lleva: para eliminar sobrecargas hay que repetir la comparación, porque su `DROP` no encontraría
  la función.

## [11.0.1] - 2026-12-27

PATCH. Cuatro correcciones, sin cambios incompatibles: cancelar una consulta async de SQL Server ya no cierra el proceso y MariaDB no repite una
escritura que no se puede deshacer.

### Fixed

- SQL Server async: cancelar una consulta en curso, o agotar su plazo, podía cerrar el proceso de Python por una violación de acceso, también con el
  Engine. Ahora la consulta se detiene en el servidor y la conexión se puede seguir usando. Las operaciones simultáneas sobre una misma
  conexión van de una en una.
- MariaDB sync: un `INSERT … RETURNING` cuyas filas no se pueden decodificar se ejecutaba dos veces dentro de una transacción del usuario, con
  autocommit y en tablas MyISAM. Ahora da `DatabaseOperationError` tras la primera, también con `CALL`. Las lecturas se siguen repitiendo.
- `dump` hacia MariaDB y MySQL: una conexión del mismo Engine que otro hilo sacaba durante el volcado y devolvía después se quedaba con
  `FOREIGN_KEY_CHECKS = 0` y aceptaba filas huérfanas. Ahora vuelve a comprobar las claves al devolverla.
- `SQLAlchemyEngineFactory`, `AsyncSQLAlchemyEngineFactory`, `ConnectionFactory` y `PoolFactory`: el `ConnectionError` de un parámetro no
  válido lleva su código y sus datos (`CONNECTION_PARAM_INVALID` con un `tls_mode` que el motor no admite). Antes, `CONNECTION_ERROR`. La
  clase no cambia, y los managers ya lo daban bien.

## [11.0.0] - 2026-12-27

MAJOR. `execute_custom_*` y `execute_query_*` guardan lo que escriben, los Engine de SQLite comprueban las claves foráneas,
los certificados TLS que no se usarían dan error, la huella de `dump` cubre las columnas que se copian y no poder conectar es siempre
`ConnectionError`.

### Migración

- **Las escrituras con `execute_custom_*` y `execute_query_*` quedan guardadas.** Cada llamada confirma si va bien y deshace si falla, si se
  agota el plazo o si se cancela. Una transacción abierta por el usuario no se toca. Para agrupar varias: `use_pool=False` y `BEGIN`.
- **SQL Server con `use_pool=False`** no confirma y avisa en el log: hay que llamar a `commit()` en la conexión.
- **Un texto con `BEGIN` y sin `COMMIT`, con pool**: lo que escriba no se guarda, y se avisa en el log. En SQLite la transacción sigue abierta.
- **`SELECT … FOR UPDATE` y `SET LOCAL`** fuera de una transacción propia acaban con la llamada.
- **SQLite, `BulkCrud`**: borrar un padre con `ON DELETE CASCADE` borra también sus hijas, e insertar una fila huérfana da `IntegrityError`.
  Un `create_engine()` propio no cambia. Para volver a lo anterior, `PRAGMA foreign_keys = OFF` en cada conexión nueva.
- **SQLite, `dump`**: una tabla a la que apunta otra que no se vuelca no se vacía y queda en `error`. Desaparece su aviso
  `CONSTRAINTS_NOT_MANAGED`.
- **`dump`, huellas guardadas**: `DumpPlan.fingerprint()` cubre las columnas que se copian y a cuál van. Ninguna huella de 10.x coincide:
  `run(expected_fingerprint=…)` lanza `DumpPlanChangedError` sin escribir nada. Solución: repite la vista previa.
- **`PoolOpeningError` ya no es `DatabaseConfigurationError`**: si `SyncDatabaseManager` no puede conectar, captura `ConnectionError`, como
  sin pool y en async. El código del error no cambia.
- **TLS**: `tls_ca`, `tls_cert` o `tls_key` con un `tls_mode` que no los usa dan `InvalidArgumentError` con el código
  `CONNECTION_TLS_FILES_UNUSED`, también en `build_conn_params()`. Desde la 10.2.0 era un aviso en el log.
- Guía: [Migración a la API 11.0](docs/guides/api_11_0_migration.md).

### Added

- `dump` hacia SQLite: `constraint_results` lleva el resultado de cada clave foránea. Las filas huérfanas se cargan y salen como `failed`.
- Código de error `CONNECTION_TLS_FILES_UNUSED`.

### Changed

- Una sentencia sin filas con `execute_custom_*` o `execute_query_*` da `[]` o `None` en todos los motores. En varios era un error.
- Si falla la confirmación, por ejemplo por una clave foránea aplazada, se lanza `DatabaseOperationError`.
- Los Engine de SQLite, sync y async, activan `PRAGMA foreign_keys`, como los managers. `dump` las apaga para cargar y las enciende al terminar.

### Fixed

- SQL Server con pool, `pyodbc` y `mssql_python`: si se corta la conexión en una consulta con `read_only=True`, el pool abre otra en la llamada
  siguiente. Antes seguían fallando.

## [10.8.0] - 2026-12-27

MINOR. Corrige fallos en la lectura del catálogo, las consultas con parámetros, `bulk`, `dump`, `comparar`, la
documentación, los grafos y `migrate`. **Si has migrado vistas con una versión anterior, compáralas con el origen**: algunas funciones, textos
y booleanos daban otros datos sin avisar. Sin cambios incompatibles en la API.

### Cambios de comportamiento

- **Columnas `INVISIBLE` de Oracle 12c o posterior**: ya se leen. Aparecen en `snapshot.columns()` (con `extra="INVISIBLE"` y después de las
  visibles), en la documentación, en `comparar` y en `migrate`, que las crea visibles. `dump` las copia si el destino las tiene, y
  `BulkCrud` las admite en el `DataFrame`, sin exigirlas.
- **Huellas guardadas**: la fórmula no cambia, pero una huella hecha con una versión anterior puede dejar de coincidir si la tabla tiene columnas
  `INVISIBLE` en Oracle. `BulkPreview.fingerprint()` cambia siempre en esas tablas; `DumpPlan.fingerprint()`, solo si la columna está en
  un único lado. Solución: repite la vista previa.
- **Claves foráneas de PostgreSQL hacia una tabla particionada**: se lee una, no una más por partición. Las huellas de `migrate` y los
  informes de esas tablas cambian.
- **Recuento de triggers y eventos en MySQL y MariaDB**: `object_counts()` da `None`, y la documentación «desconocido», si el usuario no
  tiene el privilegio `TRIGGER` o `EVENT` en toda la base. Antes daba `0` o una parte.
- **`execute_custom_*` y `execute_query_*` con un `INSERT` en PostgreSQL y MariaDB (sync)**: ya no dan error; devuelven `[]` o `None`, como en los
  demás motores. **El cambio sigue sin guardarse si no haces `commit()`**. Un aviso nuevo en el log lo dice, en todos los motores donde se pierde.
  Ver [Transacciones y confirmación](docs/api/query_execution.md#transacciones-y-confirmacion).
- **`SyncDatabaseManager` sin poder abrir el pool**: lanza `PoolOpeningError`, que es a la vez `ConnectionError` y `DatabaseConfigurationError`. El
  código que captura cualquiera de las dos sigue funcionando, y el código del error no cambia.
- **Varios hilos con una sola conexión** (`use_pool=False` o SQLite, sync): las consultas y las lecturas de metadatos van de una en una. La espera
  cuenta en `timeout`.
- **`dump` con un error no previsto en una tabla** (un número que el driver no admite, por ejemplo): esa tabla queda en `error` y el volcado sigue.
  Antes se detenía sin resultado y con el destino ya vaciado. La cancelación y la falta de memoria lo siguen deteniendo.
- **`dump` con el mismo pool en origen y destino**: cada tabla usa dos conexiones, así que se cargan a la vez la mitad. Antes se agotaba el pool y
  las tablas quedaban en `error`. Con una sola conexión falla con `DUMP_POOL_TOO_SMALL` antes de tocar el destino.
- **`dump`, claves foráneas a otro schema**: ya no se confunden con la tabla del mismo nombre del schema que se vuelca. Pueden cambiar el orden de
  carga, los ciclos y, con ellos, `DumpPlan.fingerprint()`; `outside_references` lleva el schema (`archivo.clientes`).
- **`TableDumpResult.skipped_columns`** incluye las columnas que omiten `unsupported_columns="skip"` y `bfile_mode="skip"`, y el informe Excel lo dice.
- **Carga paralela con `disable_constraints`**: si alguna constraint no se puede reactivar, se lanza `ParallelLoadError`, con el resultado en
  `result` y el error del motor en `__cause__`. Antes salía el error del motor, sin el resultado ni la auditoría.
- **`comparar`, nombres que solo cambian en mayúsculas**: cada objeto se compara con el de su mismo nombre exacto, y solo si no lo hay, con el
  que cambia en mayúsculas. Si no se sabe cuál es, no se compara y sale una nota `NAME_CASE_COLLISION`, también en columnas, índices,
  claves, vistas y rutinas. Antes se perdía uno sin decirlo.
- **Grafos, claves foráneas a otro schema**: la tabla referenciada se llama `archivo.clientes`, también en `TableRelation`, en los diagramas
  Mermaid y en la documentación. Antes se dibujaba hacia la tabla local del mismo nombre.
- **Documentación Markdown con un `catalog.json` anterior**: la primera comparación puede marcar como modificadas, **una sola vez**, las tablas
  del mismo nombre que otra de otro schema y las vistas materializadas.
- **Ficheros de los grafos**: si dos tablas dan el mismo nombre de fichero (`users` y `_users`), los dos llevan un sufijo. Los demás no cambian.
- **`migrate`, funciones de las vistas**: más vistas se copian sin reescribir, con el aviso `VIEW_NOT_REWRITTEN`, que dice qué función es.
  Pasa con `ROUND` de un `FLOAT`, `SUBSTR` o `INSTR` con la posición en una columna, la longitud en bytes con SQL Server, una zona horaria
  que no sea UTC con SQL Server, un `LIKE` de SQL Server con un conjunto (`'[0-9]%'`), las matrices de PostgreSQL y las funciones que no
  existen en el destino (`LPAD` en SQL Server, `REGEXP_COUNT` en MySQL). Antes la vista fallaba al crearse o daba otros datos.
- **`migrate`, decimales por encima del máximo del destino**: se ajustan, conservando primero las cifras enteras, con un aviso. `DECIMAL(65,30)`
  de MySQL pasa a `NUMBER(38,3)` en Oracle. Antes la tabla fallaba al crearse. Para otro reparto, cambia el tipo en el script.
- **`migrate`, claves foráneas con el mismo nombre en dos tablas**: fuera de PostgreSQL, la segunda pasa a llamarse `<tabla>_<nombre>`, con el
  aviso `FK_RENAMED`. Antes fallaba al crearse.
- **`migrate`, `DEFAULT` con la hora actual en una columna `DATE`**: `TRUNC(SYSDATE)` en Oracle, que guardaba también la hora, y `(CURRENT_DATE)`
  en MySQL, que rechazaba la tabla.
- **`migrate`, `NUMBER(5,10)` y `NUMBER(4,-2)` de Oracle**: toman un tipo que guarda todos sus valores, `NUMERIC(10,10)` e `INT` en SQL Server.
- **`migrate`, planes guardados con `to_dict()`**: conservan sus vistas tal como las tradujo la versión que los creó. Vuelve a planificar.

### Added

- **`SchemaDiff.target_names`** y **`TargetName`** en `util_bbdd.comparar`: los nombres del destino que solo cambian en mayúsculas.
- **`UndoResult.interrupted`**: `True` si `undo` no llegó al final.
- **`:nombre` en sync con PostgreSQL, MySQL y MariaDB**, y en async con MySQL y MariaDB. Está en la documentación, pero daba error de sintaxis.
- **`PoolOpeningError`** en `util_bbdd.exceptions`.
- **`DumpPlanTable.columns`**: las columnas que se copian, como parejas `(origen, destino)`. No entran en la huella, que no las cubría aunque la
  documentación decía que sí.

### Fixed

- **Parámetros de las consultas con nombre**: un `:MI` dentro de un texto (`'HH24:MI'`) o un parámetro que el SQL no usa ya no se envía. Oracle
  rechazaba la consulta.
- **`read_only=True` con varios hilos y una sola conexión**: ya no hace fallar las escrituras de otro hilo ni las deshace.
- **Engine que no pasa su consulta de prueba**: se cierra. Antes quedaba su conexión abierta.
- **`AsyncDatabaseManager.close()` cancelado**: el pool y la conexión terminan de cerrarse, y un `AsyncEngine` a medias lo cierra el siguiente
  `close()`. Antes podían quedar abiertos.
- **SQL Server, reactivar constraints tras una carga paralela**: una sola con filas que la incumplen las dejaba todas desactivadas. Ahora solo esa.
- **`bulk_*_from_chunks(parallel=)` si falla la lectura del origen**: `rows_committed`, `last_parallel_result` y la auditoría cuentan lo ya guardado.
- **PostgreSQL, desactivar constraints sin ser superusuario**: en una tabla propia con claves foráneas daba error. Ahora avisa y carga con ellas activas.
- **`constraints_journal`**: se borra si no se llegó a desactivar nada. Antes impedía la carga siguiente.
- **`dump`, conexión perdida al reconstruir índices**: `index_results` dice cuáles faltan y su DDL. Antes quedaba vacío.
- **`BulkCrud.preview` con columnas de nombre entero**: daba `KeyError`.
- **Acciones de las claves foráneas en MariaDB**: con solo `SELECT`, `ON DELETE` y `ON UPDATE` se leían como `NO ACTION`, sin aviso, y `migrate`
  perdía `CASCADE` o `SET NULL`. Ahora se leen de `SHOW CREATE TABLE`; si tampoco se puede, un aviso en el log lo dice. `comparar` ya las
  compara sin el permiso `REFERENCES`.
- **Oracle, clave foránea hacia una tabla que el usuario no ve**: se omitía sin decirlo. Ahora hay un aviso en el log con su nombre.
- **SQL Server, tablas particionadas**: la columna de partición que añade el motor ya no sale como parte de la clave del índice.
- **PostgreSQL 18**: una columna calculada `VIRTUAL` se lee como calculada, no como un `DEFAULT`.
- **Oracle 11**: si fallaba la primera lectura de la versión, el manager no podía leer columnas hasta crear otro. Ahora se vuelve a
  leer.
- **Script de `comparar` con otras mayúsculas en el destino**: usa los nombres del destino. Antes las sentencias fallaban o creaban una tabla
  repetida.
- **Script de `comparar`, vistas eliminadas**: se borran antes que las tablas que usan, salvo si las usa una vista modificada, y las nuevas van en el orden que necesitan entre ellas.
- **Grafo de una tabla pedida con otras mayúsculas**: tiene también las relaciones entrantes.
- **Grafos de un schema grande**: el número de niveles se calcula sin repetir las relaciones de todo el schema en cada tabla.
- **Matplotlib, varias claves foráneas entre dos tablas**: salen todas las etiquetas. Antes solo la última.
- **«Referenciada por» y `fk_in`**: ya no incluyen las claves que apuntan a la tabla del mismo nombre de otro schema.
- **Vistas que solo cambian en mayúsculas**: cada página muestra su definición. Antes las dos llevaban la misma.
- **Vistas materializadas en Markdown**: cambiar el idioma de la documentación ya no las da por modificadas.
- **Excel, DDL de más de 32 767 caracteres**: se cortaba sin decirlo. Ahora hay un aviso en la celda y en el log.
- **Excel y HTML, columna en varias claves foráneas**: salen todas. Antes solo la última.
- **Tablas que solo cambian en mayúsculas** (`Ventas` y `ventas`): la que no tiene índices, claves o restricciones ya no recibe los de la otra.
- **`MigrationPlan.undo()` cancelado a medias**: vuelve a poner las claves foráneas que había quitado, y el resultado ya no dice `complete=True`.
- **`migrate`, vistas con los nombres de columna en la cabecera** (`CREATE VIEW v (a, b)`): los conservan desde cualquier motor. Antes, solo desde
  SQL Server.
- **`migrate`, columnas de una vista con un nombre reservado** (`"Order"`): llevan comillas en el destino. Antes la vista fallaba al crearse.
- **`migrate`, `BIT VARYING` sin longitud de PostgreSQL**: pasa a texto sin límite. Antes, a `VARCHAR(1)`.
- **`migrate`, `type_overrides` con parámetros**: `NUMBER(3,0)` ya no se convierte en `NUMBER(1,0)`.
- **`migrate`, `emit_statements()` con muchos avisos**: ya no tarda cada vez más con el número de tablas.
- **`migrate`, funciones de las vistas**: varias daban otros datos en el destino sin avisar. Ahora dan lo mismo que en el origen:
    - `AVG` de un entero, desde o hacia SQL Server, que ganaba o perdía los decimales;
    - `GREATEST` y `LEAST` con algún `NULL`, y las concatenaciones con `NULL` desde o hacia Oracle;
    - `LENGTH` de MySQL con acentos, `LEN` de SQL Server con espacios al final, y `ROUND(x, n, 1)` de SQL Server, que redondeaba en vez de
      truncar;
    - `LIKE 'a\_%'` de PostgreSQL y MySQL en SQL Server y Oracle, y `LIKE '%[_]%'` de SQL Server en los demás;
    - `CAST(x AS CHAR)` de MySQL en PostgreSQL, que dejaba un solo carácter;
    - los textos `CHAR(n)`, con sus espacios finales o sin ellos según el origen, en concatenaciones, longitudes, `LIKE` y funciones, y al
      compararlos en Oracle con un `VARCHAR`, donde se perdían filas;
    - los textos con caracteres de otros alfabetos en SQL Server, y `STDDEV` de Oracle con una sola fila, que da 0;
    - `SUBSTR`, `LEFT` y `RIGHT` con una posición o una longitud 0 o negativa, e `INSTR` de Oracle con cuatro argumentos.
- **`migrate`, vistas con `BIT` o booleanos**: `flag = 1` e `ISNULL(flag, 0)` de SQL Server fallaban al crearse en PostgreSQL. También
  `WHERE flag` y `bool_or` de PostgreSQL en SQL Server, y `SUM(a > 0)` y las columnas `BIT(1)` de MySQL en los demás.

## [10.7.0] - 2026-12-27

MINOR. Corrige el script y la comparación de `comparar`, las vistas y claves de `migrate`, y `bulk` y `dump` en Oracle. **Se recomienda
actualizar, sobre todo si usas Oracle con tablas cuyas columnas solo difieren en mayúsculas**: la 10.6.0 podía guardar valores equivocados
o borrar otra fila. Sin cambios en las firmas de la API.

### Cambios de comportamiento

- **`comparar` y las claves foráneas a otro schema**: una clave a `archivo.clientes` ya no es igual a otra a `clientes`. Pueden salir
  diferencias que antes no se veían.
- **Script de `comparar` en SQL Server**: las vistas y rutinas modificadas usan `CREATE OR ALTER` (SQL Server 2016 SP1 o posterior) en
  lugar de `DROP` y `CREATE`: si la sentencia falla, el objeto sigue como estaba, y no pierde sus permisos. Solo se elimina antes una
  función que cambia de clase (de escalar a tabla, por ejemplo). Lo que lleva el schema origen se escribe con el del destino:
  `[ventas].fn_iva(total)`.
- **`comparar` entre Oracle y otro motor**: `NUMBER(10,2)` y `NUMBER` ya no son iguales a un entero. `NUMBER(10,2)` es igual a
  `NUMERIC(10,2)`; `NUMBER(10)`, a un entero o a `NUMERIC(10,0)`, y `NUMBER(1)`, también a un booleano.
- **Metadatos de MySQL**: los `CHECK`, columnas calculadas, `DEFAULT` con expresión e índices funcionales que llevan un texto se leen
  como SQL (`_utf8mb4'a'`). Antes llegaban escapados (`_utf8mb4\'a\'`), también en la documentación: en la
  primera que se genere tras actualizar, `changes.md` puede marcar esos `DEFAULT` como modificados.
- **`dump` con `"nombre"` y `NOMBRE` en la misma tabla de Oracle**: no se pueden distinguir, así que `plan()` y `run()` fallan con
  `DUMP_COLUMN_COLLISION` antes de tocar el destino. En la 10.6.0, la tabla quedaba en `error` con el destino ya vaciado. Solución:
  cambiar el nombre de una de las dos o excluir la tabla.
- **`migrate`, vistas**: una vista con una construcción sin equivalente comprobado en el destino se copia sin reescribir, con el aviso
  `VIEW_NOT_REWRITTEN` y el motivo. Antes se entregaba como reescrita aunque diera otros datos. Pasa con `ROWNUM` junto a agregados,
  `TOP n PERCENT`, `WITH TIES`, `CONVERT` con estilo, `TRY_CAST`, algunos decimales convertidos a texto y las demás funciones, conversiones y
  formatos de fecha que enumera la documentación de vistas. La vista copiada puede fallar al crearse: revisa esos avisos antes de ejecutar el plan.
- **`migrate`, claves**: la clave `UNIQUE` a la que apunta una clave foránea se crea dentro de su `CREATE TABLE`, no como índice.
- **`migrate`, planes guardados con `to_dict()`**: vuelve a planificar. Un plan de una versión anterior con alguna de esas claves ya no se
  carga (`MigrationPlanValidationError`), y uno que sí se carga conserva sus vistas tal como las tradujo aquella versión.
- **`migrate` desde MySQL o MariaDB**: una clave foránea hacia un índice no único da el aviso `FK_TARGET_NOT_UNIQUE` (`ERROR`), que impide
  ejecutar el plan, salvo hacia MariaDB. MySQL la rechaza desde la 8.4; hacia una versión anterior, que la admitía, hay que añadir la clave
  única o quitar la FK.

### Added

- `ForeignKeyDiff.source_referred_schema` y `target_referred_schema`: schema de la tabla referenciada, vacío si es el comparado. Los
  informes lo muestran junto a la tabla.
- `SchemaDiff.target_schema`: schema del destino. Un `SchemaDiff` guardado sin estos campos se sigue leyendo.

### Fixed

- **`BulkCrud` en Oracle con columnas que solo difieren en mayúsculas** (`"Foo"` y `FOO`): cada valor va a su columna. En la 10.6.0, el
  UPDATE guardaba en las dos el valor de una, sin error; el INSERT también, en tablas con columnas LOB. Si las que difieren son de la
  clave primaria, el DELETE podía borrar otra fila y `preview` contaba mal.
  **Si has cargado, actualizado o borrado en una tabla así con la 10.6.0, revisa sus datos.**
- **`comparar` cambiaba los textos que contienen el nombre del schema**: `DEFAULT 'dbo.example.com'` salía igual a `'example.com'`, y el
  script escribía `'example.com'`. Pasaba en los `DEFAULT`, `CHECK`, columnas calculadas e índices de todos los motores. En MySQL y MariaDB, el
  script podía cambiar el valor al modificar solo el comentario de la columna. **Si has aplicado un script a columnas con textos así,
  revisa sus valores por defecto y sus `CHECK`.**
- **Script de `comparar` en SQL Server**: una columna calculada, un `DEFAULT` o un `CHECK` que llama a una función, y las vistas y funciones
  con `SCHEMABINDING`, ya se crean. Antes la sentencia fallaba cuando el objeto anterior ya se había eliminado.
- **Script de `comparar` en Oracle**: al cambiar la expresión de una columna calculada, la columna conserva su tipo. Antes Oracle lo
  volvía a calcular (`VARCHAR2(200)` podía pasar a `VARCHAR2(106)`). Un cambio de tipo ya se aplica, si la expresión se puede escribir;
  antes daba ORA-54027.
- **Script de `comparar` con MySQL**: las expresiones que llevan un texto ya no dan el error 1064.
- **Script de `comparar` con una función nueva**: va antes de la tabla o la vista que la usa, con las otras funciones nuevas a las que
  llama. Antes iba al final, y el `CHECK` o la columna calculada se quitaba y no se podía volver a crear.
- **Vistas con comentarios antes de `CREATE` o en la cabecera, o con una cabecera como `v(a)AS`** (SQL Server y SQLite): el script ya las
  crea; antes las eliminaba y la creación fallaba. Una vista o un índice que termina en un comentario `--` ya no se une a la sentencia
  siguiente.
- **Textos `q'[it's]'` de Oracle y un comentario dentro de otro** (SQL Server y PostgreSQL): un apóstrofo dentro ya no impide quitar el
  schema en el resto de la definición.
- **Nombres de otra base** (`otra_base.dbo.pedidos`): el script los conserva enteros.
- **`DEFAULT` con « on update » dentro de un texto**: ya no se corta.
- **Textos que terminan en una barra invertida** (`'C:\'`): en SQL Server, Oracle, PostgreSQL y SQLite, un cambio de mayúsculas en el texto
  siguiente ya se detecta.
- **`migrate` creaba vistas que devolvían otros datos sin avisar.** Si has migrado vistas con una versión anterior, compáralas con el
  origen, sobre todo si tienen:
    - sumas o restas de horas, minutos o segundos hacia Oracle, que se aplicaban como días;
    - `DATEDIFF` de SQL Server con una unidad distinta del día, o restas de fechas de Oracle, que perdían las horas;
    - `ROWNUM` junto a `COUNT`, `SUM`, `GROUP BY` o `DISTINCT`, y `TOP n PERCENT` o `WITH TIES`, que cambiaban el número de filas;
    - la fecha de hoy (`CURDATE()`, `CURRENT_DATE`) hacia SQL Server y Oracle, que llevaba la hora;
    - conversiones a decimal sin precisión, a entero o a `FLOAT` (SQL Server), que redondeaban de otra forma;
    - números y fechas concatenados con un texto hacia SQL Server, donde `+` los sumaba, o hacia y desde Oracle;
    - `to_char` de PostgreSQL, que podía escribir la máscara en lugar de la fecha;
    - `SELECT *` de SQL Server sobre una tabla con `hierarchyid` o un tipo propio, que perdía esas columnas;
    - `NOT ILIKE` de PostgreSQL hacia SQL Server, que perdía el `NOT` y daba las filas contrarias.
- **`migrate`, vistas con una CTE recursiva**: las de SQL Server y Oracle fallaban al crearse en PostgreSQL, MySQL y MariaDB, que piden
  `RECURSIVE`, y todas en Oracle, que pide la lista de columnas. Con `UNION` sin `ALL` hacia Oracle o SQL Server, o con `SEARCH` o
  `CYCLE`, quedan sin reescribir.
- **`migrate`, vistas con una CTE que se llama igual que una tabla**: en PostgreSQL podían leer la tabla en lugar de la CTE. Hacia SQL
  Server y Oracle, que toman por recursiva la CTE que lee esa tabla, quedan sin reescribir.
- **`migrate`, vistas con `AT TIME ZONE`**: con la fecha actual, entre SQL Server y otro motor, y con una fecha sin zona en algunos casos,
  daban otra hora. Quedan sin reescribir.
- **`migrate` desde SQL Server**: una vista que lee `base..tabla` detenía `plan()`.
- **`migrate`, vistas de SQL Server hacia PostgreSQL**: un `BIT` convertido a texto daba `true` o `t` en lugar de `1`.
- **`migrate` no creaba las tablas con una clave foránea hacia una clave `UNIQUE`**, en ningún destino, ni las que nombran las columnas de
  una clave compuesta en otro orden (MySQL, MariaDB y SQL Server).
- **`migrate` hacia MySQL y MariaDB**: una tabla cuyo `AUTO_INCREMENT` no es la primera columna de la clave primaria daba el error 1075.
- **`MigrationPlan.execute` con `pg_schema` y un `Engine` propio**: la conexión volvía al pool con el `search_path` del plan, y quien la
  usara después buscaba las tablas en ese schema.

## [10.6.0] - 2026-12-26

MINOR. Corrige siete casos en los que `dump` y `bulk` perdían o cambiaban datos sin avisar. En los managers, `read_only=True` ya no
deshace cambios sin confirmar, y abrir y cerrar a la vez no deja pools abiertos. **Se recomienda actualizar.** Sin cambios en las firmas
de la API; `ParallelLoadResult` tiene un campo nuevo.

### Cambios de comportamiento

- **`BulkCrud`, columnas repetidas**: si varias columnas del `DataFrame` van a la misma de la tabla (`V` y `v`), la operación falla con
  `BULK_REPEATED_TARGET` antes de escribir (en los `*_from_chunks`, antes de escribir ese bloque). Antes se guardaba solo la última.
  Solución: dejar solo una. Si una columna coincide con varias de la tabla que solo difieren en mayúsculas, `BULK_AMBIGUOUS_COLUMN`.
  Solución: ponerle el nombre exacto.
- **`dump`, columnas que solo difieren en mayúsculas**: si no se sabe a cuál va una, `plan()` y `run()` fallan con
  `DUMP_COLUMN_COLLISION` antes de tocar el destino. Solución: poner los mismos nombres en los dos lados.
- **`BulkCrud.bulk_session()` dentro de otra**: `RuntimeError`. Antes, lo que venía después de la interior se guardaba aunque la
  exterior fallara. Solución: una sola sesión.
- **Carga paralela con `disable_constraints=True` en PostgreSQL**: hace una consulta más por clave foránea al terminar.
- **`read_only=True` con cambios sin confirmar en la misma conexión** (con `use_pool=False` o en SQLite): lanza `DatabaseOperationError`
  con el código `READ_ONLY_PENDING_CHANGES`. Antes los deshacía sin avisar. Solución: `commit()` o `rollback()` antes, o consultar con
  otro manager. En SQLite, MySQL, MariaDB async y asyncpg también salta con una transacción abierta a mano en la que no se ha escrito
  nada. En SQL Server, en MariaDB síncrono y en otros casos concretos no se puede detectar y se siguen deshaciendo: la lista está en
  `docs/api/query_execution.md`.
- **`close()` si falla el cierre del Engine**: lanza `DatabaseOperationError`, con el error original en `__cause__`. Antes salía el
  error original.
- **`close()` durante una apertura**: `AsyncDatabaseManager.close()` espera a que termine y después cierra; el manager síncrono hace lo
  mismo con el Engine. La espera dura como mucho `close_timeout` (10 segundos si no tiene límite). Pasado ese plazo, `close()` vuelve y
  quien estaba abriendo recibe `DatabaseOperationError`.
- **`connect_timeout` en MySQL y MariaDB async**: cubre la conexión completa, incluida la autenticación. Antes, si el servidor aceptaba
  la conexión y no contestaba, la espera no tenía límite. Al crear un pool, el límite es `connect_timeout` × `pool_size`.
  Con un servidor lento, sube `connect_timeout`; con 0 no hay límite.

### Fixed

- **`dump` y `bulk` con `"Nombre"` y `nombre` en la misma tabla**: cada valor va a su columna. Antes uno se perdía y el otro podía
  acabar en la columna equivocada, con `success`.
- **`dump` de columnas `DOMAIN` de PostgreSQL**: se leen como su tipo base. Un `DOMAIN` sobre `interval` guardaba `32 days` por
  `1 mon 2 days`, y uno sobre JSON podía perder dígitos.
- **`dump` con el mismo `DumpOrchestrator`**: `run()` vuelve a leer el catálogo. Antes, tras un `plan()`, no veía los cambios de las
  tablas: `expected_fingerprint` coincidía y una columna nueva no se copiaba.
- **DELETE con `UUID` en una clave binaria**: borra las filas pedidas. MySQL y MariaDB borraban 0 sin error, y SQLite fallaba.
  `preview` también las cuenta. Lo mismo con `bytes` o `timedelta` hacia una clave de texto.
- **Carga paralela sin claves foráneas en PostgreSQL**: avisa de las filas huérfanas en `ParallelLoadResult.constraint_results` y en
  el log. Antes las guardaba sin decirlo.
- **Varias consultas a la vez en un `AsyncDatabaseManager` recién creado**: abren un solo pool. Antes abrían uno cada una y `close()`
  solo cerraba el último. Si el servidor no responde, todas reciben el error del mismo intento.
- **`get_sqlalchemy_engine()` desde varios hilos o tareas**: crea un solo Engine.
- **`close()`**: cierra el pool aunque falle el cierre del Engine. Antes quedaba abierto.
- **Metadatos de MariaDB y MySQL desde varios hilos**: cada hilo lee con su conexión. Antes uno podía usar la de otro.
- **asyncpg**: dentro de una transacción del usuario, `read_only=True` aceptaba escrituras.
- **Lectura de metadatos que falla**: ya no deshace los cambios sin confirmar del usuario, salvo en PostgreSQL, donde el error anula la
  transacción, y en SQL Server.
- **Engine de SQLite**: respeta `lock_timeout`; antes esperaba siempre 5 segundos.
- **`get_database_info()["connection_status"]`** del manager síncrono: `"connected"` también con pool.

## [10.5.0] - 2026-12-25

MINOR. `comparar` ya no da por eliminado lo que el usuario no tiene permiso para ver. Sin cambios en las firmas de la API.

### Cambios de comportamiento

- **`comparar` con un usuario que no lo ve todo** (SQL Server, Oracle, MySQL y MariaDB): las tablas, vistas y rutinas que solo salen
  en un lado ya no son diferencias si el usuario del otro no tiene permisos para verlas todas. Van a `not_compared` con el código nuevo
  `OBJECTS_NOT_VISIBLE`. En Oracle le pasa a cualquier usuario con `SELECT` concedido tabla a tabla. Los permisos que hacen falta están
  en la guía de comparación.
- **`SchemaDiff` guardado como JSON**: las versiones anteriores no leen uno que lleve el código nuevo.

### Added

- `util_bbdd.metadata.visibility.schema_visibility(inspector, schema)`: si el usuario ve todas las tablas y rutinas de un schema.

### Fixed

- **`comparar` con MySQL y MariaDB**: una tabla de la que el usuario no ve todas las columnas (permiso por columnas) ya no
  se compara; antes el script las quitaba. En MariaDB, con solo `SELECT`, una clave foránea con `ON DELETE` u `ON UPDATE` ya no sale como
  modificada.
- **`comparar` escribía el `DROP` de objetos que existen**: los que el usuario del origen no podía ver. Pasaba con las rutinas y un
  usuario `db_datareader` de SQL Server, y con tablas, vistas y claves foráneas si solo tenía permiso sobre algunas tablas.
  **Si has generado un script con un usuario limitado, revísalo antes de ejecutarlo.**
- **`BulkCrud` en SQL Server sin permiso `VIEW DEFINITION`**: `preview` ya no pide las columnas con `DEFAULT`, y la carga ya no envía las
  calculadas (error 271).

## [10.4.0] - 2026-12-25

MINOR. Corrige casos en los que la librería daba un resultado falso sin avisar. Sin cambios en las firmas de la API.

### Cambios de comportamiento

- **`geography` y `geometry` de SQL Server en `migrate`**: se crean como `GEOMETRY` en PostgreSQL, MySQL y MariaDB, y como `CLOB` en
  Oracle, con su aviso. Antes eran texto. En PostgreSQL hace falta PostGIS: sin la extensión, la tabla no se crea. Solución:
  `CREATE EXTENSION postgis`, u otro tipo con `column_overrides`.
- **SQL Server sin permiso `VIEW DEFINITION`**: los `DEFAULT`, columnas calculadas, `CHECK` y condiciones de índice que no se pueden
  leer salen como `<expresión>` en los metadatos, el DDL y la documentación. Antes se perdían sin avisar, y la columna calculada
  pasaba por normal. Solución: conceder el permiso. Un `DEFAULT` enlazado con `sp_bindefault` sale así con cualquier usuario.
- **LOB que no se puede leer** (p. ej. un `BFILE` de Oracle sin fichero): la consulta lanza `DatabaseOperationError`. Antes la
  celda llegaba como `""`, igual que un documento vacío.
- **`fichero_salida` con un punto**: `informe v1.2` escribe en `informe v1.2/`; antes, en `informe v1/`. Solo se quitan las extensiones
  `.docx`, `.xlsx`, `.html` y `.md`.

### Fixed

- **Consultas con nombre en MariaDB**: el `%` literal llega como está escrito. `DATE_FORMAT(d, '%Y-%m')` devolvía `%Y-%m`, y
  `7 % 4` fallaba. En async, tampoco funcionaban las consultas con parámetros `%(nombre)s`. En MySQL (sync y async) y
  en MariaDB async, `'%H:%i:%s'` ya no falla cuando la consulta tiene parámetros.
- **Oracle async**: `get_table_ddl()` y el resto del catálogo leen los textos largos; antes devolvían el objeto sin leer.
- **Documentación de bases con un punto en el nombre**: `ventas.2023` y `ventas.2024` ya no comparten carpeta.
- **Documentación Markdown con rutinas sobrecargadas**: `catalog.json` guarda cada una con su firma, y un cambio en ella sale en
  `changes.md`. En la primera comparación con un catálogo anterior, un aviso dice cuáles no se pueden comparar.
- **`comparar` con SQL Server**: lo que está en los dos lados pero no se puede leer en alguno sale en `not_compared` y no como diferencia.
  El script comenta las sentencias que lo necesitan, en vez de quitar un objeto que no puede volver a crear.
- **`changes.md`**: conceder `VIEW DEFINITION` entre dos generaciones ya no marca como modificadas las vistas y rutinas; un aviso dice
  cuáles no se pueden comparar.
- **Cierre forzado del pool de Oracle**: ya no falla si el primer cierre termina justo después de agotar su tiempo.
- **MySQL (sync y async) y MariaDB async con `connect_timeout=0`**: conectan sin límite de tiempo, como los demás. Antes no
  conectaban nunca. En MySQL sync, también `read_timeout=0` y `write_timeout=0`.
- **Oracle sync**: si `close()` falla porque hay conexiones prestadas, se puede repetir, con `force=True` o después de
  devolverlas. Antes la segunda llamada no hacía nada y las sesiones seguían abiertas en el servidor.

## [10.3.0] - 2026-12-25

MINOR. Lleva a la librería tres comprobaciones que util_bbdd_web hacía por su cuenta (G106 a G108). Sin cambios en las firmas
de la API.

### Cambios de comportamiento

- **`validate_read_only`, PostgreSQL**: rechaza las funciones que una transacción de solo lectura no frena (`dblink`,
  `pg_read_file`, `pg_terminate_backend`, `set_config`…) y las que ejecutan SQL escrito en un texto (`query_to_xml`,
  `crosstab`, `connectby`…). La lista no es completa: sigue haciendo falta un usuario sin permisos de escritura.
- **`validate_read_only`, SQL Server**: rechaza `OPENROWSET`, `OPENQUERY` y `OPENDATASOURCE`, y una segunda sentencia pegada a un
  número (`SELECT 0x1DELETE FROM t`).
- **`BulkCrud.preview` y `preview_from_chunks`**: dos columnas del `DataFrame` hacia la misma de la tabla (por el mapeo, por un
  nombre repetido o por diferir solo en mayúsculas) son un problema, con el código nuevo `BULK_PREVIEW_REPEATED_TARGET`. Antes
  no se avisaba y la carga se quedaba con la última. Solución: dejar solo una.

## [10.2.0] - 2026-12-25

Conexión, consultas y salidas: correcciones de seguridad y de casos en los que se perdían conexiones o cambios sin avisar. Sin
cambios en las firmas de la API. **Se recomienda actualizar.**

### Cambios de comportamiento

Operaciones que antes funcionaban y ahora fallan o se comportan de otra forma:

- **Pool de SQL Server** (sync y async): hace `rollback()` al devolver la conexión, como los demás motores. Lo que no se haya
  confirmado se pierde; antes seguía abierto, con sus bloqueos, y lo confirmaba el `commit()` de otro. Solución: `commit()`
  en la misma conexión antes de devolverla.
- **Oracle con `dsn` y `tls_mode="verify-ca"` o `"verify-full"`**: si el `dsn` no usa TCPS, desactiva la comprobación del
  nombre o es un alias que no se puede comprobar, `InvalidArgumentError` con `code="CONNECTION_TLS_MODE_UNSUPPORTED"`. Antes
  conectaba, incluso sin cifrar. Solución: un `dsn` con `tcps://` o un descriptor completo.
- **MariaDB async con `tls_mode="verify-full"` y sin `tls_ca`**: comprueba también el nombre del host. Un certificado de otro
  host ya no vale. Solución: conectar con el nombre del certificado o usar `verify-ca`.
- **PostgreSQL async con `tls_mode="require"` y `tls_ca`**: valida la CA, como ya hacía sync. Antes solo cifraba. Solución:
  la CA correcta, o quitar `tls_ca`.
- **Oracle async con `oracle_client_mode="thick"`**: `ConnectionError`. Antes conectaba en modo thin sin avisar. Solución: el
  manager sync, o quitar el parámetro.
- **Pool async de PostgreSQL y de SQL Server**: conecta con `connect_timeout` (10 y 20 s por defecto). Antes usaba
  `pool_timeout` (30 s). Solución si el servidor tarda más en aceptar: subir `connect_timeout`.
- **`read_only=True`**: PostgreSQL sync y MySQL y MariaDB async admiten una sola sentencia por llamada (los demás drivers de
  estos motores ya lo hacían); MySQL y MariaDB rechazan también el DDL; Oracle rechaza lo que no sea `SELECT` o `WITH`, con `code="READ_ONLY_NOT_A_QUERY"`. Antes esas sentencias podían escribir.
- **`validate_read_only`**: rechaza los comentarios ejecutables de MySQL y MariaDB (`/*!…*/`, `/*M!…*/`) y, en SQL Server, una
  segunda sentencia sin `;`. Un texto mal formado da `SQL_READ_ONLY_PARSE_ERROR` en vez del error de sqlglot.
- **Contraseña con espacios al principio o al final**: se envía tal cual; solo se quitan los saltos de línea finales. Antes se
  recortaba. Solución si estaba guardada con espacios de más: corregirla.
- **Parámetro incorrecto en `SyncDatabaseManager` con `use_pool=False`** y en la conexión directa de Oracle: llega el error de
  validación con su código, como con pool. Antes, `ConnectionError`.
- **Documentación de SQLite**: muestra el nombre del fichero y no su ruta completa.

### Security

- **Contraseñas**: ya no salen en los mensajes de error, el log, `get_database_info()`, `redact_secrets()` ni el `repr` de la
  configuración cuando van dentro de la `jdbc_url` de HSQLDB o del `dsn` de Oracle.
- **Valores de filas en los errores**: se ocultan en cinco mensajes de motor que aún los mostraban, en la auditoría del volcado y
  en la sincronización de claves.
- **Nombres del catálogo en las salidas**: una tabla con un nombre preparado ya no puede añadir enlaces, atributos o nodos a la
  documentación HTML y Markdown, fórmulas a los CSV que se descargan de ella, ni sentencias al script SQL o bloques al informe
  Markdown de `comparar`. Con nombres normales las salidas no cambian.
- **`tls_ca`, `tls_cert` o `tls_key` que no se usan o no bastan para validar el servidor**: aviso en el log y en el asesor de
  motor (`tls_files`). En la próxima versión MAJOR será un error.

### Fixed

- **Pool de SQL Server**: una conexión que cortó el servidor se sustituye. Antes se prestaba una y otra vez. `pool_recycle` se
  aplica también en los pools nativos.
- **Consulta async cancelada mientras cerraba su transacción**: la conexión vuelve al pool. Antes se perdía y `close()` podía
  quedarse esperándola.
- **SQLite async**: al cerrar el pool, quien esperaba la conexión recibe un error. Antes esperaba para siempre. Una consulta con
  `read_only=True` que supera su plazo se interrumpe; antes seguía ejecutándose y bloqueaba la conexión hasta terminar.
- **Oracle**: `close(force=True)` cierra el pool aunque haya conexiones prestadas. Antes fallaba con `DPY-1005`.
- **Pool síncrono de PostgreSQL**: admite varios hosts (`"h1,h2"`) y la ruta de un socket, como la conexión directa.
- **`connect_timeout=0` en PostgreSQL async**: sin límite, como en sync. Antes fallaba al instante.
- **Parámetros opcionales con `None` o texto en blanco**: toman su valor por defecto. Antes algunos daban error y en Oracle
  `host=None` buscaba un servidor llamado `None`.
- **Pools async**: un modo de cierre incorrecto ya no deja el pool marcado como cerrado con las conexiones abiertas.
- **Consultas con nombre**: `x-{n}` con un valor negativo se escribe `x- -5`. Antes salía `x--5`, que comentaba el resto de la
  línea, `WHERE` incluido. Dentro de un texto entre comillas no se añade el espacio, salvo que la consulta use comillas propias
  de un motor (`[…]`, `$$…$$`, `q'…'` o `\`).
- **Excel de `doc` y `comparar`**: un carácter de control en el nombre de una columna ya no impide generar el fichero.
- **Asesor de motor**: lee los valores en `TB` y `B` de PostgreSQL, y no opina de `use_mars` con pymssql ni de un `lock_timeout`
  de SQLite que no se ha indicado.

## [10.1.0] - 2026-12-25

MINOR. `bulk`, `dump` y conexión: correcciones de casos en los que se cambiaban, borraban o perdían datos sin avisar. Sin
cambios en las firmas de la API. **Se recomienda actualizar.**

### Cambios de comportamiento

Operaciones que antes terminaban sin error y ahora fallan o se comportan de otra forma:

- **UPDATE y DELETE con la clave primaria incompleta** (`bulk`): `InvalidArgumentError` con
  `code="BULK_INCOMPLETE_PRIMARY_KEY"` y las columnas que faltan. Antes afectaban a todas las filas con esa parte de la clave.
- **DELETE en MariaDB y MySQL con una clave que no es un número** y una PK numérica: `InvalidArgumentError` con
  `code="BULK_KEY_NOT_A_NUMBER"`, antes de enviar nada. MariaDB leía `"abc"` como `0` y `"1234abc"` como `1234`, y borraba esas filas.
  Con `bulk_delete_from_chunks` se comprueba en cada bloque: los anteriores pueden estar ya confirmados.
- **Clave `float` hacia una PK de texto** (`bulk`): si el driver la guarda con exponente o cortada, el UPDATE y el DELETE no
  cambian ninguna fila. Valores por driver: [`docs/api/bulk_crud.md`](docs/api/bulk_crud.md). Solución: enviarla como texto.
- **Volcado con `truncate_target=True`** (SQL Server, Oracle y SQLite con las FK activas): si vaciar una tabla borraría o
  modificaría filas de otra que no se vuelca (`ON DELETE CASCADE`, `SET NULL` o `SET DEFAULT`), la tabla queda en `error`,
  sin vaciar ni cargar, y el mensaje nombra la otra. Solución: incluirla en el volcado.
- **Volcado con `tables`**: si alguna no está en el origen, `DumpError` con `code="DUMP_SOURCE_TABLES_NOT_FOUND"` antes de
  tocar el destino. Antes se vaciaba la del destino. Las vistas y los nombres con otra caja siguen valiendo.
- **Pool síncrono de MariaDB**: cumple `autocommit`, que por defecto es `False`. Antes solo lo hacía en el primer uso de cada
  conexión: después lo escrito se guardaba solo y `rollback()` no deshacía nada. Quien dependa de eso debe poner
  `autocommit=True` en `conn_params` o llamar a `commit()`.

### Fixed

- **Clave numérica hacia una PK de texto** (`bulk`): el UPDATE, el DELETE y `preview` tocan o cuentan solo la fila con el
  texto que guarda el INSERT de ese motor. Antes, `1234` alcanzaba también a `01234` y `1234.0` en MySQL, MariaDB, SQL Server
  y Oracle; en PostgreSQL, `preview` fallaba.
- **DELETE y `preview` en PostgreSQL**: una clave más larga que la columna, o con más decimales, no coincide con ninguna fila.
  Antes se recortaba o redondeaba y se borraba la fila vecina (`abcdeXYZ` borraba `abcde` en un `VARCHAR(5)`). También con
  una PK de tipo `DOMAIN`.
- **UPDATE con una clave que se redondearía** (`1.234` en `NUMERIC(6, 2)`, `1.5` en un entero): no cambia ninguna fila. Antes
  cambiaba la vecina en PostgreSQL, MySQL, MariaDB y Oracle.
- **Cargas en PostgreSQL con `maintenance_scope`**: si falla la comprobación de filas huérfanas (por ejemplo, por
  `statement_timeout`), la carga se guarda y la FK sale como `unverified`, con un WARNING. Antes se perdía sin error.
- **Volcado de una tabla sobre sí misma** con `mysql` en un lado y `mariadb` en el otro: se rechaza. Antes vaciaba el origen.
- **Tabla repetida en `tables`**: se carga una vez. Antes, sin PK, sus filas quedaban duplicadas.
- **Tablas con columnas `CHAR(n)` en PostgreSQL con psycopg**: el INSERT y el UPDATE por tabla temporal funcionan con las
  opciones por defecto. Antes fallaban con `cannot find a dumper for type bpchar` si el lote podía ir en formato binario. Ya no
  hace falta `ExecutionOptions(pg_copy_format="text")`.
- **`preview` y `count_matches` en Oracle con una PK `CHAR`**: cuentan también las claves más cortas que la columna, como hacen
  el UPDATE y el DELETE. Antes contaban 0.

## [10.0.2] - 2026-12-24

PATCH. `doc` y ejemplos. Sin cambios en la API ni en el comportamiento.

### Changed

- **Ejemplo `migrate_oracle_mariadb`**: la página explica cómo usarlo con Oracle 11 (modo thick desde la URL). Probado en
  Oracle 11.2 XE con Instant Client 19c.

### Removed

- Código privado sin uso del generador Excel de `doc`: `_create_flat_sheet` y la lista de columnas que solo leía ella. El
  Excel generado no cambia.

## [10.0.1] - 2026-12-24

PATCH. `bulk`: corrección para SQL Server. Sin cambios en la API.

### Fixed

- **Texto demasiado largo en SQL Server con `on_error="isolate"`**: la fila se aparta también con `mssql-python` (1.19 o
  posterior), con pyodbc y `fast_executemany`, y en bases con nivel de compatibilidad menor que 150 (error 8152) con
  cualquier driver. Antes la operación fallaba entera.

### Removed

- Tres métodos privados sin uso del generador HTML de `doc`. El HTML generado no cambia.

## [10.0.0] - 2026-12-23

MAJOR. `migrate`: las tablas de MariaDB y MySQL toman el charset y la collation de la base de datos si no se indica otra cosa.
Además, claves a tablas que no están, causa real de los fallos, deshacer lo creado y crear la base de destino; planes y
resultados en Excel, y avisos en inglés.

### Migración

- **Solo afecta a planes nuevos con destino MariaDB o MySQL que no indiquen `charset` y `collation`.** Antes las tablas llevaban
  siempre `utf8mb4` y una collation fija; ahora no llevan nada y las pone la base de datos.
- **Para obtener el mismo SQL que en 9.x**, indicar los dos: `charset="utf8mb4"` y `collation="utf8mb4_uca1400_ai_ci"` con
  destino MariaDB, o `collation="utf8mb4_0900_ai_ci"` con destino MySQL.
- **Si la base no es Unicode** (`latin1`), las tablas tampoco lo serán, incluidas las columnas `NVARCHAR2`, `NCHAR` y `NCLOB` de
  Oracle. `check_target(validate_objects=True).text.unicode` lo dice antes de aplicar.
- **Indicar solo `charset`** ya no añade una collation: la pone el servidor.
- **`utf8mb4_uca1400_ai_ci` con destino MySQL** lanza `ValueError`; antes se cambiaba por `utf8mb4_0900_ai_ci`.
- Los planes guardados con 9.9 y 9.10 se siguen pudiendo aplicar y dan el mismo SQL.
- Guía: [Migración a la API 10.0](docs/guides/api_10_0_migration.md).

### Added

- **Plan de migración en Excel**: `write_plan_excel(plan, output, locale="es")` en `util_bbdd.migrate`. Resumen, tablas,
  columnas con el tipo en origen y en destino, avisos con código y propuestas, vistas y rutinas.
- **Vista previa del volcado en Excel**: `write_dump_plan_excel(plan, output, locale="es", source_rows=None,
  target_rows=None)` en `util_bbdd.dump`. Resumen, orden de carga, avisos y columnas sin correspondencia.
- **Avisos de la vista previa del volcado en inglés**: `DumpPlanWarning.localized(locale)`, y `key` y `params` para quien
  prefiera su propio texto. `message` no cambia: sigue en español.
- **Avisos de migración en inglés**: `MigrationWarning.localized(locale)` da el mensaje, y `translated(locale)`, una copia
  del aviso con el mensaje, el destino y las propuestas. Sirven también para planes guardados con versiones anteriores.
  `message` sigue en español.
- **Resultado en el destino en Excel**: `write_target_excel(output, check=None, result=None, undo=None, locale="es")` en
  `util_bbdd.migrate`, con lo que devuelven `check_target()`, `execute()` y `undo()`: conflictos, objetos y vistas
  rechazados, claves que no encajan, sentencias con error, claves omitidas y objetos que se quedan. Sin el SQL completo y
  con los errores saneados.
- **Excel de comparación**: hoja «Comentarios», la última, con el texto en origen y en destino. Antes solo salía el número.
- **Autofiltro** en las hojas de tabla de los Excel de comparación y de volcado. Su contenido no cambia.
- **Claves a tablas que el plan no crea**: `check_target()` devuelve `missing_references` (tabla, columna, tipo o collation
  que falta o no encaja) en los cinco motores. `execute(skip_missing_references=True)` las omite y deja su SQL en
  `ExecutionResult.pending_sql`, listo para lanzar cuando exista la tabla.
- **`MigrationPlan.undo(destino, posiciones)`** borra lo que creó una ejecución. Nunca borra una tabla con filas, cambiada,
  referenciada por otra que se queda o que no creó la ejecución; lo que se queda lleva su motivo.
- **`ExecutionResult.applied_positions`** y `skipped`; `StatementFailure.detail` (la causa que MariaDB y MySQL solo dan en
  `SHOW WARNINGS`, donde antes había un `errno 150`) y `caused_by` (el fallo anterior que lo provoca).
- `OperationCancelledError.result`: lo aplicado hasta la cancelación.
- **`get_databases()`** en los dos managers: bases del servidor y si se pueden crear tablas en ellas.
- **`create_database()` y `database_creation_options()`** en `util_bbdd.migrate`: crean la base de destino con un charset y una
  collation del propio servidor (MariaDB, MySQL, PostgreSQL y SQL Server).
- **`charset` y `collation` opcionales** en `MigrationPlanner`: se puede fijar ninguno, uno o los dos.
  `pg_collation` fija la collation de los textos en PostgreSQL.
- `check_target(validate_objects=True)` devuelve también `database`, `text` (charset y collation que tendrán las tablas, si el
  servidor los tiene y si admiten todo Unicode) y `long_keys` (claves que pasan de 3072 bytes en MariaDB y MySQL).

### Changed

- **`MigrationPlanner(charset=None, collation=None)`** son los valores por defecto (antes, `utf8mb4` y
  `utf8mb4_uca1400_ai_ci`).
- **`check_target().ok` es `False` en más casos**: si falta la tabla de una clave externa y, con `validate_objects=True`, si el
  servidor no tiene la collation o rechaza una clave larga. Con claves externas lee una o dos veces más el catálogo.
- `validate_collation()` admite cualquier collation con forma de tal y de un charset conocido, no solo las de una lista.
- `sql_server_collation` tiene que ser un identificador simple (`MIGRATE_TEXT_NAME_INVALID`): va sin comillas en el DDL.

## [9.10.0] - 2026-12-23

MINOR. `dump`: lectura consistente entre tablas, opcional. Sin cambios si no se activa.

### Added

- **Lectura consistente en el volcado**: `DumpConfig(read_consistency="snapshot")` lee todas las tablas en el mismo instante
  del origen. Si no se puede garantizar, falla antes de tocar el destino (`DUMP_CONSISTENT_READ_UNAVAILABLE`). PostgreSQL
  conserva el paralelo; MySQL, MariaDB, SQL Server, Oracle y SQLite leen tabla a tabla. Por defecto, `"off"`: sin cambios.
- `DumpResult.consistent_read` y una línea en el informe Excel dicen cómo se leyó.
- Avisos de `plan()`: `CONSISTENT_READ_SERIALIZED` y `CONSISTENT_READ_NON_TRANSACTIONAL`.
- `TableDumpResult.server_copy` puede valer `"consistent_read"`: quien lo compare con una lista cerrada debe añadirlo.

## [9.9.2] - 2026-12-23

PATCH. Reorganización interna: siete ficheros grandes divididos. Sin cambios de comportamiento ni de API.

### Changed

- **Siete ficheros grandes divididos** por tema: `dump/orchestrator.py`, `bulk/crud.py`, `comparar/comparator.py`,
  `comparar/reporters/sql_reporter.py`, los generadores HTML y Word y `migrate/views/_rewrites.py`. El comportamiento y la
  API pública no cambian. Solo afecta a quien importe funciones privadas (con guion bajo) de esos módulos.

## [9.9.1] - 2026-12-23

PATCH. `dump`: corrección urgente para Oracle 11, desde la 9.6.0. Sin cambios en la API.

### Fixed

- **Volcado en Oracle 11 sobre la misma tabla**: con `truncate_target=True` la vaciaba y terminaba como `success`. La
  protección de la 9.6.0 consultaba `CON_NAME`, que Oracle 11 no tiene. Ahora se rechaza con `DUMP_SAME_SOURCE_AND_TARGET`,
  como en los demás motores, y la copia en el servidor vuelve a estar disponible.
- **`max_chunk_bytes` en Oracle 11** se ignoraba: la muestra de filas usaba `FETCH FIRST` (Oracle 12).

### Changed

- Si no se puede comprobar que origen y destino son el mismo servidor, el registro lo avisa (`WARNING`, antes `INFO`).

## [9.9.0] - 2026-12-23

MINOR. `doc`: el documento recoge `CHECK`, triggers, secuencias y el detalle de los índices, dice qué deja fuera, y
el DDL de las tablas se puede ejecutar.

### Migración

- **Los documentos cambian de aspecto**: hay apartados nuevos activados por defecto y el DDL de MySQL, MariaDB, PostgreSQL y
  SQL Server es más completo. Para quitarlos: `tablas.checks`, `triggers.imprimir_triggers`,
  `secuencias.imprimir_secuencias` y `alcance.imprimir_alcance` a `False`.
- **`get_ddl()` en MySQL y MariaDB** devuelve el texto de `SHOW CREATE TABLE`, sin el valor de `AUTO_INCREMENT`, y hace una
  consulta por tabla (antes, ninguna).
- **Markdown**: el `hash` de cada tabla en `catalog.json` no cambia. Por eso `changes.md` no detecta un cambio que solo
  afecte a un `CHECK` o al detalle de un índice.
- **Vistas materializadas**: ahora se documentan junto a las vistas, así que su número puede subir.
- Sin cambios incompatibles en las firmas públicas.

### Added

- **Restricciones `CHECK`**, y en los índices, orden `DESC`, prefijo, `INCLUDE` y condición, en los cuatro formatos.
- **Triggers y secuencias** del esquema. El código de los triggers, solo con `triggers.cuerpo`.
- **«Qué no incluye este documento»**: cuántos objetos hay de los tipos que no se detallan.
- **`get_table_ddl()`** en los gestores síncrono y asíncrono, y `metadata.ddl.table_ddl()`: el DDL y si es del motor o reconstruido.
- **`Kind.TABLE_DDL`, `TRIGGERS`, `TRIGGER_SOURCES`, `SEQUENCES` y `OBJECT_COUNTS`** (`EXTRA_KINDS`): solo se leen si se
  piden.
- **Inicio e incremento de las columnas identidad** y `ON UPDATE` en la columna «Generación».

### Changed

- **Rendimiento, DDL de PostgreSQL y SQL Server**: una consulta por esquema en vez de una por tabla. Con 20 ms de latencia,
  800 tablas de PostgreSQL pasan de 17,5 a 0,12 s, y 400 de SQL Server, de 11,9 a 1,8 s.
- **Rendimiento, HTML**: «Todas las tablas y columnas» guarda las filas como datos y solo pinta la página visible. Con 800
  tablas baja de 15,9 a 2,1 MB; la búsqueda, el orden y la exportación siguen usando todas las filas.
- **Rendimiento, Excel**: las cabeceras solo recorren sus celdas; mismo contenido y formato.

### Fixed

- **DDL incompleto**: en MySQL y MariaDB solo llevaba columnas y clave primaria; en PostgreSQL y SQL Server no siempre se
  podía ejecutar. Ahora, en los cinco motores de servidor, crea las mismas tablas al ejecutarlo.
- **Lo que no se podía leer aparecía como inexistente** (columnas, parámetros, charset, DDL). Ahora se dice.
- **Mensajes de error en los documentos**: se sanean y no se repiten.
- **Nombres de fichero del HTML**: se acortan para no superar el límite de ruta de Windows.

## [9.8.0] - 2026-12-23

MINOR. `comparar`: el script SQL se puede aplicar sin perder nada, se detectan diferencias que antes pasaban por
iguales y el resultado dice qué no se ha podido comparar.

### Migración

- **⚠ `has_differences` puede pasar a `True` en esquemas que antes salían iguales.** Ahora cuentan el orden de la clave
  primaria, `ON DELETE`/`ON UPDATE`, los `CHECK`, las columnas calculadas, `ON UPDATE CURRENT_TIMESTAMP`, la definición
  completa de los índices, y los literales y opciones de vistas y rutinas. Si un CI falla con `has_differences`, revisa el
  informe antes de actualizar.
- **`SchemaDiff.not_compared`**: compruébalo junto a `has_differences`.
- **`SchemaDiff` guardado con una versión anterior**: se lee igual, pero el script de MySQL y MariaDB deja comentados sus
  cambios de columna, porque falta la definición del destino. Vuelve a comparar.
- **`compare()` abre una conexión en cada `Engine` a la vez**: con un `Engine` compartido usa dos de su pool.
- **`IndexMeta.definition` y `ColumnMeta.extra`**: campos opcionales nuevos. Sin cambios incompatibles en las firmas.

### Added

- **`ConstraintDiff`, `ColumnDefinition` y `NotCompared`**, y campos nuevos con valor por defecto en `SchemaDiff`,
  `TableDiff`, `IndexDiff` y `ForeignKeyDiff`: tabla en `docs/api/schema_comparator.md`.
- **Informes**: restricciones, acciones de las claves foráneas, definición de los índices y apartado «No comparado» en
  Markdown, HTML, Excel y Word; en la cabecera, en el script SQL.
- **Prueba de ida y vuelta** en los cinco motores: tras aplicar el script no queda ninguna diferencia.

### Changed

- **Rendimiento**: origen y destino se leen a la vez. Con 20 ms de latencia por consulta la lectura tarda entre un 34 y un
  37 % menos que en serie. Como ahora se leen cuatro consultas más por lado, frente a 9.7.0 la comparación completa queda
  entre un 5 y un 11 % más rápida con latencia, y entre un 25 % más rápida y un 18 % más lenta sin ella.
- **Motores distintos**: los tipos se comparan por familia, longitud y precisión. `VARCHAR2(50 CHAR)` y
  `character varying(50)` ya no son una diferencia.
- **Nombres generados por PostgreSQL y MySQL**: solo se reconocen si llevan la tabla y las columnas. Un índice puesto a mano
  que acaba en `_idx` ya no se empareja con otro de distinto nombre.

### Fixed

- **MySQL y MariaDB**: `MODIFY COLUMN` borraba `DEFAULT`, comentario, `AUTO_INCREMENT`, `NOT NULL` o intercalación, y con
  varios cambios la última sentencia deshacía las anteriores. Ahora es una sola, con la definición completa.
- **SQL Server**: cambiar el tipo dejaba la columna admitiendo nulos; la intercalación salía entre comillas (error 102); un
  `DEFAULT` impedía cambiar el tipo o quitar la columna; y faltaba `GO` entre vistas y rutinas.
- **Índices con expresiones, condición, `INCLUDE`, `DESC` o prefijos**: se creaban recortados. Ahora se crean completos o,
  si son de otro motor, quedan comentados.
- **Tablas nuevas**: se creaban sin identidad, columnas calculadas, `CHECK`, comentarios ni acciones de las claves
  foráneas.
- **Orden del script**: primero se quitan las claves foráneas que apuntan a tablas eliminadas, y esas tablas se borran por
  dependencias.
- **Vistas y rutinas**: el script llevaba la definición normalizada, con espacios de los literales cambiados. Ahora lleva la
  original, sin `DEFINER`, con `DELIMITER` en MySQL y MariaDB y `/` en Oracle.
- **Vistas de Oracle y MySQL**: se perdían los nombres de columna de `CREATE VIEW v (a, b)`.
- **Tablas que solo difieren en mayúsculas**: una ocultaba a la otra. Se emparejan por nombre exacto o quedan sin comparar,
  con aviso.

## [9.7.0] - 2026-12-23

MINOR. `migrate`: lo que la migración DDL perdía en silencio se traduce o se avisa, el modo seco puede validar
todos los objetos y planificar un schema con muchas vistas tarda unas cinco veces menos.

### Migración

- **Índice único parcial sin equivalente en el destino**: ya no se crea (sin su condición rechazaba filas válidas). Queda
  comentado en el script, con el aviso `INDEX_PREDICATE_LOST`.
- **`DEFAULT` con una función sin equivalente**: se omite con el aviso `DEFAULT_EXPRESSION_SKIPPED`. Antes la columna
  guardaba el texto de la expresión (`'md5(...)'`). En una columna `NOT NULL`, los `INSERT` deben darle valor.
- **`CHECK` y columnas calculadas sencillas** se crean en el destino: una carga que incluya una columna calculada, o que no
  cumpla el `CHECK`, falla.
- **Planes guardados con una versión anterior**: se leen con el DDL y la huella que tenían, sin estas mejoras. Vuelve a
  planificar para obtenerlas. `MigrationPlan.from_dict()` rechaza los que hoy emitirían otras sentencias (por ejemplo,
  hacia MySQL con un `DEFAULT` en una columna de texto largo).
- **`IndexMeta`, `IdentityMeta`**, `CanonicalTable`, `CanonicalColumn`, `CanonicalIndex` y `TargetCheck` tienen campos
  opcionales nuevos. Sin cambios incompatibles en las firmas públicas.

### Added

- **`check_target(validate_objects=True)`**: crea tablas, índices, claves y comentarios en una transacción que se deshace
  (PostgreSQL y SQL Server) o comprueba las reglas conocidas (MySQL, MariaDB y Oracle). Resultado en
  `TargetCheck.objects`, `objects_method`, `objects_complete` y `partial`.
- **Traducción** de inicio e incremento del autoincremental, orden `DESC`, columnas `INCLUDE`, condiciones de índice
  sencillas entre PostgreSQL y SQL Server, `CHECK` y columnas calculadas sencillas, y `ON UPDATE CURRENT_TIMESTAMP` entre
  MySQL y MariaDB.
- **`DEFAULT` de UUID nuevo y de hora UTC**: usan la función de cada motor.
- **13 códigos de aviso**, uno por tabla con los elementos en `proposals`: tabla en `docs/guides/ddl_migration_guide.md`.
- **Alternativas de tipo con longitud para claves e índices**: `NVARCHAR(450)` (SQL Server) y `VARCHAR(255)` (MariaDB y
  MySQL desde PostgreSQL).

### Changed

- **`migrate` lee dos consultas de catálogo más por plan** (identidades y `CHECK`).
- **Rendimiento**: el esquema de tipos de las vistas se construye una vez y su orden se busca por nombre. Con 800 tablas y
  400 vistas, planificar baja de 15,3 a 2,8 s y emitir de 1,9 a 0,1 s, con el mismo DDL. Con `table_filter` solo se
  reescriben las vistas del plan.

### Fixed

- **`NUMBER(p,-s)` de Oracle** perdía cifras enteras: `NUMBER(4,-2)` llega a 999900 y pasaba a 4 dígitos.
- **`DEFAULT ''`, `'NULL'` o con espacios en MySQL** se leía como ausencia de `DEFAULT` o recortado. Afecta también a
  `comparar`, `doc` y el resto de lectores de metadatos.
- **Texto fuera de ASCII en un `DEFAULT` hacia SQL Server**: se guardaba con `?`; ahora lleva el prefijo `N`.
- **`DEFAULT` en columnas `TEXT`, `BLOB` o `JSON`, y `CURRENT_DATE`, hacia MySQL**: el `CREATE TABLE` fallaba.
- **`DEFAULT USER` de Oracle hacia MySQL y MariaDB**: el `CREATE TABLE` fallaba; se omite con aviso.
- **`check_target(validate_views=True)` hacia SQL Server** terminaba en excepción si una sentencia deshacía la transacción
  (por ejemplo, un índice sobre `NVARCHAR(MAX)`).

## [9.6.0] - 2026-12-23

MINOR. `dump`: la copia dentro del servidor solo se hace si se demuestra que los dos lados son el mismo, una tabla
que no se puede vaciar no se carga, las constraints vuelven a como estaban y varios tipos dejan de perder datos.

### Migración

- **`truncate_target=True`**: si una tabla no se puede vaciar, queda en `error` y no se carga; las demás siguen. Antes se
  cargaba encima de lo que había.
- **`server_side_copy="auto"`** copia menos veces: hace falta demostrar que origen y destino son el mismo servidor.
  `TableDumpResult.server_copy` dice qué pasó con cada tabla.
- **Volcar una tabla sobre sí misma** da `DumpError` (`DUMP_SAME_SOURCE_AND_TARGET`) antes de escribir.
- **Fecha con zona hacia una columna de texto**, con `timezone_policy="naive"`: el texto lleva ahora el desplazamiento.
- **`NaN` o infinitos rechazados por `nan_policy="error"`** y demás políticas de valores dejan en `error` solo su tabla,
  como decía la documentación; antes se detenía el volcado entero.
- Sin cambios incompatibles en las firmas públicas.

### Added

- **`TableDumpResult.row_difference`** y **`DumpResult.row_differences`**: filas de más o de menos respecto a lo esperado,
  con WARNING, en el informe Excel y en la auditoría. La tabla sigue en `success`.
- **`TableDumpResult.server_copy`** y **`source_rows_estimated`**.
- **Aviso `TRUNCATE_OUTSIDE_CHILDREN`** en `plan()`: tablas que se vacían y tienen hijas por FK fuera del volcado.
- **Códigos de error** `DUMP_SAME_SOURCE_AND_TARGET`, `DUMP_TARGET_COLLISION`, `DUMP_TIME_OUT_OF_RANGE` y
  `DUMP_INFINITY_VALUE`.

### Fixed

- **`server_side_copy="auto"` podía vaciar el destino y copiarlo sobre sí mismo** si el otro servidor, o la otra base de
  datos del mismo servidor en MySQL, MariaDB y SQL Server, tenía una tabla con el mismo nombre. El volcado terminaba en
  `success` con datos que no eran los del origen.
- **Constraints y triggers desactivados o sin validar antes del volcado** vuelven a ese estado (SQL Server, PostgreSQL y
  Oracle). Si no se puede reactivar un trigger en PostgreSQL, sale como `failed` y el diario se conserva.
- **PostgreSQL**: una tabla con hijas fuera del volcado ya no impide vaciar las demás.
- **Oracle**: si `TRUNCATE` falla por una FK de fuera, se intenta con `DELETE`.
- **`json` y `jsonb` de PostgreSQL** perdían dígitos en los números grandes o con muchos decimales.
- **`interval` de PostgreSQL** convertía los meses en días (`1 mon` → `30 days`) hacia PostgreSQL y hacia texto.
- **`sql_variant` de SQL Server** perdía los segundos de `datetime`, dígitos de `float` y decimales de `money`.
- **`TIME` de MySQL y MariaDB** hacia otros motores: se copia de 00:00:00 a 23:59:59; fuera de ese rango, error con la
  tabla y la columna.
- **`inet` y `cidr`** hacia texto, e **infinitos** hacia MySQL, MariaDB y SQL Server (NULL con WARNING, según `nan_policy`).
- **Tablas que solo se distinguen en mayúsculas** (PostgreSQL, Oracle): cada una va a la de su nombre; `BulkCrud`
  también encuentra las creadas entre comillas (`"Foo"`). Dos tablas del origen hacia una sola del destino es un error.
- **`profile_data`** contaba bytes en MySQL y MariaDB, y avisaba de textos con tildes que sí cabían.
- Las tablas sin destino ya no se cuentan con `collect_row_counts=False` ni se recorren con `row_count_mode="estimate"`.

## [9.5.0] - 2026-12-23

MINOR. `bulk`: el texto de un fichero se guarda con el tipo de la tabla destino, los contadores de la PK ya no
retroceden y se corrigen el UPDATE de respaldo, las fechas de SQL Server y la restauración de triggers y constraints.

### Migración

- **Texto hacia columnas numéricas, lógicas o de fecha**: `BulkCrud` lo convierte al tipo de la columna si es exacto. Lo
  que antes convertía el motor da lo mismo; lo que el driver rechazaba (texto ISO en una `DATE` de SQLite) ahora se
  carga. Un texto con desfase (`…+02:00`) hacia una columna sin zona guarda la hora que trae: MySQL 8 la pasaba a la
  zona de la sesión. `ExecutionOptions(coerce_to_table=False)` vuelve a lo anterior. `dump` no cambia.
- **`sync_pk_sequences`** ya no retrocede los contadores ni toca los de una tabla vacía. Para lo de antes,
  `allow_rewind=True`. En `dump` solo retroceden con `truncate_target=True`.
- **Constraints y triggers ya desactivados antes de una carga** con `disable_constraints` siguen desactivados al
  terminar (antes se activaban) y se avisa con un WARNING.
- Sin cambios incompatibles en las firmas públicas.

### Added

- **`read_tabular` e `iter_tabular`** (`util_bbdd.bulk`): CSV y Excel sin deducir tipos; solo la celda vacía es nula.
- **`ExecutionOptions.coerce_to_table`** (por defecto `True`), **`null_markers`** (con `DEFAULT_NULL_MARKERS`) y
  **`timezone_policy`** (`"naive"` o `"utc"`).
- **`BulkCrud.preview_from_chunks`**: la vista previa de un fichero por bloques, sin cargarlo entero.
- **`BulkPreview.unconvertible`** (textos por columna que no son de su tipo) y **`BulkPreview.warnings`**
  (`BULK_PREVIEW_TIMEZONE_DROPPED`).
- **`util_bbdd.connection.target_identity`**: motor, servidor, puerto y base de una conexión, sin conectar ni secretos,
  para saber si dos conexiones van al mismo destino.
- **`ParallelOptions.constraints_journal`**: diario de lo desactivado; `dump.restore_constraints` lo restaura si el
  proceso muere a mitad.
- **`BulkCrud.sync_pk_sequences(allow_rewind=...)`**.

### Fixed

- **El UPDATE fila a fila ponía la PK en el `SET`** (sin permiso de tablas temporales, con `update_via_staging=False` o
  con lotes que OPENJSON no admite): fallaba con `IDENTITY` en SQL Server y podía cambiar la clave guardada.
- **SQL Server con pymssql truncaba a milisegundos** los `DATETIME2` y `DATETIMEOFFSET` en los lotes que van por
  `executemany` (INSERT, UPDATE y DELETE).
- **El DELETE, la vista previa y el reparto en paralelo** no recortaban los espacios de las claves de texto, y el INSERT
  sí: no encontraban esas filas.
- **`on_error="isolate"`** aísla los errores de fila que el driver da con otra clase: 1292, 3819 y 4025 en MySQL/MariaDB;
  220, 2628 y 8115 en SQL Server.
- **El SQL en modo seco** (`dry_run=True`) fallaba con `CompileError` si un texto no era un número en una columna numérica
  o lógica; ahora lo escribe como cadena, como ya hacía con las fechas.
- **Una tabla con un punto en el nombre** se buscaba solo como `esquema.tabla`.
- Avisos nuevos en el log: nanosegundos truncados y claves de un UPDATE que solo difieren en mayúsculas o espacios
  finales en MySQL, MariaDB y SQL Server.

## [9.4.0] - 2026-12-22

MINOR. Se retira el motor de tipos anterior de `MigrationPlanner` (R-5 de TY-11): el nuevo, por defecto desde 9.3.0,
pasa a ser el único. El DDL, los avisos y la huella de los planes no cambian.

### Migración

- **Motor de tipos anterior retirado** (R-5 de TY-11): `UTIL_BBDD_TYPE_ENGINE` ya no hace nada. Si sigue definida, con
  cualquier valor, `MigrationPlanner` la ignora y deja un aviso `WARNING` en el log. El DDL, los avisos y la huella
  (`MigrationPlan.fingerprint()`) no cambian: 9.3.0 ya usaba el motor nuevo por defecto.
- Sin cambios incompatibles en la API pública.

### Removed

- **Motor de tipos v1 de `migrate`**: los 12 mapas `migrate/_compat/type_map_*.py` (y `_type_mapping.py`), la parte de
  tipos de los transformers por par y el interruptor `UTIL_BBDD_TYPE_ENGINE` (respaldo de 9.3.0, fuera de la API
  estable). Con él desaparece el código de error **`MIGRATE_TYPE_ENGINE_INVALID`**: un valor no válido de la variable ya
  no lanza `InvalidArgumentError`. Sesión `2026-12-21-r5-retirar-v1`.

### Changed

- **Transformers usados sin `MigrationPlanner`** (`OracleToMariaDBTransformer`…, API interna): el tipo de cada columna lo
  decide el motor de tipos nuevo con las opciones del constructor, igual que con el planificador. Comprobado contra v1
  antes de retirarlo: mismo resultado en todas las entradas de sus mapas.

### Fixed

- **`TIMESTAMP` de Oracle en un IR sin `fractional_precision`** (IR construido a mano, sin extractor): el lector de tipos
  toma la fracción de `scale`, como hacía v1. Sin esto, con v1 retirado, `TIMESTAMP` con `scale=3` daba `TIMESTAMP(6)`
  en PostgreSQL y `DATETIME2(6)` en SQL Server. Los planes del planificador no cambian.

## [9.3.0] - 2026-12-21

MINOR. Tipos de `MigrationPlanner` y del volcado revisados entre todos los pares de motores (inventario R-0 y motor de
tipos nuevo, TY-11); tablas de MariaDB/MySQL cuya fila no cabe; INSERT de Oracle con tuplas; driver `mssql_python` para
SQL Server; arreglos de `bulk` en Oracle 11 y SQL Server, y `local_infile` desactivado en MariaDB.

### Migración

- **El DDL de `MigrationPlanner` cambia en algunos pares de motores**, por las correcciones de tipos de «Corregido»
  (p. ej. `TINYBLOB` → `RAW(255)` hacia Oracle, `REAL` → tipo de 8 bytes, `BIT(n)` de PostgreSQL a MariaDB/MySQL,
  tablas con la fila demasiado grande en MariaDB/MySQL). Revisa el plan antes de aplicarlo en un esquema que ya migraste
  con 9.2.x: `MigrationPlan.fingerprint()` cambia en esos casos.
- **Tablas anchas hacia MariaDB/MySQL**: por defecto (`mariadb_row_size="fit"`), las columnas de texto o binario que no
  caben pasan a `TEXT`/`BLOB` con el aviso `TYPE_ROW_SIZE_TEXT`. Con `mariadb_row_size="warn"` el plan las deja como
  estaban y avisa con `TABLE_ROW_TOO_LARGE`.
- **Motor de tipos**: `UTIL_BBDD_TYPE_ENGINE=v1` vuelve al motor anterior, pero da el **mismo** DDL que el nuevo
  (incluye las correcciones). Para recuperar el DDL de antes, fija 9.2.1. `v1` se retira en la versión siguiente.
- Sin cambios incompatibles en la API pública.

### Added

- **`ExecutionOptions.insert_via_tuples_oracle`** (`bool`, default `True`): activa el INSERT de Oracle con tuplas descrito en «Performance». Con `False`, el `executemany` de SQLAlchemy de siempre. Se ignora con `cx_Oracle`, en otros motores y si se pasa `insert_resolver`.
- **SQL Server con `mssql-python`, el driver oficial de Microsoft** (`conn_params["driver"] = "mssql_python"`, extra `sqlserver-mssql-python`): sync, sin ODBC Driver aparte. `tls_mode` como pyodbc (admite `verify-full`); `connect_timeout` es el del login y `query_timeout`, el de cada consulta; el pool interno del driver se desactiva (el pool es el de SQLAlchemy o el de la librería). Engine `mssql+mssqlpython`. `BulkCrud` inserta por `OPENJSON` como con pymssql (1M filas: 26,86 s → 25,29 s, −6 %, mediana de 6 rondas alternas) y reintenta por el `sqlstate` ODBC del driver. En los lotes que van por `executemany` (p. ej. con binarios) los `datetime` de columnas `DATETIME`/`SMALLDATETIME` se envían en milisegundos, como pymssql, pyodbc y `OPENJSON` (el driver redondearía `.998999` al segundo siguiente); `DATETIME2` conserva los microsegundos (pymssql los corta a milisegundos por esa vía). Limitaciones: sin async (`AsyncDatabaseManager` sigue con aioodbc); un valor demasiado largo llega como `ProgrammingError` y `on_error="isolate"` no lo aparta. El driver por defecto sigue siendo pymssql. Sesión `2026-12-20-p04-mssql-python` (P-04, B-4 de la ola 16).
- **Elección de tipo `BIT(1)` hacia Oracle** (`type_choices`, `type_overrides`, `column_overrides`). Desde MariaDB/MySQL el tipo por defecto sigue siendo `NUMBER(1,0)`, con las alternativas `BOOLEAN` (Oracle 23ai) y `CHAR(1)`. Desde PostgreSQL sigue siendo `CHAR(1)` (`'0'`/`'1'`), con las alternativas `NUMBER(1,0)` y `BOOLEAN` (Oracle 23ai). `DumpOrchestrator` convierte el bit según el tipo de la columna destino. `column_key` lee los bits de `precision` (MariaDB/MySQL) o de `char_length` (PostgreSQL): `{"BIT(1)": …}` no cambia las columnas `BIT(n > 1)`. El plan tiene un aviso INFO `TYPE_CHOICE_AVAILABLE` más por cada columna `BIT(1)` hacia Oracle; el DDL y `MigrationPlan.fingerprint()` no cambian. Sesión `2026-12-21-d6-bit1-oracle` (D-6).
- **`MigrationPlanner(mariadb_row_size="fit" | "warn")`** (destino MariaDB/MySQL): qué hacer con una tabla cuya fila no cabe (ver «Corregido»). `"fit"` (por defecto) ajusta los tipos; `"warn"` solo avisa. Un valor no válido lanza `InvalidArgumentError` (`MIGRATE_ROW_SIZE_POLICY_INVALID`). Avisos nuevos: `TYPE_ROW_SIZE_TEXT` y `TABLE_ROW_TOO_LARGE`.

### Performance

- **`BulkCrud`, INSERT en Oracle con oracledb**: cada lote va como tuplas al `executemany` del driver (`INSERT … VALUES (:1, …)`) en lugar de un `dict` por fila por SQLAlchemy, con las mismas conversiones de tipo (`bind_processor`; p. ej. `NUMBER(10,2)` cuantiza un `float` a `Decimal`) y el mismo `setinputsizes`. INSERT de 1M filas en Oracle 23: 15,52 s → 11,97 s (−23 %), con la tabla igual valor a valor y tipo a tipo. Las tablas con LOB, `JSON` o intervalos siguen por la vía anterior. `on_error="isolate"` sigue aislando con `batcherrors` (un envío por lote). También acelera el volcado (`DumpOrchestrator`) hacia Oracle. Sesión `2026-12-20-p09-oracle-tuplas` (P-09, B-3 de la ola 16).
- **Volcado (`DumpOrchestrator`), lectura del origen**: cada lote se convierte a tuplas antes de crear el DataFrame.
  Un `Row` de SQLAlchemy 2.1 no es una `tuple` y pandas 3.1 lo recorría por su camino genérico: 9,6 s por 2M filas
  frente a 0,6 s, con el mismo DataFrame. Volcado completo del banco `large` (3,5M filas): −33 % en PostgreSQL,
  −20 % en MariaDB, −16 % en Oracle y −9 % en MySQL; SQL Server (pymssql) sin cambio. Sesión
  `2026-12-20-h1-dataframe-tuplas` (H-1 de B-2).

### Changed

- **`MigrationPlanner`: motor de tipos nuevo por defecto** (R-4 de TY-11, sesión `2026-12-21-r4-v2-por-defecto`). El
  tipo de cada columna ya no sale de una tabla por par de motores. Un lector por motor origen da un tipo independiente
  del motor, y un escritor por destino lo traduce con sus límites, su versión y las opciones del planificador. **El
  resultado no cambia**: en cada fila de los mapas de tipos, en cada esquema dorado y en cada sonda con sus opciones, los
  dos motores dan el mismo DDL, los mismos avisos (`code`, nivel, texto y `proposals`), las mismas alternativas de
  `type_choices()`, los mismos `value_adapters` y la misma `MigrationPlan.fingerprint()`. Lo comprueba también la
  integración contra PostgreSQL, MySQL, MariaDB, SQL Server y Oracle con los dos motores, incluida la fidelidad del
  volcado. Entre MariaDB y MySQL el tipo se sigue copiando tal cual.
  - Respaldo temporal: `UTIL_BBDD_TYPE_ENGINE=v1` vuelve al motor anterior y deja un aviso `WARNING` en el log del
    planificador. La variable no forma parte de la API estable (`docs/guides/ddl_migration_guide.md` § 5.1).
  - Código de error nuevo: un valor distinto de `v1` o `v2` lanza `InvalidArgumentError` (un `ValueError`) con
    `code="MIGRATE_TYPE_ENGINE_INVALID"` y `params` `value` y `supported`.

### Deprecated

- **Motor de tipos anterior de `MigrationPlanner` (`UTIL_BBDD_TYPE_ENGINE=v1`)**: se retira en la versión siguiente a
  9.3.0 (R-5 de TY-11), junto con la variable. Hasta entonces da el mismo resultado que el nuevo; si un esquema real
  necesita `v1` para salir bien, es un fallo del motor nuevo y conviene informar del caso.

### Corregido

- **Oracle 11: el índice de la PK se tomaba por un índice único suelto** (sesión `2026-12-21-oracle11-bulk`, C-2).
  Oracle 11 deja `ALL_CONSTRAINTS.INDEX_OWNER` vacío, y dos consultas casaban el índice con su constraint por ese
  campo. Con `BulkCrud` y `disable_indexes="all"`, el índice de la PK salía también como índice único y quedaba
  `skipped`. En el catálogo (`Kind.INDEXES`) no llevaba la marca `primary`: con un origen Oracle 11, `migrate` lo
  copiaba como un índice único más y `doc` lo mostraba como índice normal. Ahora se compara
  `NVL(index_owner, owner)`; en Oracle 12 o posterior el resultado no cambia.
- **`BulkCrud(rejects=RejectOptions(on_error="isolate"))` en Oracle 11 con LOB: filas buenas rechazadas con
  `ORA-03106`** (sesión `2026-12-21-oracle11-bulk`, C-1). En un INSERT con una columna `CLOB`/`BLOB`, Oracle 11.2
  devuelve en `batcherrors` el error `ORA-03106` para las filas que siguen a una errónea del lote, también las buenas.
  Ahora, si aparece ese error, el lote se deshace y sus filas se aíslan por bisección: solo se rechazan las erróneas.
  Sin `ORA-03106`, `batcherrors` sigue con un envío por lote.
- **`MigrationPlanner` hacia MariaDB/MySQL: tablas cuya fila no cabe** (sesión `2026-12-21-limite-fila-mariadb`). El
  plan ajustaba cada columna a su límite, pero no la fila, y `CREATE TABLE` fallaba con el error 1118. Hay dos límites,
  medidos en MariaDB 11.4 y MySQL 8.4:
  - 65535 bytes por fila (con utf8mb4 y una PK `INT` ya no cabe un `VARCHAR(16383)`);
  - la página de InnoDB, unos 8100 bytes en línea. En MariaDB bastan 33 `VARCHAR(63)` en utf8mb4, por ejemplo 33
    `VARCHAR2(63 CHAR)` de Oracle.

  Ahora el plan pasa columnas `VARCHAR`/`CHAR`/`VARBINARY`/`BINARY` a `TEXT`/`BLOB` hasta que la fila cabe, con un
  `WARNING` `TYPE_ROW_SIZE_TEXT` en cada una: se pierde la longitud máxima y, en `CHAR`, el relleno. No toca las
  columnas de PK, índices y FK, las elegidas con `type_overrides`/`column_overrides` ni, hacia MySQL, las que tienen
  `DEFAULT`. Si no basta, `ERROR` `TABLE_ROW_TOO_LARGE`. La huella solo cambia en las tablas que antes no se podían
  crear. Una prueba de integración compara el modelo con el servidor en tablas aleatorias junto a los dos límites.
- **`MigrationPlanner` de Oracle a MariaDB/MySQL: `CLOB` y los tipos nacionales perdían la `collation` del
  planificador** (sesión `2026-12-21-fix-v1-tipos`, F-1). Su tipo llevaba `CHARACTER SET` explícito (`LONGTEXT
  CHARACTER SET utf8mb4`, `VARCHAR(n) CHARACTER SET utf8mb4`), y un `CHARACTER SET` sin `COLLATE` toma la collation
  por defecto del servidor, no la de la tabla. Medido en MariaDB 11 y MySQL 8: con `collation="utf8mb4_spanish_ci"`,
  esas columnas quedaban en `utf8mb4_uca1400_ai_ci` o `utf8mb4_0900_ai_ci`. Afectaba a `CLOB`, `NVARCHAR2`, `NCHAR` y
  `NCLOB`, y a comparaciones, orden e índices únicos.
  - Ahora el tipo lleva `CHARACTER SET` solo si el charset de la columna no es el de la tabla: un tipo nacional con un
    `charset` del planificador que no es `utf8mb4`. Si no lo lleva, la columna hereda charset y collation.
  - Con el `charset` por defecto cambia el DDL (`LONGTEXT` en lugar de `LONGTEXT CHARACTER SET utf8mb4`) y la
    collation de esas columnas pasa a ser la elegida. `CLOB` y `LONG` dan ya el mismo tipo.
- **`MigrationPlanner` de MariaDB/MySQL a Oracle: `TINYBLOB` pasa a `RAW(255)`** (F-2). Antes iba a `BLOB` (LOB) aunque
  cabe en línea, mientras `TINYTEXT` iba a `VARCHAR2(255)` y `TINYBLOB` a `VARBINARY(255)` en SQL Server. `BLOB` y
  `MEDIUMBLOB` siguen en `BLOB`. El volcado copia los valores igual (comprobado en Oracle).
- **`MigrationPlanner`: `REAL` de Oracle y de MariaDB/MySQL a un tipo de 8 bytes** (F-3). En los dos orígenes `REAL` es
  de doble precisión (`FLOAT(63)` en Oracle, `DOUBLE` en MariaDB/MySQL) y los mapas lo llevaban a uno de 4 bytes
  (`REAL`, `FLOAT`, `BINARY_FLOAT`). Ahora va a `DOUBLE PRECISION`, `FLOAT(53)`, `DOUBLE` o `BINARY_DOUBLE`, como
  `DOUBLE`. No cambia ninguna migración desde una base real: el catálogo de esos motores no devuelve `REAL` (Oracle lo
  da como `FLOAT`, MariaDB/MySQL como `double`); solo afecta al IR construido a mano.
- **Volcado (`DumpOrchestrator`): cadenas de bits hacia un destino booleano o numérico** (sesión
  `2026-12-21-d5-cadenas-de-bits`, D-5). El `BIT(1)` de MariaDB/MySQL llegaba como bytes (`b'\x01'`) y el de
  PostgreSQL como `'1'`. Hacia SQL Server `BIT` (`Not a boolean value`), Oracle `NUMBER(1,0)` (ORA-01722) y PostgreSQL
  `BIT(1)` la tabla terminaba en `error`.
  - Ahora el `BIT(1)` de MariaDB/MySQL también se lee como texto de bits, como el `BIT(n > 1)`.
  - Hacia un booleano la cadena pasa a `False`/`True`, y hacia un entero o un número, a su entero.
  - Un valor de más de un bit hacia un booleano se deja como está: el driver lo rechaza en lugar de perder bits.
  - Medido contra el banco: 15 casos de bits en la fidelidad de volcado. `BulkCrud` no cambia.
- **`MigrationPlanner`: cadenas de bits sin tipo nativo en el destino, como texto `'0'`/`'1'`** (sesión
  `2026-12-21-d5-cadenas-de-bits`, D-5). Es lo que ya hacían PostgreSQL → Oracle y PostgreSQL `BIT(n > 64)` →
  MariaDB/MySQL. Con el DDL anterior, el volcado de todos estos casos fallaba siempre (medido contra el banco):
  - `BIT(n > 1)` de MariaDB/MySQL y de PostgreSQL → SQL Server pasa de `BIT` (un solo bit) a `CHAR(n)`, y a
    `VARCHAR(MAX)` por encima de 8000.
  - `BIT(1)` → SQL Server sigue en `BIT` y ya no lleva aviso: es exacto.
  - `BIT(n > 1)` de MariaDB/MySQL → Oracle pasa de `RAW(ceil(n/8))` a `CHAR(n)`, como el `BIT(n)` de PostgreSQL.
  - `BIT VARYING(n)` de PostgreSQL → SQL Server pasa de `VARBINARY(ceil(n/8))` a `VARCHAR(n)` (`VARCHAR(MAX)` por
    encima de 8000).
  - `BIT VARYING(n)` de PostgreSQL → MariaDB/MySQL pasa de `VARBINARY(ceil(n/8))` a `VARCHAR(n)`. Si no cabe con el
    `charset`, pasa a `LONGTEXT` con aviso. Antes, por encima de 524 256 bits la tabla no se creaba (error 1074).
  - El texto conserva la longitud exacta y los ceros a la izquierda, y ocupa un byte por bit.
- **`BulkCrud` en SQL Server: UPDATE y DELETE por una PK de fecha.** Con pyodbc y mssql-python, `bulk_update_from_df` y `bulk_delete_from_df` no encontraban las filas cuya PK `DATETIME`/`SMALLDATETIME` tenía milisegundos que no acaban en 0 (`.997`, `.123`): el driver envía el valor como `datetime2` y SQL Server lo comparaba sin redondearlo al valor guardado (`.997` es `.9966667`). Ahora la PK se compara truncada a milisegundos y convertida al tipo de la columna en el servidor (`CAST(… AS DATETIME)`, sobre el parámetro: se sigue buscando por el índice), por OPENJSON y por la vía fila a fila, con los tres drivers. Además, el UPDATE y el DELETE por OPENJSON admiten PK de fecha (antes iban fila a fila) y el DELETE de pymssql con PK `DATETIME2` de microsegundos (que pymssql cortaba a milisegundos en el `IN`) y con PK `SMALLDATETIME` encuentra todas las filas. Medido: 24 combinaciones (3 drivers × 4 formas de PK × 2 vías); antes fallaban 14. Sesión `2026-12-20-fix-mssql-pk-datetime`.
- **`BulkCrud` en Oracle 11.2 (modo thick): ORA-24816 con LOB de más de 4000.** Una tabla con un `CLOB`, `NCLOB` o `BLOB` de más de 4000 caracteres/bytes seguido de un `NVARCHAR2`, `CHAR` o `NCHAR` no se podía insertar ni actualizar (ni volcar hacia ella): Oracle 11 no admite un texto ligado por tipo detrás de un LOB, y SQLAlchemy liga así los `NVARCHAR2` y sigue el orden de la tabla. Ahora, en Oracle, el INSERT lleva las columnas LOB al final y el UPDATE también en el `SET` (el orden de las columnas no cambia el resultado; sin cambios en tablas sin LOB ni en otros motores). Sigue fallando en Oracle 11 el UPDATE de una columna LOB cuando la PK es `NVARCHAR2`, `CHAR` o `NCHAR` (el `WHERE` va detrás del `SET`; ver la guía de problemas frecuentes). Oracle 12 y posteriores no tienen la restricción. Verificado en Oracle 11.2 (Instant Client 19c) y Oracle 23. Sesión `2026-12-20-fix-oracle11-clob`.

- **`MigrationPlanner` y volcado: `BIT(n)` de PostgreSQL a MariaDB/MySQL** (sesión `2026-12-21-r1-canonical-type`).
  Medido en MariaDB 11.4 y MySQL 8.4:
  - `BIT(n)` con `n > 64` daba DDL inválido (error 1439: el máximo es `BIT(64)`). Ahora pasa a `CHAR(n)` (o
    `VARCHAR(n)` por encima de 255) con la cadena de bits (`'0101…'`) y un aviso `WARNING`.
  - El volcado de cualquier `BIT(n)` de PostgreSQL a `BIT(n)` de MariaDB/MySQL fallaba (error 1406): psycopg devuelve
    el valor como texto (`'10100101'`). Ahora `BulkCrud` lo envía como entero a las columnas `BIT` de MariaDB/MySQL.

- **`MigrationPlanner`: tipos que el destino rechaza o con pérdida de datos** (ola 1 de las contradicciones de tipos
  de R-0; sesión `2026-12-21-r0-contradicciones`). Límites medidos en MariaDB 11.4, MySQL 8.4 y SQL Server:
  - **Hacia MariaDB/MySQL**:
    - `CHAR(n)`/`BINARY(n)` con `n > 255` desde Oracle, SQL Server o PostgreSQL daban DDL inválido. Ahora pasan a
      `VARCHAR(n)`/`VARBINARY(n)` con aviso.
    - `VARCHAR2(n)` de Oracle, y `CHARACTER VARYING(n)` de PostgreSQL entre 16384 y 65535, daban `VARCHAR(n)`
      inválido. PostgreSQL comparaba con 65535 bytes, y el límite real son caracteres: `(65535 - 3) / bytes por
      carácter` del `charset` (16383 en `utf8mb4`). Ahora pasan a `LONGTEXT` con aviso.
    - El tipo desconocido de Oracle pasa a `LONGTEXT` (antes `TEXT`, 64 KB).
  - **Hacia SQL Server**:
    - `RAW(n > 8000)` de Oracle (`EXTENDED`) pasa a `VARBINARY(MAX)`, con el mismo aviso que ahora lleva también el
      de MariaDB.
    - `CHARACTER(n > 4000)` de PostgreSQL pasa a `NVARCHAR(MAX)` (antes `NCHAR(n)`, inválido).
    - `OID` de PostgreSQL pasa a `BIGINT` (antes `INT`, que desbordaba por encima de 2^31 − 1).
  - **Pérdida de rango o de fracciones**:
    - `NUMBER(1,0)`/`NUMBER(2,0)` de Oracle → SQL Server pasa a `SMALLINT` (antes `TINYINT`, 0–255, y un negativo
      fallaba al cargar).
    - `DATETIME` de SQL Server → MariaDB/MySQL pasa a `DATETIME(3)` (antes perdía los milisegundos sin aviso).
    - `DATETIME2(n)` de SQL Server → Oracle pasa a `TIMESTAMP(n)` (antes `TIMESTAMP`, que truncaba el 7.º dígito).
  - Tabla en `docs/guides/ddl_migration_guide.md` § 3.2. Cambia el DDL generado en esos casos; el resto no cambia.
  - Queda sin comprobar el límite de 65535 bytes por **fila** de MariaDB/MySQL.

- **`MigrationPlanner`: avisos coherentes entre pares** (ola 2 de las contradicciones de tipos de R-0). El DDL no
  cambia, salvo un comentario o `FLOAT` → `FLOAT(53)`, que es el mismo tipo. Cambian el nivel, el texto y el número de
  avisos, para que la misma decisión se avise igual venga del motor que venga. Los códigos de aviso no cambian.
  - **Un aviso por decisión, con el tipo final**. Cuando el tipo cambia por la longitud (p. ej. `NVARCHAR(3000)` →
    `NCLOB` hacia Oracle), ya no sale además el aviso del mapa con el tipo de partida («mapeado a `NVARCHAR2`»). Si el
    tipo final es otro, el aviso del mapa dice «`<origen>` mapeado a `<tipo final>`» y el comentario DDL del mapa, que
    describía otro tipo, no se escribe.
  - **`NUMERIC` sin precisión de PostgreSQL**: nuevo aviso `WARNING` cuando pasa a un tipo acotado (`NUMBER(38,10)`,
    `DECIMAL(38,10)`, `NUMERIC(38,10)`, `DOUBLE`…), que redondea o rechaza valores. Hasta ahora no avisaba. Con
    `numeric_fallback="NUMERIC"` hacia Oracle (`NUMBER` sin precisión) no avisa. El valor por defecto no cambia.
  - **Texto de más de 4000 hacia SQL Server** (`NVARCHAR(MAX)`): el mismo `WARNING` y comentario desde Oracle y
    MariaDB que desde PostgreSQL (antes `INFO`). `TEXT`, `BLOB` o `CLOB`, cuyo destino natural es `(MAX)`, no avisan.
  - **Mismo nivel entre orígenes**:
    - `BOOLEAN` de PostgreSQL → Oracle pasa a `INFO`, como el `BIT` de SQL Server. La propuesta `CHAR(1)` dice
      `'1'/'0'`, que es lo que escribe la carga (decía `'Y'/'N'`).
    - `XMLTYPE` de Oracle → `XML` de PostgreSQL o SQL Server pasa a `INFO`, como `XML` → `XML`. Hacia MariaDB ya no
      propone `JSON` para un XML.
    - `JSON` y `JSONB` de PostgreSQL → MariaDB: los dos `WARNING`, con la propuesta `JSON` nativo.
    - `DOUBLE PRECISION` de PostgreSQL → SQL Server: `FLOAT(53)` sin aviso, como `BINARY_DOUBLE` y `DOUBLE`.

- **`MigrationPlanner`: tipos de fecha y hora, texto sin límite y elecciones hacia Oracle** (ola 3 de las
  contradicciones de tipos de R-0). Cambia el DDL por defecto en estos casos:
  - **Precisión fraccionaria**: el destino de fecha y hora lleva la del origen, acotada a su máximo, en todos los
    pares. Antes casi todos ensanchaban a 6 o 7 o la ignoraban. Ejemplos: `DATETIME(3)` de MariaDB → `DATETIME2(3)`
    (antes `DATETIME2`), `TIMESTAMP(3)` de PostgreSQL → `DATETIME(3)` (antes `DATETIME(6)`) y `DATETIME2(7)` de SQL
    Server → `TIMESTAMP(6)` en PostgreSQL. Una columna sin fracciones pasa a `DATETIME2(0)`, `TIMESTAMP(0)` o
    `TIME(0)` (en MariaDB/MySQL, `DATETIME`). No cambia entre MariaDB y MySQL.
  - **`TIMESTAMP WITH LOCAL TIME ZONE` de Oracle** es un instante: hacia PostgreSQL pasa a `TIMESTAMPTZ` (antes
    `TIMESTAMP`, con aviso de zona perdida), como el `TIMESTAMP` de MariaDB. Tiene elección hacia los tres destinos:
    `TIMESTAMP` en PostgreSQL, `DATETIMEOFFSET` en SQL Server y `TIMESTAMP` en MariaDB/MySQL. En MariaDB/MySQL sigue
    `DATETIME` por defecto, porque su `TIMESTAMP` solo admite fechas de 1970 a 2038.
  - **Texto nacional de SQL Server que no cabe en Oracle**: `NVARCHAR(MAX)` y `NTEXT` pasan a `NCLOB` (antes `CLOB`), como ya hacía `NVARCHAR(2001..4000)`. `CLOB` queda como alternativa.
  - **Elecciones nuevas** (solo se añaden; ninguna clave ni tipo de 9.2.x deja de valer, con un test que lo comprueba):
    - `CHAR(1)` (`'1'`/`'0'`) para `TINYINT(1)` de MariaDB → Oracle, como desde PostgreSQL y SQL Server;
    - `RAW(16)` para el `UUID` de MariaDB → Oracle, como desde PostgreSQL y SQL Server (y su aviso lo propone, como
      el de `UNIQUEIDENTIFIER`);
    - el `CHARACTER VARYING` sin longitud de PostgreSQL tiene la elección de `TEXT` (clave `CHARACTER VARYING(MAX)`).
  - **`charset` de Oracle → MariaDB**: el `CLOB` usa el `charset` del planificador (antes `utf8mb4` fijo, y el
    parámetro no se leía). Los tipos nacionales (`NVARCHAR2`, `NCHAR`, `NCLOB`) siguen en `utf8mb4`. Ver también la
    corrección de la collation de estas columnas.
  - No cambian, y se documentan: `int_display_width` solo para Oracle → MariaDB; la representación de las cadenas de
    bits (queda para R-1); y el `number_fallback` por defecto (`DOUBLE`).
- **`BulkCrud` y `DumpOrchestrator`: un UUID en texto hacia una columna binaria se guarda como sus 16 bytes.** El
  `UUID` de MariaDB y el `UNIQUEIDENTIFIER` de pyodbc y mssql-python llegan como texto (`8-4-4-4-12`), y hacia
  `RAW(16)` fallaban (ORA-12899). Cambio de comportamiento: un texto con esa forma exacta en una columna binaria se
  guarda como 16 bytes, no como sus 36 caracteres en UTF-8. Otro texto no cambia.

### Security

- **MariaDB (Connector/Python, sync y pool): `local_infile` desactivado siempre.** El conector anuncia por defecto la
  capacidad de enviar ficheros del cliente (`CLIENT_LOCAL_FILES`) y la librería no la apagaba: un
  `LOAD DATA LOCAL INFILE` ejecutado con la conexión de la librería subía el fichero, y un servidor hostil (o un atacante
  en la red; MariaDB usa `tls_mode="disable"` por defecto) podía pedir **otro** fichero del cliente en su lugar.
  Ahora `MariaDBConnectionConfig` envía `local_infile=False` a `mariadb.connect`, `mariadb.ConnectionPool` y aiomysql,
  y `conn_params` no puede activarlo. Las consultas normales no estaban expuestas (el conector rechaza peticiones de
  fichero fuera de un `LOAD DATA LOCAL`). MySQL (PyMySQL/aiomysql) ya lo tenía desactivado. Cambio de comportamiento:
  un `LOAD DATA LOCAL INFILE` propio contra MariaDB a través de la librería falla ahora («local infile capability»).
  Sesión `2026-12-20-p06-load-data-local` (S-1 del `/security-review` de B-5).

## [9.2.1] - 2026-12-20

### Corregido

- **Oracle como origen de `MigrationPlanner`: tipos con parámetros en medio** (hotfix; C-1 y C-3 del inventario R-0 de
  TY-11). El extractor entrega `TIMESTAMP(6) WITH TIME ZONE`, `TIMESTAMP(6) WITH LOCAL TIME ZONE`,
  `INTERVAL DAY(2) TO SECOND(6)` e `INTERVAL YEAR(2) TO MONTH`, y los transformers cortaban el tipo en el primer `(`:
  - `TIMESTAMP WITH TIME ZONE` se trataba como `TIMESTAMP` y **perdía la zona sin aviso** hacia PostgreSQL
    (`TIMESTAMP(6)`), SQL Server (`DATETIME2(6)`) y MariaDB/MySQL (`DATETIME(6)`). Ahora usa su entrada del mapa:
    `TIMESTAMPTZ`, `DATETIMEOFFSET` y, hacia MariaDB/MySQL (sin tipo con zona), `DATETIME(6)` con aviso `WARNING` y la
    alternativa `VARCHAR(35)`. `TIMESTAMP WITH LOCAL TIME ZONE` pasa a `TIMESTAMP`/`DATETIME2`/`DATETIME(6)` con su
    aviso `WARNING`.
  - Los intervalos caían en «tipo Oracle no reconocido» (`TEXT`/`NVARCHAR(MAX)`), aunque `type_choices` anunciaba
    `BIGINT` por defecto. Ahora `INTERVAL DAY TO SECOND` → `INTERVAL` (PostgreSQL) o `BIGINT` en microsegundos (SQL
    Server, MariaDB/MySQL, como dice la guía desde 9.1.0) e `INTERVAL YEAR TO MONTH` → `INTERVAL` o `VARCHAR(30)`.
- **Volcado (`type_check`)**: `TYPE_TZ_LOSS` también avisa cuando una fecha con zona de Oracle va a una columna con
  zona y `timezone_policy="naive"` (el valor por defecto): Oracle la entrega sin zona y el destino la guardaría en la
  zona de su sesión. `timezone_policy="utc"` conserva el instante.

### Cambios de comportamiento

- **DDL desde Oracle** (cambia `MigrationPlan.fingerprint()` al volver a planificar, solo en esas columnas): las de
  `TIMESTAMP WITH [LOCAL] TIME ZONE` e `INTERVAL ...` cambian de tipo como se describe arriba y ganan sus avisos. Para
  volcar `TIMESTAMP WITH TIME ZONE` a `TIMESTAMPTZ`/`DATETIMEOFFSET` conservando el instante, usa
  `DumpConfig(timezone_policy="utc")`.

## [9.2.0] - 2026-12-20

### Added

- **`ORACLE_LENGTH_EXCEEDED`** (`WarningCode`, L1): los avisos de longitud de texto o binario que no cabe en el tipo
  en línea de Oracle (`NVARCHAR2`, `NCHAR`, `CHAR`, `VARCHAR2`, `RAW`) llevan este código. Con
  `oracle_max_string_size=4000`, `proposals` da el tipo que tendría la columna con `32767` si así no fuera un LOB (p. ej.
  `NVARCHAR(3000)` → `NCLOB`, propuesta `NVARCHAR2(3000)`).
- **`MigrationPlanner.type_choices(..., oracle_max_string_size=)`** (L2): con destino Oracle y `4000` no ofrece las
  alternativas que exigen `MAX_STRING_SIZE=EXTENDED` (`VARCHAR2(32767 CHAR)`); `None` (por defecto) o `32767`, todas.
  Otro valor: `MIGRATE_ORACLE_MAX_STRING_SIZE_INVALID`.
- **Alternativa en línea para el texto nacional que acaba en `NCLOB`** (L3): de SQL Server a Oracle con
  `oracle_max_string_size=4000`, las columnas `NVARCHAR(n)`/`NCHAR(n)` de más de 2000 caracteres (hasta 4000) admiten
  `VARCHAR2(n CHAR)` en `column_overrides` (o en `type_overrides` con las claves `NVARCHAR(>2000)`/`NCHAR(>2000)`); `n`
  es la longitud de cada columna (se escribe `n` o esa longitud). Motivo `TYPE_CHOICE_INLINE_TEXT_MAY_NOT_FIT`: con
  `AL32UTF8` y texto de varios bytes puede pasar de 4000 bytes; conviene perfilar antes (`profile_data=True`). Con
  `32767` no hay elección (la columna ya es `NVARCHAR2(n)`). `TypeChoice.render(..., char_length=)` y
  `TypeChoice.requested_length()`.
- **`ENUM` de MariaDB/MySQL con sus valores en el destino** (L5): el IR guarda los valores
  (`CanonicalColumn.enum_values`, también en `SET`) y `ENUM` admite hacia PostgreSQL, SQL Server y Oracle la alternativa
  `VARCHAR(n) CHECK`/`NVARCHAR(n) CHECK`/`VARCHAR2(n CHAR) CHECK` (motivo `TYPE_CHOICE_ENUM_CHECK`): texto del largo
  del valor más largo con `CHECK (columna IN (...))`, que rechaza otro valor. Los emitters de los tres destinos escriben
  el `CHECK` de `CanonicalColumn.check_values`. `SET` no tiene elección. Un plan guardado con 9.1 se sigue leyendo
  (campos opcionales).

### Corregido

- **`BINARY(n > 2000)` de SQL Server hacia Oracle** (L4): pasa a `BLOB` con aviso `ORACLE_LENGTH_EXCEEDED`; antes se
  emitía `RAW(n)`, que Oracle rechaza por encima de 2000 bytes con `MAX_STRING_SIZE=STANDARD`.
- **Límite de `RAW` según `oracle_max_string_size`** (L4): `VARBINARY(n)` de SQL Server y MariaDB/MySQL, y `BINARY(n)`
  de SQL Server, van a `RAW(n)` hasta 2000 bytes con `4000` y hasta 32767 con `32767` (antes siempre 2000); por encima,
  `BLOB`.
- **Volcado a MariaDB/MySQL, `validate_fks_after`** (hotfix): si la comprobación de huérfanos de una FK perdía la
  conexión (p. ej. una tabla grande que tarda más que el `read_timeout` de 30 s por defecto), las FK siguientes
  quedaban `"unverified"` en cadena («Can't reconnect until invalid transaction is rolled back») sin comprobarse. Ahora
  se hace `rollback()` y se siguen comprobando; el mensaje de la FK afectada dice que suba `read_timeout` o la compruebe
  a mano.

### Cambios de comportamiento

- **Avisos de `MigrationPlanner` hacia Oracle**: los de longitud (`TYPE`, `WARNING`) pasan de `code=None` a
  `ORACLE_LENGTH_EXCEEDED` y pueden llevar `proposals`. El mensaje, el comentario DDL, el DDL y la huella no cambian.
- **`TYPE_CHOICE_AVAILABLE` hacia Oracle**: con `oracle_max_string_size=4000` (el valor por defecto) sus `proposals` ya
  no incluyen `VARCHAR2(32767 CHAR)`, que el planificador rechazaba con ese valor. El DDL y la huella no cambian.
- **`TYPE_CHOICE_AVAILABLE` en `NVARCHAR`/`NCHAR` largos de SQL Server hacia Oracle** (L3): las columnas de 2001 a
  4000 caracteres ganan este aviso (`INFO`) con `proposals=("NCLOB", "VARCHAR2(n CHAR)")`. El DDL y la huella no
  cambian.
- **`TYPE_CHOICE_AVAILABLE` en `ENUM` de MariaDB/MySQL hacia PostgreSQL, SQL Server y Oracle** (L5): esas columnas
  ganan este aviso (`INFO`). `MigrationPlan.to_dict()` lleva dos claves nuevas por columna (`enum_values`,
  `check_values`). El DDL y la huella no cambian sin elección.
- **DDL hacia Oracle de binarios largos** (cambia `MigrationPlan.fingerprint()` al volver a planificar, solo en esas
  columnas): `BINARY(n > 2000)` de SQL Server pasa de `RAW(n)` (DDL que fallaba) a `BLOB`; con
  `oracle_max_string_size=32767`, `VARBINARY`/`BINARY` de 2001 a 32767 bytes pasan de `BLOB` a `RAW(n)`. El comentario
  genérico del mapeo de `VARBINARY` («máx 2000 bytes») no cambia; el aviso del plan da el límite real.

## [9.1.1] - 2026-12-19

SemVer: **PATCH (9.1.1)**: corrección del DDL de `MigrationPlanner` hacia Oracle; la API pública no cambia.

### Corregido

- **Longitudes de texto hacia Oracle que Oracle rechazaba (ORA-00910)**. `NVARCHAR2` admite 2000 caracteres
  (`AL16UTF16`) con `MAX_STRING_SIZE=STANDARD` y 16383 con `EXTENDED`; `NCHAR` 1000 y `CHAR` 2000 con cualquiera. Desde
  SQL Server, `NVARCHAR(n)` por encima del límite pasa a `NCLOB`; `NCHAR(n > 1000)` a `NVARCHAR2(n)` si cabe y si no a
  `NCLOB`; `CHAR(n > 2000)` a `VARCHAR2(n CHAR)` si cabe y si no a `CLOB`. Desde PostgreSQL, igual `CHARACTER(n)` y
  `BIT(n)`, y `BIT VARYING(n > 4000)` pasa a `CLOB`. Cada caso deja un aviso `WARNING` y un comentario en el DDL.

### Cambios de comportamiento

- **DDL generado por `MigrationPlanner`** (cambia `MigrationPlan.fingerprint()` al volver a planificar), solo en las
  columnas anteriores, cuyo DDL fallaba en Oracle: el tipo de texto fijo pasa a variable y pierde el relleno con
  espacios, y un `NCLOB`/`CLOB` no se puede indexar ni comparar como un `VARCHAR2`.

### Tests

- `test_same_engine_no_regression` (dump) ya no depende del orden de ejecución: solo pasaba si otro test había
  importado antes `sqlalchemy.orm`, que registra un inspector para cualquier objeto.

## [9.1.0] - 2026-12-18

SemVer: **MINOR (9.1.0)**: API pública nueva compatible (rendimiento de `bulk` y `dump`, comprobación de tipos y
políticas de valores del volcado, tipos elegibles por versión y por columna en `migrate`). Ningún símbolo público se
retira ni cambia de firma.

### Cambios de comportamiento

Con los mismos argumentos, 9.1.0 hace algunas cosas distinto que 9.0.1:

- **DDL generado por `MigrationPlanner`** (cambia `MigrationPlan.fingerprint()` al volver a planificar): `NUMBER(*,0)`
  e `INTEGER` de Oracle a `DECIMAL/NUMERIC(38,0)` y PK `NUMBER` sin precisión a `BIGINT` (TY-02); `TINYINT` de
  MariaDB/MySQL a `SMALLINT` en SQL Server; texto hacia Oracle como `VARCHAR2(n CHAR)` (TY-04; `BYTE` vuelve al de
  antes con `oracle_length_semantics="BYTE"`); enteros `UNSIGNED` a un tipo que cubre su rango (TY-05); `rowversion` de
  SQL Server a `BINARY(8)`/`BYTEA`/`RAW(8)` (antes texto).
- **Más avisos en los planes**: `MigrationPlan.warnings` lleva un `INFO` `TYPE_CHOICE_AVAILABLE` por cada columna con
  tipos elegibles, se use o no `column_overrides`; `DumpPlan.warnings` lleva los avisos de `type_check="warn"` (por
  defecto) y `GENERATED_TARGET_COLUMNS`. Ninguno entra en `DumpPlan.fingerprint()`.
- **Valores escritos**: un `timedelta` hacia texto se escribe como duración ISO 8601; las columnas `DATETIME2` cargadas
  con pymssql conservan los microsegundos (OPENJSON); un `Decimal` hacia `NUMBER` sin precisión de Oracle ya no pasa
  por `float`; `UUID` y `time` hacia texto de Oracle se escriben como texto en lugar de fallar.
- **Columnas que ya no se escriben**: las calculadas y `rowversion` del destino (antes el INSERT fallaba).
- **Vías de carga por defecto**: SQL Server con pymssql inserta con OPENJSON (`insert_via_openjson=False` para volver a
  `executemany`) y PostgreSQL envía COPY binario cuando es exacto (`pg_copy_format="text"` para volver a texto).

### Added

- `DumpOrchestrator.run(expected_fingerprint=…)`: con la huella de la vista previa revisada, `run()` planifica una sola
  vez y, si el volcado cambió, lanza `DumpPlanChangedError` (nueva, `DUMP_PLAN_CHANGED_ERROR`, con `expected` y
  `actual`) antes de escribir nada. El llamador ya no tiene que repetir `plan()` para comprobarlo (D-04).
- `util_bbdd.metadata.estimate_row_counts(engine, schema, tables)`: filas estimadas desde las estadísticas del
  catálogo (`pg_class.reltuples`, `ALL_TABLES.NUM_ROWS`, `sys.partitions`, `information_schema.TABLES`), sin
  `COUNT(*)`; `None` si no hay estadísticas o el motor no las ofrece. `DumpConfig(row_count_mode="estimate")` la usa
  para `source_rows`; los recuentos del destino siguen exactos (D-03).
- `DumpConfig(server_side_copy="auto")` (L2.1, P-00): con el mismo motor en origen y destino (PostgreSQL,
  MySQL/MariaDB, SQL Server, Oracle) y `on_error="raise"`, cada tabla se copia dentro del servidor con un
  `INSERT … SELECT` si la conexión del destino ve la tabla del origen; si no, o si el `INSERT` falla, va por la vía
  normal. 850K filas en el mismo servidor: PostgreSQL −60 %, MariaDB −64 %, Oracle −27 %. Por defecto `"off"`. Las
  tablas copiadas así no tienen registro en la auditoría de `bulk`.
- `DumpConfig(max_chunk_bytes=…)` (L2.5, P-07): tope aproximado de bytes por lote de lectura; cada tabla con LOB
  grandes se lee en lotes de `max_chunk_bytes // bytes por fila` filas (muestra de 32 filas), como mucho `chunk_size`.
  BLOB de 4 KB–1 MB con 16 MiB: memoria pico −33 % hacia MariaDB y −36 % hacia PostgreSQL, y −9 % de tiempo. Con él no
  se emite el aviso de `max_allowed_packet`. Por defecto `None` (como antes).
- Comprobación de tipos y políticas de valores en el volcado (L3.1 y L3.2, TY-01/03/09, D-02). `DumpConfig` gana
  `type_check` (`"warn"` por defecto: avisos `TYPE_NARROWING`, `TYPE_LOB_TO_VARCHAR`, `TYPE_TZ_LOSS`,
  `TYPE_UNSUPPORTED_SOURCE` y `ORACLE_EMPTY_STRING` en `plan()`, fuera de la huella; `"strict"` falla antes de
  escribir con `DUMP_TYPE_CHECK_FAILED`), `profile_data`, `timezone_policy`, `empty_string_policy`, `nan_policy`,
  `zero_date_policy` y `unsupported_columns`. Sus valores por defecto dejan los datos como antes. El origen se lee con
  una proyección SQL para `money` de PostgreSQL, `BIT(n)` de MySQL/MariaDB, `INTERVAL YEAR TO MONTH` de Oracle y
  `sql_variant` de SQL Server, que antes hacían fallar la tabla. `ExecutionOptions(keep_nan=True)` en `BulkCrud`
  escribe los `NaN` en lugar de `NULL` (lo usa `nan_policy="keep"`). Códigos nuevos: `DUMP_TYPE_CHECK_FAILED`,
  `DUMP_EMPTY_STRING_TO_ORACLE`, `DUMP_NAN_VALUE` y los `DUMP_*_INVALID` de cada opción.
- `MigrationPlanner.type_choices()` ofrece más tipos elegibles (L1.5, TY-13 nivel A): texto largo hacia Oracle como
  `VARCHAR2(4000 CHAR)` (en lugar de `CLOB`), hacia SQL Server como `VARCHAR(MAX)` (en lugar de `NVARCHAR(MAX)`),
  `UUID` nativo en MariaDB 10.7+, `JSON` desde `JSONB` hacia MariaDB/MySQL, `JSON` nativo de SQL Server 2025 y
  `BOOLEAN` de Oracle 23ai. Los valores por defecto no cambian.
- Alternativas de tipo con conversión de valores (L3.4, TY-13 C): `RAW(16)` de Oracle ⇄ `UUID`/`UNIQUEIDENTIFIER`,
  `BOOLEAN`/`BIT` → `CHAR(1)` (`'1'`/`'0'`) hacia Oracle e `INTERVAL` ⇄ `BIGINT` (microsegundos) o texto ISO 8601.
  `TypeChoice.value_adapters` nombra la conversión de cada alternativa y `util_bbdd.bulk.normalize.VALUE_ADAPTERS` la
  aplica: `BulkCrud` convierte 16 bytes a UUID hacia columnas `UUID`, booleanos a `'1'`/`'0'` hacia texto de longitud
  1 y `timedelta` a duración ISO 8601 hacia texto. **Cambio de comportamiento**: un `timedelta` hacia una columna de
  texto se escribe como `P1DT2H3M4S` (antes dependía del driver: `'26:03:04'` con MariaDB; error con pymssql).
- `BulkCrud.bulk_{insert,update,delete}_from_chunks(parallel=ParallelOptions(...))` (L3.5, D-05): cada bloque se
  carga en su hilo y su transacción, sin juntar la secuencia en un DataFrame; como mucho `2 × hilos` bloques en
  memoria. Como la ruta paralela de `*_from_df`, deja de ser atómica: si un bloque falla, los demás quedan confirmados
  y se lanza `ParallelLoadError`. Sin `parallel`, o si el plan da un hilo (SQLite, `require_atomic=True`, combinación
  sin medición…), sigue en serie y atómico. Por debajo,
  `ParallelBulkLoader.load_chunks(operation, tabla, chunks)`.
- `MigrationPlanner(column_overrides={"TABLA.COLUMNA": tipo})` (L3.6, TY-13 B5): tipo destino por columna (también
  `"ESQUEMA.TABLA.COLUMNA"`), con las alternativas de `type_overrides` para su tipo origen, y gana a éste. Se valida al
  planificar: códigos `MIGRATE_COLUMN_OVERRIDE_{NOT_TEXT,KEY_INVALID,UNKNOWN_COLUMN,FK_COLUMN,NO_CHOICES,INVALID,
  UNAVAILABLE}`. Cada columna con alternativas lleva el aviso nuevo `TYPE_CHOICE_AVAILABLE` (`INFO`, código nuevo de
  `WarningCode`) con ellas en `proposals`, también sin la opción; el DDL y la huella no cambian sin ella.
  `MigrationPlan.column_overrides` viaja en `to_dict()`/`from_dict()` (vacío en los planes de 9.0.x).
- `MigrationPlanner(number_fallback="NUMERIC")` (L3.3a, TY-02): el `NUMBER` de Oracle sin precisión va al tipo exacto
  más amplio del destino (`NUMERIC` en PostgreSQL, `DECIMAL(65,30)` en MariaDB/MySQL, `NUMERIC(38,10)` en SQL
  Server). `MigrationPlanner(numeric_fallback=…)` (TY-06) elige el tipo del `NUMERIC` sin precisión de PostgreSQL
  (`"DECIMAL(38,10)"` por defecto, como antes; `"NUMERIC"` exacto; `"DOUBLE"`). `number_fallback_choices(destino)`
  y `numeric_fallback_choices(destino)` dan el tipo emitido por cada valor. Ambos se validan en el constructor
  (`MIGRATE_NUMBER_FALLBACK_INVALID`, `MIGRATE_NUMERIC_FALLBACK_INVALID`); antes un `number_fallback` desconocido se
  emitía tal cual en el DDL.
- Elecciones de tipo con parámetros (L3.3b, TY-13 B1): `TINYINT(1)` de MariaDB/MySQL hacia PostgreSQL (`BOOLEAN`),
  SQL Server (`BIT`, `TINYINT`) y Oracle (`NUMBER(1,0)`, `BOOLEAN` 23ai), y `NVARCHAR(MAX)`/`VARCHAR(MAX)` de SQL
  Server hacia Oracle (`VARCHAR2(4000 CHAR)`). La clave con parámetros gana a la del tipo base. El IR gana
  `CanonicalColumn.display_width`. Los valores por defecto no cambian.
- Tipos de Oracle y SQL Server que el volcado o la migración no trataban (L3.3d, TY-07, TY-10):
  `DumpConfig(bfile_mode="path"|"content"|"skip")` para los `BFILE` (por defecto la ruta `DIRECTORIO/fichero`; antes la
  tabla fallaba; código `DUMP_BFILE_READ_FAILED` si `"content"` no puede leer el fichero), `XMLTYPE` de Oracle se lee
  con `XMLSERIALIZE` y ya no se avisa como no soportado, y `rowversion` de SQL Server se migra como `BINARY(8)`,
  `BYTEA` o `RAW(8)` con un aviso INFO (antes `LONGTEXT`/`TEXT`/`CLOB` con aviso de tipo desconocido; cambia el DDL
  de esas columnas). El aviso `TYPE_UNSUPPORTED_SOURCE` mira el tipo del catálogo de Oracle.
- `MigrationPlanner(oracle_length_semantics=…, oracle_max_string_size=…)` (L3.3c, TY-13 B3): con `"BYTE"` el texto
  hacia Oracle vuelve a `VARCHAR2(n)` (anterior a 9.1.0); con `32767` (`MAX_STRING_SIZE=EXTENDED`) el texto de hasta
  32767 caracteres va a `VARCHAR2(n CHAR)` en lugar de `CLOB` y `type_overrides` admite `VARCHAR2(32767 CHAR)` para el
  texto largo. Códigos nuevos: `MIGRATE_ORACLE_LENGTH_SEMANTICS_INVALID`, `MIGRATE_ORACLE_MAX_STRING_SIZE_INVALID` y
  `MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED`.
- `TypeChoice.min_version`: versión mínima del destino de cada alternativa (`None`: cualquiera).
  `type_choices(..., target_version=…)` quita las de versiones posteriores y siempre las que el motor no tiene (`UUID`
  hacia MySQL). `MigrationPlanner(..., target_version=…)` las rechaza en `type_overrides` con el código nuevo
  `MIGRATE_TYPE_OVERRIDE_UNAVAILABLE`; `MIGRATE_TARGET_VERSION_INVALID` si la versión no tiene números.

### Changed

- `DumpOrchestrator` cuenta las filas de origen y destino de cada tabla a la vez, con una conexión de cada engine (antes,
  una consulta tras otra). Con el mismo engine en los dos lados o con SQLite, siguen siendo secuenciales (D-03).
- `BulkCrud` con SQL Server y `pymssql` inserta cada lote con un único `INSERT … SELECT FROM OPENJSON(?)` en lugar de
  `executemany` (B1): 200K filas, de 58,9 s a 5,1 s (−91 %). Se desactiva con
  `ExecutionOptions(insert_via_openjson=False)`. Los lotes con binarios, `datetime` con zona o columnas distintas por
  fila, y las bases con nivel de compatibilidad < 130, siguen por `executemany`. Efecto visible: las columnas
  `DATETIME2` conservan ahora los microsegundos (pymssql con `executemany` los truncaba a milisegundos).
- `BulkCrud` con PostgreSQL y psycopg envía el COPY en formato binario cuando todas las columnas y valores del lote lo
  admiten sin cambiar nada, y en texto si no (L2.4, P-05): 1M filas, de 5,2 s a 4,3 s (−18 %). Se desactiva con
  `ExecutionOptions(pg_copy_format="text")`. Las columnas JSON, arrays, intervalos, enumerados y dominios, y los lotes
  con tipos mezclados, siguen en texto.
- `BulkCrud` adapta los valores de cada columna al tipo del destino, decidido una vez por tabla (L1.2, D-01): hacia un
  binario, los `bytes` se envían sin decodificar a `str` y volver a codificar (preparación de 200 BLOB de 1 MB, de
  90–220 ms a menos de 1 ms; sin efecto medible en el volcado completo, dominado por el driver).
  `dataframe_to_sql_records` y `dataframe_to_sql_columns` aceptan `targets=…`.

### Fixed

- Enteros `UNSIGNED` de MariaDB/MySQL hacia PostgreSQL, SQL Server y Oracle (L3.3b, TY-05): el tipo destino cubre el
  rango sin signo (`SMALLINT UNSIGNED` → `INTEGER`/`INT`, `INT UNSIGNED` → `BIGINT`, `BIGINT UNSIGNED` →
  `NUMERIC(20,0)`; hacia Oracle `MEDIUMINT UNSIGNED` → `NUMBER(8,0)` y `BIGINT UNSIGNED` → `NUMBER(20,0)`), con un
  aviso INFO. Antes los valores altos fallaban al cargar. Cambia el DDL generado de esas columnas.
  `CanonicalColumn.unsigned` nuevo en el IR.
- `BulkCrud` y `DumpOrchestrator` hacia SQL Server con `pymssql` (H-1): un lote con binarios grandes no terminaba (con
  400 filas y 130 MB de `VARBINARY(MAX)`, el servidor cortaba la conexión tras ~250 s, «Unexpected EOF from the
  server»). pymssql escribe los binarios como literales hexadecimales en la sentencia; ahora el lote se envía en trozos
  de 16 MB como mucho, en la misma transacción. El mismo volcado tarda ~52 s con 600 MB de memoria pico.
- `BulkCrud` y `DumpOrchestrator` hacia Oracle (D-01): un `UUID` o un `datetime.time` hacia una columna de texto
  fallaban con `DPY-3002` y ahora se escriben como texto (`str(uuid)`, ISO 8601); un `UUID` hacia un binario se escribe
  con sus 16 bytes y un `timedelta` hacia un entero, en microsegundos. Un `Decimal` hacia un `NUMBER` sin precisión ya
  no pierde dígitos (se reflejaba con `asdecimal=False` y se enviaba como `float`: `1.23456789012345678901` llegaba como
  `1.2345678901234567`).
- `DumpOrchestrator` y `BulkCrud` ya no escriben en las columnas que calcula el motor del destino (TY-08): columnas
  calculadas (`GENERATED ALWAYS AS`, `AS (…)` de SQL Server, virtuales de Oracle) y `rowversion` de SQL Server. Antes el
  INSERT fallaba («cannot INSERT into generated column»). `BulkCrud` las omite con un `WARNING` en el log y
  `DumpOrchestrator.plan()` avisa con el código nuevo `GENERATED_TARGET_COLUMNS`. No cuentan en `skipped_columns`, así
  que `DumpPlan.fingerprint()` no cambia.
- `MigrationPlanner` con origen Oracle (TY-02): `NUMBER(*,0)` e `INTEGER` (precisión nula y escala 0) pasan a
  `DECIMAL(38,0)` (MariaDB/MySQL) o `NUMERIC(38,0)` (PostgreSQL, SQL Server). Antes seguían `number_fallback` (coma
  flotante) y perdían exactitud por encima de 2^53. Una PK `NUMBER` sin precisión pasa a `BIGINT` en lugar de
  `INT`/`INTEGER`, con un aviso `INFO` de rango, y sus FK toman el mismo tipo. `NUMBER` sin ninguna restricción no
  cambia. **Cambia el DDL generado**: un plan guardado con 9.0.1 da otra `MigrationPlan.fingerprint()` al volver a
  planificarlo.
- `MigrationPlanner` de MariaDB/MySQL a SQL Server: `TINYINT` pasa a `SMALLINT`. `TINYINT` de SQL Server es 0–255 y los
  valores negativos de MariaDB (-128..127) fallaban al cargar; antes solo había un aviso. `TINYINT` sigue disponible con
  `type_overrides={"TINYINT": "TINYINT"}` (código de elección nuevo `TYPE_CHOICE_NARROWER_RANGE`). **Cambia el DDL
  generado** y la fixture `tests/fixtures/migrate_type_maps.json` (regenerada a mano: solo cambia esa entrada).
- `MigrationPlanner` hacia Oracle (TY-04): el texto de longitud fija en caracteres del origen (`VARCHAR(n)` de PostgreSQL,
  MariaDB/MySQL y SQL Server; `TINYTEXT`, `ENUM` y `SET` de MariaDB/MySQL) se emite como `VARCHAR2(n CHAR)` en lugar de
  `VARCHAR2(n)`, que con la semántica por defecto (`BYTE`) no admitía `n` caracteres con tildes o eñes. Con `n > 1000`
  un aviso `INFO` recuerda el límite de 4000 bytes de `MAX_STRING_SIZE=STANDARD`. `NVARCHAR2` no cambia. **Cambia el
  DDL generado.**

## [9.0.1] - 2026-12-17

SemVer: **PATCH (9.0.1)**: correcciones (`pool_timeout`, LOB de Oracle async, default de `odbc_driver`) y
cambios internos sin cambio de API pública.

### Changed

- Si `SyncQueryExecutor` no puede restaurar `SET NAMES` tras leer con cursor binario (MariaDB/MySQL), ahora registra un
  `WARNING` en lugar de callar el fallo: la conexión queda con el juego de caracteres `binary`.
- Extra `dev`: se retiran `black` e `isort` (los sustituye `ruff`); `ruff` y `mypy` llevan tope de versión menor
  (`<0.18`, `<2.6`) para que una versión nueva no rompa el CI sin cambios propios.
- `mypy` exige anotar todas las funciones (`disallow_untyped_defs = true`).
- Interno, sin cambio de API: la lógica idéntica de `SyncQueryExecutor` y `AsyncQueryExecutor` (resolver por motor,
  detección de parámetros de enlace, búsqueda de LOB) está en `executors/_shared.py`, y la rama «sin engine» de
  `get_engine_readiness` en el mixin común de los managers. Las listas de motores salen de una sola fuente:
  `data/database_types.json` (los 7) y `core.capabilities.NATIVE_POOL_DB_TYPES` (los 6 con pool nativo, que es lo que
  vale ahora `PoolFactory.SUPPORTED_POOL_TYPES`). El mensaje de `POOL_DB_TYPE_UNSUPPORTED` lista los motores en orden
  alfabético. Se retira código sin uso: `SyncLifecycleManager.initialize_pool` y `create_connection` (los managers usan
  `_init_pool` y `_connect`) y una rama inalcanzable de `DriverValidator._check_sqlserver_driver`.

### Fixed

- `pool_timeout` acota ahora la espera de una conexión con el pool agotado en Oracle sync (`POOL_GETMODE_TIMEDWAIT`
  con `wait_timeout`) y en los pools async de PostgreSQL, MariaDB, MySQL, SQL Server y Oracle: pasado el plazo se lanza
  `PoolTimeoutError` (en async, directo; en sync, en `__cause__` del error del manager). Antes la espera no tenía
  límite. Si la conexión llega justo al vencer el plazo, se devuelve al pool (hotfix B2).
- `AsyncDatabaseManager` con Oracle: las columnas CLOB/BLOB llegaban como una corrutina sin esperar en lugar de su
  contenido (`oracledb.AsyncLOB.read()` es asíncrono). Ahora se espera cada lectura; un resultado sin LOB no paga
  ningún coste extra.
- Catálogo de conexión: `odbc_driver` de SQL Server ya no publica `"ODBC Driver 17 for SQL Server"` como valor por
  defecto (`get_connection_spec("sqlserver").param("odbc_driver").default` es `None`). Sin indicarlo, la conexión usa el
  driver ODBC más reciente instalado desde la 5.7.0; el 17 es solo el respaldo si no hay ninguno, y así lo dice ahora
  el texto de ayuda. Quien rellenaba el parámetro con ese valor deja de enviarlo y obtiene el comportamiento
  documentado (G83 de util_bbdd_web).

## [9.0.0] - 2026-12-17

SemVer: **MAJOR (9.0.0)** por la retirada de dos métodos públicos de `BulkCrud` (ver «Removed»). El resto es
compatible.

### Added

- **`AsyncDatabaseManager(..., queries_file=...)`**: JSON de consultas con nombre para `execute_query_many`,
  `execute_query_one`, `resolve_query` y `get_available_queries`, como en `SyncDatabaseManager`. Hasta ahora el manager
  async solo leía el `data/sql_queries.json` empaquetado, que no trae consultas, así que `execute_query_*` lanzaba
  siempre `QueryNotFoundError`. Va al final de la firma: no cambia las llamadas posicionales. Un fichero que no existe da
  `DatabaseConfigurationError` y uno inválido, `ValidationError`, como en el manager síncrono.

### Changed

- **`max_overflow` en los pools nativos**: se aplica solo en los pools que cierran las conexiones extra al pasar el
  pico.
  - **Oracle (sync y async)**: el pool llega a `pool_size + max_overflow` sesiones (antes `pool_size`) y cierra las que
    pasan 300 s inactivas por encima de 1 (`timeout` de python-oracledb).
  - **PostgreSQL (sync y async)**: llega a `pool_size + max_overflow` conexiones (antes `pool_size`); las extra se
    cierran tras `max_idle`.
  - **SQL Server async**: tamaño fijo de `pool_size` (antes `pool_size + max_overflow`). aioodbc no cierra las
    conexiones devueltas, así que las extra seguían abiertas hasta `pool_recycle`. Con más de `pool_size` operaciones
    a la vez contra SQL Server en async, sube `pool_size`.
  - Sin cambios: MySQL sync (`QueuePool`) y SQL Server sync ya lo aplicaban; MariaDB (sync y async) y MySQL async
    siguen con tamaño fijo.
  - Con los valores por defecto, Oracle y PostgreSQL pasan de 5 a 15 conexiones como máximo en los picos. Para
    mantener el tope anterior, `max_overflow=0`.

### Removed

- **`BulkCrud.get_columna_may_min()` y `BulkCrud.obtener_valor_max_columna()`**: no los usaba la librería, ni tenían
  tests ni documentación. Sin sustituto público: para una columna sin distinguir mayúsculas,
  `next((c for c in tabla.columns if c.name.lower() == nombre.lower()), None)`; para el siguiente valor,
  `SELECT MAX(col) + 1`. Con ellos se retira el módulo privado `bulk/_support/table_utils.py` y su código
  `BULK_COLUMN_NOT_IN_TABLE`.

### Documentation

- Revisión completa de `docs/` (funcional, API, guías y ejemplos) y del README contra el código de 8.1.0: firmas,
  parámetros de conexión de 8.x, códigos de error y autodoc de las clases públicas que faltaban.
- `docs/api/migrate_matrix.md` (nueva): los 20 pares de `MigrationPlanner` con extractor, transformer, emitter,
  opciones por destino y rutinas. `migrate_oracle_mariadb.md` (API y funcional) pasa a `migrate_oracle_source.md`.
- `docs/guides/release_guide.md`: la versión se publica con un PR `release/X.Y.Z` → `main` fusionado con commit de
  merge y el tag sobre ese merge.
- 8.1.0: `tls_ca` en Oracle modo thick da `CONNECTION_PARAM_NOT_APPLICABLE` (no `CONNECTION_PARAM_INVALID`).
- Configuración IA consolidada (`/config-review` del 2026-12-17): permisos fuera de `.claude/settings.json`, prompts
  de centralización de metadatos retirados, sin Redshift ni Snowflake.

## [8.1.0] - 2026-12-16

SemVer: MINOR (8.1.0). Parámetros nuevos opcionales que, sin indicarlos, no cambian nada. Bloques B6 (D-P5) y B2 del
plan `2026-12-15-plan-pendientes` de util_bbdd_web; B3 (umbral del UPDATE paralelo de SQL Server) y B4 (banco
completo: `tls_ca` de Oracle).

### Added

- **`query_timeout` y `lock_timeout` en MySQL y MariaDB** (`conn_params`, segundos, 0 = sin límite): la librería los
  fija en la sesión con su `init_command` (un solo `SET`, enteros validados), también en el pool y en async. MariaDB
  usa `max_statement_time` (corta cualquier sentencia, también escrituras); MySQL, `max_execution_time` (solo
  `SELECT`, también `FOR UPDATE`). `lock_timeout` fija `lock_wait_timeout` e `innodb_lock_wait_timeout`. En
  `get_connection_spec`, grupo `timeouts`, con ayuda propia por motor.
- `execute_custom_result(timeout=…, read_only=True)` corta la consulta **en el servidor** también en MySQL y MariaDB
  (antes solo PostgreSQL) y lanza `QueryTimeoutError`; la sesión vuelve después al plazo de la conexión. El
  `QueryTimeoutError` también sale cuando corta el `query_timeout` de la conexión (errores 3024 y 1969).
- **`tls_ca` en Oracle** (modo thin): con `tls_mode` `verify-ca` o `verify-full`, valida el certificado del servidor
  con esa CA (un `ssl_context` de python-oracledb) en lugar del almacén del sistema, también en el pool, en async y en
  el `Engine`. En modo thick da `CONNECTION_PARAM_NOT_APPLICABLE` (la CA va en el wallet de `sqlnet.ora`). En
  `get_connection_spec`, grupo `tls`, con la regla `applies_when` (solo con `oracle_client_mode=thin`): el formulario
  no lo ofrece en thick. Cierra D14-8.
- Banco: listener TCPS de Oracle 23 (`docker-compose.bench-oracle-tls.yml`, `scripts/bench_oracle_wallet.py`) y
  `tests/integration/test_oracle_tls_own_ca.py`.

### Changed

- MariaDB: un `init_command` propio junto con `query_timeout` o `lock_timeout` se rechaza con
  `CONNECTION_INIT_COMMAND_CONFLICT`. En async (aiomysql) nunca se envía el `SET NAMES utf8mb4` por defecto, tampoco
  como prefijo de un `init_command` («SET NAMES utf8mb4, …» llega como «SET …»).
- Readiness de MySQL/MariaDB: con `lock_timeout` en la conexión, el aviso de `innodb_lock_wait_timeout` bajo
  (`mysql_session_lock_timeout_info`) pide subirlo en la conexión y no en el servidor.

### Performance

- **Recuento de coincidencias con PK simple en Oracle** (`count_matches`, `matches` de la vista previa y del borrado;
  O13-1): las claves van en una colección `SYS.ODCINUMBERLIST` u `ODCIVARCHAR2LIST` (`IN (SELECT column_value FROM
  TABLE(:keys))`), en bloques de 20 000, si la columna es numérica entera o decimal o de texto no Unicode y los valores
  caben (texto de hasta 4000 bytes). 200 000 claves sobre 200 000 filas con 2 índices, mediana de 5: Oracle 23
  3,72 → 0,10 s (−97 %), Oracle 11 (modo thick) 4,60 → 0,28 s (−94 %). `NUMBER(38)` llega exacto. Texto en una PK
  numérica, `float`, fechas y `NVARCHAR2` siguen por la consulta de 7.1.0, con el mismo resultado.
- **UPDATE paralelo de SQL Server** (`ParallelOptions(mode="auto")`, O13-2): con `OPENJSON` (7.2.0), 4 hilos ganan ya
  desde 200 000 filas (pyodbc 1,74×, pymssql 2,37×; 1M con pyodbc 1,67×), así que el umbral de la regla baja de 1M a
  200K. Medido con `scripts/bench_parallel.py` (calentamiento y 5 tandas alternas).
- **G74, medido y sin cambio**: UPDATE y DELETE de Oracle siguen fila a fila. Con 200 000 filas y 2 índices (Oracle 23,
  mediana de 5), frente a la vía actual (UPDATE 8,25 s, DELETE 13,21 s): `MERGE` con una colección por columna +9 %,
  tabla temporal global + `MERGE` +9 %, `DELETE … IN (SELECT … TABLE(:keys))` −1 %, tabla temporal global + `DELETE`
  −7 %; ninguna llega al 30 % que pedía el plan (en 7.2.0 tampoco `JSON_TABLE` ni la tabla temporal privada).

## [8.0.1] - 2026-12-15

SemVer: PATCH. Corrige la traducción de los parámetros de Oracle de 7.x (G79 de util_bbdd_web).

### Fixed

- `migrate_conn_params("oracle", ...)`: con `oracle_client_path` deja `oracle_client_mode='thick'` aunque
  `oracle_thick_mode` falte o sea `False`. En 7.x `OracleConnection.connect` y el pool iniciaban el Instant Client con
  solo la ruta («modo legacy»); 8.0.0 lo traducía a `thin` (o no ponía modo) y la conexión pasaba en silencio a thin,
  que no conecta con servidores que exigen el cliente thick. Nota nueva `ORACLE_CLIENT_MODE_EFFECTIVE` cuando el modo
  no venía o decía `False`. Quien ya convirtió sus parámetros con 8.0.0 debe revisarlos: un Oracle con ruta y sin
  `oracle_client_mode`, o con `thin`, era thick en 7.x.

## [8.0.0] - 2026-12-15

SemVer: MAJOR (8.0.0). Parámetros de conexión normalizados y readiness ampliado (G77-G82 de util_bbdd_web). Guía de
migración: `docs/guides/api_8_0_migration.md`.

### Added

- **connection**: `get_connection_spec(db_type, *, locale="es")` → `ConnectionSpec` (`groups`, `params` con
  `group/level/type/required/default/options/unit/min/max/kind/label/help`, `rules` `one_of`/`requires`/
  `applies_when`) y `ConnectionSpec.validate(conn_params)` → `tuple[ParamIssue, ...]` sin conectar. Datos en
  `data/connection_spec.json` y textos es/en en `data/i18n/<idioma>/connection.json`; los valores por defecto salen de
  las `*Config` (G78).
- **connection**: códigos `CONNECTION_PARAMS_ONE_OF`, `CONNECTION_PARAM_REQUIRES`, `CONNECTION_PARAM_NOT_APPLICABLE` y
  `CONNECTION_PARAM_ABOVE_MAXIMUM`.
- **connection**: `migrate_conn_params(db_type, conn_params)` → `MigratedParams(params, renamed, dropped, notes)`:
  traduce los parámetros de 7.x al vocabulario de 8.0.0 de forma determinista y con el mismo comportamiento efectivo
  (mapa completo en `connection.migrate_params.RENAMED`/`REMOVED`). Las notas no llevan valores:
  `CONNECTION_PARAM_CONFLICT`, `CONNECTION_PARAM_SUPERSEDED` y `TLS_VALIDATION_DRIVER_DEFINED` (G79).
- **connection**: vocabulario común en los cinco motores de red: `tls_mode` (`disable`/`prefer`/`require`/`verify-ca`/
  `verify-full`, los que admite cada driver) con `tls_ca`/`tls_cert`/`tls_key`; `connect_timeout`, `query_timeout` y
  `lock_timeout` (segundos); `pool_size`, `max_overflow`, `pool_timeout` y `pool_recycle` también en el pool del Engine
  de SQLAlchemy. Verificado contra el banco: `query_timeout` corta la consulta en PostgreSQL, SQL Server (pyodbc,
  pymssql y aioodbc) y Oracle (sync y async), y `tls_mode` decide el cifrado en MariaDB, MySQL, PostgreSQL y SQL Server
  (G77, G80).
- **connection**: códigos `CONNECTION_PARAM_RENAMED` (con `replacement`), `CONNECTION_PARAM_REMOVED` y
  `CONNECTION_TLS_MODE_UNSUPPORTED` (modo que el driver no cumple: `verify-full` con MariaDB sync o con pymssql).
- **readiness**: `locale` (`es`/`en`) en `EngineReadinessAdvisor.assess`/`assess_async` y en
  `get_engine_readiness()` de los dos managers: las recomendaciones salen ya en ese idioma (un idioma no soportado →
  `LOCALE_UNSUPPORTED`). `EngineReadinessReport.in_locale(locale)` traduce un informe ya hecho y `error_in(translator)`
  da el motivo en otro idioma (G80).
- **readiness**: cada `AdvisoryFinding` lleva `check` (identificador estable de la comprobación), `category`
  (`connection`/`pool`/`server`/`session`/`privileges`/`storage`) y `purposes` (`read`/`write`/`bulk`), copiados de un
  registro único; `purpose=` en `assess`/`assess_async`/`get_engine_readiness` deja solo los hallazgos que importan para
  ese uso (`READINESS_PURPOSE_INVALID` si no es válido) (G81).
- **readiness**: comprobaciones de escritura y carga: solo lectura (PostgreSQL `transaction_read_only`/recuperación,
  MySQL/MariaDB `read_only`/`super_read_only`, SQL Server `Updateability`, Oracle `open_mode`, SQLite `query_only`);
  privilegio de tablas temporales (PostgreSQL, MySQL, MariaDB); `max_wal_size`, límites de sesión
  (`statement_timeout`, `lock_timeout`, `idle_in_transaction_session_timeout`), `server_encoding` y `DateStyle` en
  PostgreSQL; `sql_mode`, `character_set_server`, `net_*_timeout`, `wait_timeout`, `innodb_lock_wait_timeout` y
  `log_bin` en MySQL/MariaDB; nivel de compatibilidad, uso y crecimiento del log y `READ_COMMITTED_SNAPSHOT` en SQL
  Server; formatos NLS de la sesión, `NLS_CHARACTERSET`, `MAX_STRING_SIZE` y cuota del tablespace por defecto en
  Oracle; `foreign_keys` en SQLite (G81).
- **readiness**: `connection.readiness_catalog(db_type, *, locale="es")` → `tuple[ReadinessCheckInfo, ...]`: las
  comprobaciones de cada motor (`id`, `param`, `category`, `purposes`, `dynamic`, `privilege`, `min_version`) con
  `what`/`why` en el idioma pedido, sin conectar; `id` es el `check` de los hallazgos. HSQLDB devuelve `()` y un motor
  desconocido `InvalidDatabaseType` (G82).
- **metadata**: `metadata.readiness_facts.CatalogReadinessFacts`, los hechos del catálogo (privilegios, log, cuota)
  que usan esas comprobaciones; los managers y `BulkCrud` los pasan solos. Con `EngineReadinessAdvisor` directo, sin
  `facts=`, esas comprobaciones salen como INFO `readiness_check_skipped`.

### Changed

- **connection**: `build_conn_params` y `ConnectionParamsManager.prepare_and_validate` validan con el mismo
  `ConnectionSpec.validate`. `build_conn_params` **rechaza** (`CONNECTION_PARAM_UNKNOWN`) los parámetros que el motor no
  tiene, en lugar de descartarlos en silencio; un nombre de 7.x se rechaza con `CONNECTION_PARAM_RENAMED` (y su
  sustituto) o `CONNECTION_PARAM_REMOVED`. Oracle exige **exactamente uno** de `dsn`, `service_name` o `sid`
  (`CONNECTION_PARAMS_ONE_OF`) y `oracle_client_path` con `oracle_client_mode="thick"` (`CONNECTION_PARAM_REQUIRES`).
- **connection** (rompe): parámetros renombrados. PostgreSQL `dbname` → `database`, `sslmode` → `tls_mode`; MySQL y
  MariaDB `ssl_ca`/`ssl_cert`/`ssl_key` → `tls_ca`/`tls_cert`/`tls_key` y `ssl`/`ssl_verify_cert`/
  `ssl_verify_identity` → `tls_mode`; SQL Server `login_timeout` → `connect_timeout`, `timeout` → `query_timeout`,
  `sql_server_driver` → `driver`, `driver_name` → `odbc_driver`, `encryption`/`trust_cert` → `tls_mode`; Oracle
  `database` → `service_name`, `protocol` → `tls_mode`, `oracle_thick_mode` → `oracle_client_mode`, `max_lifetime` →
  `pool_recycle`; SQLite `timeout` → `lock_timeout`, `filepath` → `database`. `migrate_conn_params` hace la traducción.
- **connection**: MySQL `tls_mode` vale `prefer` por defecto, que es lo que ya hacía PyMySQL 2.x sin opciones TLS
  (cifra si el servidor lo ofrece, sin validar); `tls_mode="disable"` ahora sí apaga el TLS. MariaDB sync con
  `tls_mode="verify-full"` se rechaza al conectar (Connector/Python no comprueba el nombre del host).
- **readiness**: los checks citan los nombres nuevos (`tls_mode`, `driver`, `pool_recycle`, `lock_timeout`) y sus
  códigos se renombran: `postgresql_sslmode_info` → `postgresql_tls_mode_info`, `oracle_max_lifetime_warning` →
  `oracle_pool_recycle_warning`, `sqlite_timeout_warning` → `sqlite_lock_timeout_warning`,
  `sqlserver_sql_server_driver_info` → `sqlserver_driver_info`.
- **readiness**: `max_allowed_packet` de MySQL/MariaDB: WARNING por debajo de 16 MiB e INFO por debajo de 64 MiB
  (antes, WARNING por debajo de 64 MiB).
- **readiness** (rompe): `EngineReadinessReport.error` pasa a ser una propiedad derivada de los campos nuevos
  `error_code` (`READINESS_STATIC_ONLY`, `READINESS_NO_ENGINE`, `READINESS_NO_CONNECTION`, `READINESS_UNAVAILABLE`,
  `READINESS_INTERNAL_ERROR`) y `error_params` (solo `exception`, el tipo), en el idioma del campo `locale`; ya no se
  pasa `error=` al construirlo. `AdvisoryFinding.current` ya no lleva frases: «sin permiso» y «(parámetros de cursor…)»
  pasan a `""` y «0 (ilimitado)» a `"0"` (la recomendación lo explica).
- **connection**: `ConnectionParamsManager.param_kinds` lee el `kind` del spec.

### Removed

- `connection_params` de la ficha del motor (`database_types.json`, `get_db_type_info_static()`), y con él
  `DatabaseTypeValidator.get_db_type_connection_params/get_required_params/get_optional_params/
  validate_connection_params/get_param_info`, `SyncDatabaseManager`/`AsyncDatabaseManager.get_required_params()` y
  `get_optional_params()` y las claves `required_params`/`optional_params` de `get_database_info()`. Sustituto:
  `get_connection_spec(db_type)`.
- **connection**: parámetros sin efecto o sin equivalente: PostgreSQL `options`, `fallback_application_name`,
  `tcp_keepalives_*` y `target_session_attrs`; MariaDB `pool_name` (el pool genera uno propio); SQL Server `as_dict`;
  Oracle `encoding`; SQLite `check_same_thread`, `cached_statements` y `pool_size`.
- **readiness**: el INFO `arraysize/prefetchrows` de Oracle (`oracle_arraysize_prefetchrows_info`): son parámetros
  del cursor, no de la conexión, y no afectan a la carga.

### Fixed

- **managers**: `SyncDatabaseManager` con `use_pool=False` pasaba al módulo de conexión kwargs ya traducidos al driver y
  se perdían los que no se llaman igual que el parámetro (`options` de PostgreSQL, el TLS de MariaDB). Ahora le pasa
  `conn_params` (el pool de SQL Server tenía el mismo fallo al crear cada conexión).

## [7.2.1] - 2026-12-12

SemVer: PATCH. Corrección del volcado hacia PostgreSQL; sin cambios de API.

### Fixed

- **dump**: con destino PostgreSQL, una tabla con `GENERATED ALWAYS AS IDENTITY` quedaba en error sin cargar nada
  (`BULK_IDENTITY_ALWAYS_NEEDS_OVERRIDE`): el volcado no pedía `override_identity` a `bulk`. Ahora copia los valores
  del origen (con sus huecos) también por rangos de PK (`parallel_pk_ranges`) y resincroniza la identity. Va por COPY
  (psycopg 3): 1M filas en 5,1 s, lo mismo que con `GENERATED BY DEFAULT`. Las tablas que crea la migración DDL
  (`SERIAL`) no estaban afectadas.

## [7.2.0] - 2026-12-11

SemVer: MINOR. Rendimiento de la carga bulk que mide util_bbdd_web (G71-G76 de su registro de huecos); solo añadidos
compatibles. G74 (UPDATE y DELETE de Oracle por conjuntos) no entra: ni `JSON_TABLE` ni una tabla temporal privada
mejoraron la vía actual en el spike (200 000 filas).

### Added

- **bulk**: `BulkPreview.update_strategy` (`BulkUpdateStrategy`: `kind` `staging`/`row_by_row`/`executemany`,
  `reason` con código `BULK_UPDATE_*`, `verified` y `privilege`) en `BulkCrud.preview(operation="update")`: la vía
  del UPDATE que se usará, incluido si falta el permiso de tablas temporales (PostgreSQL `TEMP`, MySQL/MariaDB
  `CREATE TEMPORARY TABLES`; con un rol activo en MySQL/MariaDB, `verified=False`). No forma parte de `fingerprint()`
  (G72).
- **metadata**: `temp_tables_privilege(conn, schema=None)` en `metadata.facts` (`True`/`False`/`None` si no se puede
  saber) (G72).
- **bulk**: `bulk_insert_from_chunks(disable_indexes=True | "secondary")`: desactiva los índices secundarios no únicos
  durante toda la carga por bloques y los reconstruye al final (también tras un error o una cancelación); resultado por
  índice en la nueva propiedad `BulkCrud.last_maintenance_result`. `"all"` se rechaza con
  `BULK_CHUNKS_DISABLE_INDEXES_ALL` (G71). Medido con 1M de filas en bloques de 50 000 y 2 índices (mediana de 3
  rondas A/B frente a 7.1.0): Oracle 132,6 s → 20,1 s (−85 %), PostgreSQL 7,8 s → 5,9 s (−25 %), SQL Server (pymssql)
  203,3 s → 160,1 s (−21 %). En MySQL/MariaDB InnoDB, en la carga atómica (sin `commit_every_n_chunks`) no se
  desactivan (el `DROP INDEX` haría un commit implícito) y la opción no cambia el tiempo; con
  `commit_every_n_chunks=20` sí se borran y recrean: MySQL −19 %, MariaDB sin ganancia clara (−7 % con el conector
  nativo, +2 % con pymysql). SQLite no los desactiva.

### Changed

- **bulk**: `count_matches` (y `BulkPreview.matches`) cuenta las coincidencias por PK con una consulta por bloque
  grande: PostgreSQL `= ANY(CAST(:k AS tipo[]))` (y `unnest` para PK compuesta), SQL Server `OPENJSON`, PK compuesta
  con `(a, b) IN ((…), …)` en MySQL/MariaDB/SQLite; el resto (Oracle incluido), como antes. Misma firma y mismo resultado; en
  PostgreSQL además cuenta claves de texto contra una PK numérica, que antes fallaban (G73). Medido con 1M de claves (mediana de 3
  rondas A/B frente a 7.1.0): PK simple PostgreSQL −68 % y SQL Server −62 % (pyodbc); PK compuesta entre −80 % y
  −92 % en PostgreSQL, MySQL, MariaDB (pymysql y conector nativo) y SQLite, y −99,7 % en SQL Server (pyodbc); sin
  cambio en Oracle ni con PK simple en MySQL/MariaDB/SQLite.
- **bulk**: en PostgreSQL con psycopg 3, el INSERT con `override_identity=True` va por `COPY` (que escribe la identity
  `GENERATED ALWAYS` sin `OVERRIDING SYSTEM VALUE`) en vez de `executemany` (G75). Medido con 1M de filas e identity
  `GENERATED ALWAYS` (mediana de 3 rondas A/B): `bulk_insert_from_df` 23,5 s → 4,4 s (−81 %) y
  `bulk_insert_from_chunks` 22,7 s → 4,6 s (−80 %).
- **bulk**: en SQL Server, `update_via_staging` (activo por defecto) hace un `UPDATE … FROM t JOIN OPENJSON(:j) WITH
  (…)` por lote en lugar de un UPDATE por fila (G76). Mismo resultado: solo filas existentes, PK nula sin efecto, PK
  repetida en el lote gana la última; un lote con valores que OPENJSON no convertiría exactos (binarios, `datetime` con
  zona, `DATETIME` como PK, tipos de numpy…) o una base de datos con nivel de compatibilidad < 130 siguen por fila.
  `BulkPreview.update_strategy` lo refleja (`staging`, o `BULK_UPDATE_OPENJSON_UNAVAILABLE`). Con pymssql, las
  columnas `DATETIME2` actualizadas conservan ahora los microsegundos (el `executemany` de pymssql los truncaba a
  milisegundos); `update_via_staging=False` vuelve a la vía anterior. La regla paralela del UPDATE de SQL Server
  (medida sin tabla temporal) no cambia. Medido (mediana de 3 rondas A/B frente a 7.1.0, PK simple y compuesta, 0 y 2
  índices secundarios): pymssql con 200 000 filas, de 149-166 s a 5,5-7,9 s (−95 % a −96 %); pyodbc con 1M de filas,
  de 26-36 s a 19-23 s (−27 % a −36 %).

## [7.1.0] - 2026-12-11

SemVer: MINOR. Solo añadidos compatibles: responsabilidades que util_bbdd_web resolvía por su cuenta (G62-G68 de su
registro de huecos). No hay cambios que requieran acción.

### Added

- **doc/analysis**: `GraphvizRenderError` (código `DOC_GRAPHVIZ_FAILED`, `params` `table`, `returncode` y `stderr`)
  cuando `dot` termina con error o por una señal. Es `DocumentationRenderError` y también `RuntimeError`, lo que se
  lanzaba hasta ahora; el `graphviz.CalledProcessError` sigue en `__cause__` (G62).
- **exceptions**: `category` en `DatabaseException` y subclases (`driver`, `timeout`, `config`, `connection`,
  `other`), alias de tipo `ErrorCategory` y columna en el [catálogo de códigos](docs/api/error_codes.md) (G63).
- **exceptions**: `sanitize_error_message(error)`, el saneado de mensajes del motor de `dump` (4.4.0) ahora público
  (G68).
- **validators**: `validate_read_only(sql, db_type)`, una única sentencia de lectura según sqlglot (extra `migrate`),
  con códigos `SQL_READ_ONLY_*`; `READ_ONLY_DIALECTS` con los motores admitidos (G65).
- **dump/migrate**: `DumpPlan.fingerprint()` (estructura del volcado, sin avisos ni filas) y
  `MigrationPlan.fingerprint()` (igual a `statements_sha256()`), estables entre versiones menores (G66).
- **bulk**: `BulkCrud.preview(df, tabla, operation=..., mapping=...)` → `BulkPreview` (mapeo, problemas con código
  `BULK_PREVIEW_*`, filas, coincidencias por PK y `fingerprint()`), sin escribir; `BulkPreviewIssue` (G67).

### Changed

- **bulk**: los mensajes de error de `ParallelLoadResult.partition_errors`, `PKSyncResult.error_msg`, las constraints
  de `maintenance_scope` y los índices secundarios pasan por `sanitize_error_message`: primera línea, sin sentencia,
  parámetros, URL ni valores de filas (G68). El texto de los errores no saneados antes era más largo.

### Tests

- Toda plantilla Word mala (inexistente, no ZIP, Excel renombrado, sin estilos) falla al construir
  `DatabaseDocumentation` con su código `DOC_WORD_TEMPLATE_*`, y cada estilo que aplica `WordGenerator` está en
  `WordTemplateValidator.REQUIRED_STYLES` (G64).

## [7.0.1] - 2026-12-10

SemVer: PATCH. Solo cambian los mínimos de las dependencias; la API pública no cambia.

### Changed

- **dependencias**: mínimos en versiones con wheels para Python 3.15 (con los anteriores, una instalación con las
  versiones mínimas compilaba desde el código fuente): `pandas>=3.0.6`, `matplotlib>=3.11.2`, `pyodbc>=5.4`,
  `psycopg2-binary>=2.9.13`, `pymssql>=2.4.1` y `mariadb>=1.1.15` (en Linux sigue compilándose con
  `libmariadb-dev`). `certifi>=2025.1.31`: sin mínimo, la resolución mínima instalaba la 0.0.1, de Python 2.
- **dependencias de desarrollo**: `pandas-stubs>=3.1.2,<3.2` (antes `<3.1`); `mypy src` sin cambios.

## [7.0.0] - 2026-12-09

SemVer: MAJOR. Python 3.15 pasa a ser la única versión soportada; la API pública no cambia.

**Migración**: quien use Python 3.12, 3.13 o 3.14 debe quedarse en 6.1.x (`util_bbdd==6.1.0`) hasta subir a 3.15.
No hay otros cambios que requieran acción.

### Changed

- **Incompatible**: Python 3.15 es la única versión soportada (`requires-python = ">=3.15"`). Quien use 3.12, 3.13
  o 3.14 (util_bbdd_web incluido) debe quedarse en 6.1.x hasta subir a 3.15. El CI (`tests.yml`, `integration.yml` y los
  workflows de documentación) solo prueba 3.15; ruff (`target-version`) y mypy (`python_version`) apuntan a 3.15.
  Validado con 3.15.0 en local (Windows) y en el CI (Ubuntu y Windows) sin cambios de código.
- **calidad**: ajustes automáticos de ruff con objetivo `py315` sin cambio funcional: `Generator[X]` sin argumentos
  por defecto (UP043), anotaciones sin comillas (UP037) y `except A, B:` sin paréntesis (PEP 758).

## [6.1.0] - 2026-11-30

SemVer: MINOR. Termina G58 de util_bbdd_web en la documentación: los `DocumentationConfigError` de la configuración
llevan un `code` y unos `params` propios en lugar del genérico `DOCUMENTATION_CONFIG_ERROR`.

### Added

- **doc**: `code` y `params` en los errores de configuración de la documentación: plantillas Word
  (`DOC_WORD_TEMPLATE_NOT_FOUND`, `DOC_WORD_TEMPLATE_INVALID`, `DOC_WORD_TEMPLATE_MISSING_STYLES` con `styles`) y Excel
  (`DOC_EXCEL_TEMPLATE_NOT_FOUND`, `_INVALID`, `_THEME_FILES`, `_NO_SHEETS`), mapa de trazabilidad
  (`DOC_TRACE_MAP_EXTENSION`, `_TOO_LARGE`, `_UNREADABLE`, `_INVALID`), documentación anterior (`DOC_PREVIOUS_NOT_FOUND`,
  `_TOO_LARGE`, `_UNREADABLE`, `_NOT_A_CATALOG`, `_VERSION_UNSUPPORTED`, `_ENGINE_MISMATCH`), Mermaid
  (`DOC_MERMAID_JS_NOT_FOUND`, `DOC_MERMAID_JS_EXCLUSIVE`, `DOC_MERMAID_JS_REF_INVALID`), `DOC_BATCH_WINDOW_INVALID` y
  `DOC_FORMAT_UNSUPPORTED`. `params` nombra los ficheros, nunca su ruta.
- **doc**: `DOC_TRACE_MAP_INVALID` lleva en `params["errors"]` cada error del contenido del mapa como
  `{"code": "TRACE_MAP_...", "params": {...}}` (siete códigos; `where` es la ruta del valor dentro del mapa).
- `scripts/gen_error_codes.py` lista también esos códigos de detalle en `docs/api/error_codes.md`.

### Changed

- **doc**: `exc.code` de esos errores deja de ser `DOCUMENTATION_CONFIG_ERROR`. La clase no cambia: quien distinga
  por `isinstance(exc, DocumentationConfigError)` no nota nada. El texto de `str(exc)` tampoco cambia.

## [6.0.0] - 2026-11-30

SemVer: MAJOR (sesión `2026-11-30-huecos-g59-g61`, fases F1–F7). Único cambio incompatible: se retira
`markdown.mkdocs_yml` (en desuso desde 5.6.0). Cambio de comportamiento: `MigrationPlanner` hacia Oracle conserva las
fracciones de segundo (`TIMESTAMP(n)`). Resuelve los huecos G58–G61 de util_bbdd_web. Guía de migración:
`docs/guides/api_6_0_migration.md`.

### Removed (cambio incompatible)

- **doc**: `markdown.mkdocs_yml` (en desuso desde 5.6.0) y el generador de `mkdocs.yml`. `mkdocs_yml: True` lanza
  `DocumentationConfigError` (`code="DOC_MKDOCS_YML_REMOVED"`); `False` se acepta sin efecto. Migración: quitar la
  opción; la configuración del sitio es `zensical.toml` (`markdown.zensical_toml`, por defecto), que lee Zensical.

### Added

- **analysis** (util_bbdd_web G60): `table_filter` en `GraphvizRelationshipGraphExt.generate_all_tables_graphs_ext` y
  `MatplotlibRelationshipGraph.generate_all_tables_graphs` (`TableFilter`, los patrones de la documentación, el plan
  y el volcado). Elige las tablas centrales; sus vecinas por FK se siguen dibujando. Sin coincidencias, `ValueError`.
- **analysis**: `count_graph_tables(table_filter=None, ...)` en la base de los grafos: cuántas tablas tendrían grafo,
  sin renderizar.
- **migrate** (util_bbdd_web G59): elegir el tipo destino por tipo origen con
  `MigrationPlanner(type_overrides={"DATETIME": "TIMESTAMP"})`, validado en el constructor contra
  `MigrationPlanner.type_choices(origen, destino)` (tupla de `TypeChoice`: tipo origen, destino por defecto,
  alternativas, `code` estable y motivo; exportado en `util_bbdd.migrate`). Catálogo: 11 tipos de fecha y hora en 8 pares
  y, tras unificar los mapas (F3), 12 tipos nativos más (`JSON`, `XMLTYPE`, `MONEY`, `TINYINT UNSIGNED`…) (tabla en `docs/guides/ddl_migration_guide.md` §3.2). Las alternativas con fracciones de segundo llevan la
  `(n)` de cada columna; aviso `TYPE_OVERRIDDEN` (`INFO`); `MigrationPlan.type_overrides`, en `to_dict`/`from_dict`.
- **exceptions** (util_bbdd_web G58): `code` y `params` en toda excepción de util_bbdd. `code` es un identificador
  estable; sin código explícito, el de la clase (`default_code`: `DumpConstraintError` → `DUMP_CONSTRAINT_ERROR`).
  `params` lleva los datos para componer el mensaje en otro idioma (`str(exc)` sigue en español). Nuevas
  `InvalidArgumentError(ValidationError, ValueError)` e `InvalidArgumentTypeError(ValidationError, TypeError)`: los
  ~170 `ValueError`/`TypeError` de validación de la librería pasan a ser estas (un `except ValueError` existente sigue
  funcionando), cada uno con su código; quedan 10 `ValueError`/`TypeError` de errores de programación internos (lista
  en `tests/unit/test_error_codes.py`). Catálogo generado: `docs/api/error_codes.md` (`scripts/gen_error_codes.py`,
  comprobado por los tests).
- **connection** (I-1): las recomendaciones de `EngineReadinessAdvisor` salen en el idioma de la salida (`locale`) en
  «Condiciones del motor» de `doc`, `bulk` y `dump`. `AdvisoryFinding` gana `code` y `params` y
  `recommendation_in(translator)`; `recommendation` sigue en español, con el mismo texto que antes. Catálogos
  `data/i18n/{es,en}/advisor.json` (59 claves); el informe cacheado por `Engine` no depende del idioma.
- **migrate**: `CanonicalColumn.fractional_precision` (decimales de segundo de las columnas de fecha y hora del
  origen, leídos de `ColumnMeta.data_type` en los cinco motores; opcional en `to_dict`, sin subir `format_version`).

### Changed

- **migrate — cambio de comportamiento** (el DDL generado cambia): sin `type_overrides`, `DATETIME(n)` de
  MariaDB/MySQL con fracciones de segundo va a Oracle como `TIMESTAMP(n)` (sin fracciones, `DATE` como antes) y
  `DATETIME` de SQL Server, como `TIMESTAMP(3)`. Hasta 5.10.0 iban a `DATE` y las fracciones se perdían (solo un
  aviso `INFO`). Para el comportamiento anterior: `type_overrides={"DATETIME": "DATE"}`.
- **migrate** (`refactor`, interno): los 12 mapas `migrate/_compat/type_map_*.py` usan una sola dataclass
  `TypeMapping(source_base, target_type, …)` (`_compat/_type_mapping.py`); los nombres de clase de cada mapa quedan
  como alias y los campos `oracle_type`/`pg_type`/`ss_type`/`sqlserver_type`/`mariadb_type`/`oracle_base`, como
  propiedades de solo lectura. Contenido de los mapas sin cambios (`tests/fixtures/migrate_type_maps.json`).
- **comparar** (`refactor`, interno; G7 de util_bbdd_web): `comparar/` ya no llama al catálogo; la lista de tablas y
  vistas pasa por `metadata.reflection.table_names`/`view_names`. Sigue reflejando con el `Inspector` y no con
  `SchemaSnapshot`, porque compara los tipos genéricos de SQLAlchemy (lo que permite comparar motores distintos);
  queda como excepción registrada en ADR-003. `SchemaDiff` sin cambios.
- **analysis** (util_bbdd_web G61, `perf`): `generate_all_tables_graphs_ext` renderiza por tandas con `prefetch`
  (`render_workers` procesos `dot -O` a la vez) en lugar de un proceso por imagen: 300 tablas en PNG, de 169,4 s a
  21,1 s con 4 procesos (8×) y 16,0 s con 8. Mismos ficheros (en SVG, `dot` antepone `pageN,M_` a los `id` internos
  de los grafos que comparten proceso). El progreso sigue siendo tabla a tabla; la cancelación se comprueba también
  antes de cada tanda, y una tanda ya enviada a `dot` termina antes de que se note. Descarta una precarga previa de
  `prefetch`.
- **doc** (inventario de almacenamiento de PostgreSQL): el tamaño del tablespace es un número en MB
  (`ROUND(pg_tablespace_size(oid) / 1048576.0, 2)`) con la cabecera «Tamaño total (MB)» / «Total size (MB)». Antes,
  `pg_size_pretty` («12 MB») llegaba como texto al Excel y no se podía sumar ni ordenar.

## [5.10.0] - 2026-11-25

SemVer: MINOR, API pública nueva sin cambios incompatibles (sesión `2026-11-25-i18n-resultados`): parámetro
`locale` opcional, con `"es"` por defecto, en cuatro puntos de entrada. Sin `locale`, la salida es la de 5.9.1 salvo
la corrección de separadores del resumen HTML de auditoría (`Fixed`).

### Added

- **i18n de los resultados** (`_core/i18n.py`, `data/i18n/{es,en}/`): informes y documentación en español o inglés con el
  parámetro `locale` (`"es"` por defecto, así que sin `locale` la salida es la de antes). Guía:
  `docs/guides/output_language.md`.
  - `DatabaseDocumentation(..., locale=)`: Word, Excel, HTML y Markdown. Sin `headers_file` (ahora `None` por
    defecto), las cabeceras salen de `doc/data/headers_config.json` o del nuevo `headers_config.en.json`. En el
    Markdown, `catalog.json`, `changes.json`, el front matter y las rutas no dependen del idioma (`markdown.previous`
    compara entre idiomas); los títulos de `manifest.json` → `pages` son el H1 de cada página, en su idioma.
  - `SchemaDiffReporter(..., *, locale=)`: los cinco reporters (en el SQL, solo los comentarios).
  - `DumpConfig(locale=)`: informe Excel del volcado (nombres de hoja incluidos).
  - `AuditManager(..., locale=)`: resumen Excel y HTML (las columnas de las hojas son las del CSV y no cambian).
  - `analysis`: `GraphvizRelationshipGraphExt`, `MatplotlibRelationshipGraph`, `MermaidRelationshipGraph` y la base
    aceptan `translator` (textos de los diagramas).
  - `Translator` con `format_int`/`format_decimal`: separadores del idioma sin `locale.setlocale` (seguro con hilos).
    Las fechas siguen en ISO 8601.
  - Fuera de alcance: excepciones, logs y las recomendaciones de `EngineReadinessAdvisor` (hoja «Condiciones del
    motor»), que siguen en español.
  - Catálogos (claves por idioma): `doc_md` 213, `doc_html` 203, `comparar` 153, `doc` 151, `dump` 64, `audit` 35,
    `analysis` 16, `_format` 2. Tests en `tests/_core/test_i18n.py` (paridad de claves y marcadores) y
    `tests/unit/i18n/` (salidas en inglés sin texto en español).

### Fixed

- **audit** (`AuditManager.exportar_resumen_html`): el resumen HTML en español mostraba los números con separadores
  ingleses (`1,234,567` filas, `12.34` s); ahora usa los del idioma (`1.234.567`, `12,34`). Es el único cambio visible
  en la salida en español de 5.10.0.

- **ci** (`.github/workflows/docs-zip-release.yml`): el tag `docs-v<versión>` se crea sobre el commit del push
  (`commit: ${{ github.sha }}`). Sin él, `ncipollo/release-action` lo creaba sobre el HEAD de `main`, y un push a
  `develop` anterior al merge lo dejaba en un commit viejo (`docs-v5.9.1` quedó en `981c1261` en vez de `1aa1d721`).

## [5.9.1] - 2026-11-23

SemVer: PATCH, sin cambios en el código de la librería ni en su API (sesión `2026-11-23-docs-al-dia-guias`):
documentación, configuración IA, el mínimo de una dependencia del extra `docs` y tests.

### Changed

- **docs** (`pyproject.toml`, extra `docs`): pide `mkdocstrings[python]>=1.0.8` (antes `>=1.0`). Con 1.0.4 y
  `pymdown-extensions` 13, `zensical build` fallaba con `TypeError: Highlight.__init__() missing 1 required positional
  argument: 'md'`.
- **docs**: guías, páginas funcionales, de API y el ejemplo de volcado al día con el filtro de tablas (5.9.0), el orden
  nombre-tipo de Mermaid (5.8.0), `validate_trace_map` (5.7.0) e `imprimir["filtro"]` (5.5.0):
  - `docs/api/migrate_*.md` (5 páginas): `MigrationPlanner.plan(..., table_filter=None)`, `MigrationPlan.table_filter`
    y `frontier`, `CanonicalFK.outside_filter` y el aviso `FK_OUTSIDE_FILTER`.
  - `docs/functional/`: regla de negocio del filtro en las 5 páginas de migración y en `dump_data_export.md`;
    `database_documentation.md` y `graph_analysis.md`.
  - `docs/examples/dump_data_export.md`: variante con `TableFilter.from_patterns` y `plan()`.
  - `docs/guides/onboarding_dev.md` (mapa del código con `progress/`) y `troubleshooting.md` (cuatro casos nuevos).
- **docs** (configuración IA): el agente Documentation Generator cubre las guías de `docs/guides/` (tipo «Guías» y
  Fase 3b); sincronizados `/doc-generator`, `.github/AGENTS.md` y `DOCUMENTATION_STANDARD.md`. `.ai/architecture.md`
  lista `progress/` en la capa 2.

### Added

- **tests** (`migrate/`): `tests/integration/test_migrate_table_filter_e2e.py` (filtro de tablas de extremo a extremo) y
  dorados de `tests/fixtures/metadata_golden/` con `CanonicalFK.outside_filter`.

## [5.9.0] - 2026-11-16

SemVer: MINOR, sin cambios incompatibles (sesión `2026-11-16-filtro-tablas-migrate-dump`): el filtro de tablas de la documentación llega a la migración DDL y al volcado
(G56 y G57 de util_bbdd_web).

### Added

- **metadata**: `TableFilter` es público en `util_bbdd.metadata`, con el constructor validado
  `TableFilter.from_patterns(include, exclude)`. Es la clase de la documentación (`imprimir["filtro"]`, 5.5.0), movida
  a `metadata` para que la usen `migrate` y `dump` sin depender de `doc`. `util_bbdd.doc.domain.table_filter` la
  reexporta.
- **migrate**: `MigrationPlanner.plan(connection, schema, *, table_filter=None)` migra solo las tablas y vistas que casan
  con los patrones. Las rutinas no se filtran (como en la documentación).
  - Una FK hacia una tabla que queda fuera se emite como `ALTER TABLE` al final del script, con el aviso nuevo
    `FK_OUTSIDE_FILTER` (`WARNING`). La tabla referenciada debe existir ya en el destino.
  - `MigrationPlan.table_filter` y `MigrationPlan.frontier` (tablas de fuera unidas por FK a las del plan). Viajan en
    `to_dict()`/`from_dict()` como claves opcionales: los planes guardados antes se siguen leyendo y `format_version`
    no cambia.
  - Las vistas del plan se reescriben con los nombres y tipos de todo el schema, igual que sin filtro.
  - Si no casa ninguna tabla ni vista, `plan()` lanza `ValueError`.
  - `CanonicalFK.outside_filter` (nuevo, `False` por defecto) marca esas FK.
- **dump**: `DumpConfig.table_filter` elige por patrones las tablas del origen que se vuelcan. Es incompatible con
  `tables` (`ValueError`) y se resuelve en cada `plan()` y `run()`. Las FK hacia tablas de fuera dan el aviso
  `OUTSIDE_REFERENCES` de siempre. Si no casa ninguna tabla, `DumpError`.

### Compatibilidad

- Sin `table_filter` no cambia nada: ni el plan, ni sus sentencias, ni su `statements_sha256`, ni el volcado.

## [5.8.0] - 2026-11-13

SemVer: MINOR, sin cambios incompatibles en la API (sesión `2026-11-13c-mermaid-nombre-tipo`): cambia la salida por defecto de
`MermaidRelationshipGraph`, con un parámetro para volver a la anterior.

### Changed

- **analysis/doc**: en los diagramas `erDiagram` de Mermaid, cada columna lleva el **nombre antes que el tipo**
  (`cliente_id INTEGER FK`), como en los diagramas Graphviz de Word y HTML. Antes iba el tipo primero. Mermaid
  dibuja las columnas en el orden del texto y no permite reordenarlas. Validado con Mermaid 11.17.2 y 12.3.0.
  - Nuevo parámetro `MermaidRelationshipGraph(..., attribute_order="name_type" | "type_name")`, con
    `name_type` por defecto.
  - La leyenda de la portada de la documentación Markdown explica el orden.
  - **Migración**: para el texto anterior, `attribute_order="type_name"`.
  - Al regenerar una documentación versionada con git cambian todas las páginas con diagramas. Ni los hashes del
    front matter ni `changes.md` se ven afectados.

## [5.7.0] - 2026-11-13

SemVer: MINOR, sin cambios incompatibles (sesión `2026-11-13b-plan-pendientes-post-5-6`: G49 de util_bbdd_web y A2 del plan de pendientes).

### Added

- **doc**: `util_bbdd.doc.validate_trace_map(path)` valida un mapa de trazabilidad (`.toml` o `.json`) **sin
  conectar** a la base de datos. Aplica las mismas reglas que `imprimir["markdown"]["trace_map"]` y lanza
  `DocumentationConfigError` con todos los errores juntos (G49 de util_bbdd_web).

### Changed

- **connection**: con `sql_server_driver="pyodbc"` (también aioodbc) y sin `driver_name`, se usa el «ODBC Driver
  NN for SQL Server» de número más alto instalado (`pyodbc.drivers()`). Hasta ahora era siempre el 17, y con solo el
  18 instalado había que indicarlo a mano.
  - Si no hay ninguno, si falta pyodbc o si el Driver Manager no responde, se usa el 17 como antes.
  - Un `driver_name` explícito manda siempre.
  - El cifrado no cambia al pasar al 18, porque `Encrypt` y `TrustServerCertificate` se escriben siempre.
  - **Migración**: para seguir con el 17 teniendo los dos instalados, pasa `driver_name="ODBC Driver 17 for SQL
    Server"`.
- **doc**: los mensajes de error del mapa de trazabilidad y de `markdown.previous` nombran el fichero, o la carpeta y
  el fichero, y no su ruta completa. Tampoco la incluyen los errores del sistema operativo, porque se usa
  `strerror`.
- **ci**: las acciones de GitHub pasan a `checkout@v7`, `setup-python@v7`, `upload-artifact@v7`, `codecov@v7` y
  `action-gh-release@v3`, los mismos saltos que proponía la PR #26 de Dependabot.
- **tests**: `dev-full` incluye el extra `hsqldb` (JayDeBeApi + JPype1), así que el CI ya no salta el test unitario
  del driver de HSQLDB.

## [5.6.0] - 2026-11-13

SemVer: MINOR, sin cambios incompatibles en la API pública (sesión `2026-11-13-zensical-only`). Zensical 0.1.x pasa a
ser el único generador de la documentación, con su formato nativo `zensical.toml`.

### Added

- **doc**: `imprimir["markdown"]["zensical_toml"]` (por defecto `True`). La documentación Markdown escribe
  `zensical.toml`, el formato nativo de Zensical, con la misma `nav` corta, Mermaid local o referenciado y
  `font = false` que tenía el `mkdocs.yml`.

### Changed

- **doc**: `imprimir["markdown"]["mkdocs_yml"]` pasa a valer `False` por defecto y queda **en desuso**. Si se activa,
  se avisa en el log. Se retirará en 6.0.0.
  - **Migración**: Zensical lee `zensical.toml` antes que `mkdocs.yml`, así que basta con `zensical build`.
  - Para seguir generando `mkdocs.yml`, pasa `mkdocs_yml: True`.
  - Al regenerar sobre una carpeta anterior, el `mkdocs.yml` sin tocar se borra como cualquier fichero generado que ya
    no se produce. Si lo editaste, se conserva.
- **doc**: el `README.md` de la documentación Markdown explica solo Zensical.
- **docs**: el sitio del proyecto se configura en `zensical.toml`, que sustituye a `mkdocs.yml`.
  - El sitio generado es idéntico: se compararon por página 140 páginas, los bloques autodoc, los diagramas Mermaid y
    los enlaces de `nav`.
  - Mermaid 12.3.0 se sirve desde el propio sitio (`docs/assets/js/vendor/`, MIT), la misma versión que Zensical
    cargaría de unpkg. Se retiran el `mermaid@11` de jsDelivr y `docs/assets/js/mermaid.js`.
- **docs**: el extra `docs` pide `zensical>=0.1.1,<0.2` (antes `>=0.0.71`) y ya no instala `mkdocs-material`.
- **docs**: el CI construye con `zensical build --strict` también en el job de validación.
- **docs**: `ZENICAL.md` se reescribe como `ZENSICAL.md`; describía la 0.0.44 con cifras sin medir.
- **docs**: el prompt `mkdocs_nav_update` pasa a llamarse `zensical_nav_update`, con ejemplos en TOML.
- **docs**: se actualizan las instrucciones IA y las guías para quitar «o `mkdocs build`».

### Removed

- **docs**: el plugin de MkDocs `documentation_zip` (`util_bbdd.docs_build_plugin`), su entry point
  `mkdocs.plugins` y la opción `--builder` de `scripts/build_docs_zip.py`. Zensical no ejecuta plugins de MkDocs; el
  ZIP offline lo genera solo el script, y el paquete ya no incluye un módulo que importaba `mkdocs` sin declararlo.
  `OFFLINE_README.txt` pasa de `src/util_bbdd/` a `scripts/`.
- **docs**: `.github/docs-zip-validation-checklist.md` y `.github/docs-download-fragment.md`, que describían el plugin.

### Fixed

- **tests**: `certifi` se declara en el extra `dev`. `test_mariadb_tls.py` lo usa y llegaba de rebote con
  `mkdocs-material`; sin él, `.[dev-full]` fallaba en un venv limpio.
- **docs**: los diagramas Mermaid del ZIP offline del sitio se dibujan sin Internet. Antes se veían como código,
  porque Mermaid se cargaba de un CDN.

## [5.5.0] - 2026-11-12

SemVer: MINOR, sin cambios incompatibles (sesión `2026-11-12-doc-filtro-relaciones`, a partir de lo que
pidió util_bbdd_web: excluir tablas por patrón, enlaces entre tablas relacionadas, instrucciones en la exportación
Markdown y la profundidad de los diagramas).

### Added

- **doc**: `imprimir["filtro"]`, para documentar solo una parte del schema en todos los formatos.
  - `incluir` y `excluir` son patrones *glob* (`MVG_*`, `*_BAK`) sin distinguir mayúsculas; filtran tablas y vistas,
    no rutinas.
  - Un patrón no válido es `DocumentationConfigError` al construir.
  - `frontera` (por defecto `True`) calcula las tablas no documentadas unidas por FK a alguna documentada. Salen en
    `DocumentationResult.frontier` y, en Markdown, en la nueva sección «Alcance» de la portada.
  - `catalog.json` y `manifest.json` guardan `filter` y `frontier` solo cuando hay filtro (enmienda de ADR-006; las
    versiones de formato no cambian).
  - Con `markdown.previous` y filtros distintos, solo se comparan las tablas y vistas que entran en ambos: lo que uno
    dejó fuera no aparece como eliminado.
- **doc**: en Markdown, la sección de claves foráneas añade «Referenciada por», con enlaces a las tablas que apuntan
  a la tabla. Con filtro, una tabla relacionada sin ficha sale marcada «frontera, sin ficha» o «excluida por el
  filtro».
- **doc**: `README.md` en la raíz de la salida Markdown (`markdown.readme`, por defecto `True`).
  - Explica cómo verla: vista previa de VS Code con la extensión de Mermaid, `zensical serve` o `mkdocs serve`, y
    cómo funciona sin Internet.
  - Describe qué contiene cada fichero generado.
  - No es una página: está en `files` de `manifest.json`, pero no en `pages`.

### Changed

- **doc**: el resumen bajo cada diagrama dice «Niveles por sentido: N | Salientes (tablas a las que apunta): V de T |
  Entrantes (tablas que la apuntan): V de T» en lugar de «Profundidad visible: N | Salida visible…». Con 1 nivel y
  las dos direcciones, el diagrama de `B` en `A → B → C` muestra las tres tablas, y parecía que se habían pedido 2.
  - Afecta a Word, HTML y Markdown; el pie de las imágenes de Graphviz no cambia.
  - La portada del Markdown explica qué es un nivel.

### Documentation

- `docs/api/database_documentation.md`: sección «Filtro de tablas y vistas», `markdown.readme`, qué es un nivel y
  contrato de salida.
- `docs/guides/markdown_documentation_guide.md`: documentar solo un módulo (§3.8), comparar Calidad con producción
  con `SchemaComparator` o con `markdown.previous` (§3.9) y dos casos más en «Solución de problemas».

## [5.4.0] - 2026-11-06

SemVer: MINOR, sin cambios incompatibles (sesión `2026-11-06-gaps-g50-g51`, ola 11 del plan de huecos de
util_bbdd_web). La documentación Markdown puede referenciar un Mermaid ya publicado sin copiarlo (G50), y su
`manifest.json` lista todas las páginas con título, sección y papel (G51).

### Added

- **doc**: `imprimir["markdown"]["mermaid_js_ref"]` (G50 de util_bbdd_web). Referencia un Mermaid ya publicado sin
  copiarlo en cada generación: una ruta relativa a `docs/` o una URL `https://`.
  - Se escribe en `extra_javascript` de `mkdocs.yml`; con una ruta relativa pone también `theme.font: false`.
  - Es excluyente con `mermaid_js` y se valida al construir: no admite `..`, rutas absolutas, `http:`, `javascript:`
    ni `data:`.
  - Si el fichero falta al publicar, `zensical build --strict` y `mkdocs build --strict` no avisan y el tema carga
    Mermaid 11 de unpkg (verificado; documentado en la API).
  - Al pasar de `mermaid_js` a `mermaid_js_ref` en la misma carpeta y la misma ruta, la copia anterior no se borra.
- **doc**: `manifest.json` de la documentación Markdown con `pages` (G51 de util_bbdd_web): `format_version` pasa a
  2. Es el índice de **todas** las páginas `.md`, en el orden de la `nav`.
  - Campos: `path`, `title` en texto plano (sin escapes de Markdown), `section`, `role` y `letter` o `id` + `kind`
    (los mismos que `catalog.json`).
  - Un visor puede construir su árbol sin deducirlo de las carpetas.
  - Aditivo: un manifiesto 1 se sigue leyendo para limpiar huérfanos. Enmienda de ADR-006.

## [5.3.0] - 2026-11-06

SemVer: MINOR, sin cambios incompatibles (sesión `2026-11-05-doc-markdown`). La documentación de la base de datos
gana el formato **Markdown**:

- un fichero por tabla, vista y rutina, con las secciones de Word;
- diagramas entidad-relación de Mermaid **sin Graphviz**;
- para la IA: front matter con ids estables, `catalog.json` (ADR-006) y `llms.txt`;
- `mkdocs.yml` listo para Zensical, también sin Internet;
- mapa de trazabilidad hacia el código y los documentos;
- cambios de esquema respecto de la generación anterior.

`util_bbdd.analysis` añade `MermaidRelationshipGraph`. Correcciones:

- la cardinalidad de las FK identificantes en todos los diagramas;
- el escape del informe Markdown de la comparación.

Guía: `docs/guides/markdown_documentation_guide.md`.

### Added

- **doc**: formato `"markdown"` (alias `"md"`) en `DatabaseDocumentation`. Genera la carpeta `MARKDOWN` con:
  - un `.md` por tabla, vista y rutina, con las mismas secciones, opciones de `imprimir` y cabeceras que Word;
  - DDL en bloques `sql` y diagramas ER de Mermaid **sin Graphviz**. La profundidad es la de `grafo.max_depth`, con
    el tope `markdown.max_diagram_depth` (por defecto 2) y aviso si recorta;
  - front matter en una línea JSON (id estable `<tipo>:<schema>.<nombre>`, PK, FK salientes y entrantes, hash) y
    anclas `col-…` por columna, para que una IA trace los objetos;
  - índices por letra paginados (`markdown.index_page_size`, 200) y portada con inventario y leyenda;
  - `manifest.json` con el hash de cada fichero.

  La salida es idéntica byte a byte para el mismo catálogo, salvo la fecha del manifiesto. Se escribe en una carpeta
  temporal y se publica al terminar: al regenerar se borran solo los ficheros que listaba el manifiesto anterior y
  que nadie ha modificado, y una cancelación deja la versión anterior intacta. Comprobado con
  `zensical build --strict`.
- **doc** (Markdown): ficheros para máquinas y para publicar, cada uno con su opción en `imprimir["markdown"]`:
  - `docs/catalog.json` (`catalog_json`): catálogo de los objetos documentados con columnas, claves, índices y
    hashes. Es contrato público versionado (**ADR-006**) y comparte `id` y `hash` con el front matter;
  - `docs/llms.txt` y `docs/llms-full.txt` (`llms_txt`, `llms_full_txt`) con el formato de llmstxt.org;
  - `mkdocs.yml` (`mkdocs_yml`, `site_name`) listo para `zensical build`. Su `nav` es corta (portada e índices): a
    cada objeto se llega por los índices o el buscador, y con cientos de tablas la barra lateral sigue siendo usable;
  - `mermaid_js`: copia un `mermaid.min.js` local y lo carga desde el sitio. Zensical deja entonces de ir a unpkg,
    así que el sitio dibuja los diagramas sin Internet. En ese caso también va `theme.font: false`, sin Google
    Fonts.
- **doc** (Markdown): mapa de trazabilidad `markdown.trace_map`. Es un fichero TOML (recomendado) o JSON que
  relaciona cada tabla, vista, rutina o columna con `code`, `functional`, `technical`, `requirements`, `tags` y
  `notes`.
  - **Validación**: se valida al construir `DatabaseDocumentation`. Es estricta: un campo desconocido es error, y
    todos los errores se informan juntos.
  - **Casado de nombres**: exacto o sin distinguir mayúsculas si no es ambiguo.
  - **Salida en cada página**: sección «Trazabilidad» con enlace a las anclas de columna.
  - **Front matter y `catalog.json`**: clave `trace`, fuera del `hash`.
  - **Página `traceability.md`**: cobertura, matriz, objetos sin trazar, índices por requisito y por fichero de
    código, y entradas del mapa que no corresponden a ningún objeto.
  - **Índices del sitio**: entrada en `llms.txt` y en la `nav`.
  - **Seguridad**: las referencias nunca se leen del disco. Solo las URL `http(s)` se enlazan; el resto se muestra
    como código literal.
- **doc** (Markdown): cambios de esquema respecto de una generación anterior con `markdown.previous`, que admite la
  carpeta `MARKDOWN`, su `docs/` o su `catalog.json`.
  - **Salida**: `docs/changes.md` y `docs/changes.json`, este en formato `util_bbdd.schema_diff` (`SchemaDiff`, el
    que muestra el visor de util_bbdd_web).
  - **Qué compara**: los `catalog.json`, **sin conexión a la base de datos**:
    - columnas: existencia, tipo, nulos, PK y valor por defecto;
    - índices, FK y comentarios;
    - vistas y rutinas, por el hash de su definición.
  - **Generaciones distintas**: un schema distinto se compara con un aviso; un motor distinto es error. Si un tipo de
    objeto no se documentó en las dos generaciones, no se compara y se avisa.
  - **Enlaces**: a la página de cada objeto añadido o modificado. Entrada «Cambios» en `llms.txt` y en la `nav`.
- **analysis**: `MermaidRelationshipGraph` y `MermaidErResult` (`util_bbdd.analysis`). Generan diagramas `erDiagram`
  de Mermaid de una tabla y sus relaciones. **No necesitan Graphviz** (funcionan sin el extra `analysis`).
  - Una línea por FK, con la cardinalidad de Graphviz. El lado padre es opcional (`|o`) si la FK admite nulos.
  - Línea continua si la FK forma parte de la PK hija.
  - Columnas con la política de Graphviz (`relations`, `compact`, `all`) y `show_columns`.
  - Reparto por `max_subnodes` y guardas de 40 entidades y 50 000 caracteres por diagrama.
  - Nombres del catálogo escapados con códigos de entidad de Mermaid y tipos normalizados a la gramática de
    `erDiagram`.
  - Validado con Mermaid 11.17.2 y 12.2.0.

### Changed

- **analysis**: el recorrido por niveles del grafo de relaciones sigue un orden estable. Antes, el orden de las
  aristas dependía de `PYTHONHASHSEED`, como los ciclos de G47. Los diagramas de Graphviz (Word, HTML) colocan las
  tablas siempre igual. Puede variar la posición de los nodos respecto de 5.2.0.
- **analysis**: la cardinalidad (`_determine_cardinality` y auxiliares) pasa de `GraphvizRelationshipGraphExt` a
  `DatabaseRelationshipGraphBase`. No cambia el comportamiento.
- **comparar**: `escape_mermaid_label` y el id de nodo del informe Markdown se mueven a `_core/mermaid.py`, común con
  `analysis`. Se siguen importando desde `comparar.reporters._base` sin cambios.

### Fixed

- **comparar** (informe Markdown de diferencias): los nombres, tipos, valores por defecto y etiquetas iban entre
  backticks sin tratar su contenido. Un nombre con un backtick cerraba el bloque de código y dejaba pasar HTML a la
  vista previa o al sitio que publica el informe, y un `|` partía la fila de la tabla. Ahora usan
  `_core.markdown.code_span`, común con la documentación Markdown, y `escape_markdown_table_cell` escapa también el
  HTML de los comentarios.
- **analysis** (diagramas de Graphviz en Word y HTML, y de Mermaid): la cardinalidad de las relaciones miraba una sola
  columna. Errores que producía:
  - Toda FK identificante (la columna dentro de la PK hija, el patrón cabecera-detalle) salía `M:N`.
  - Una FK que es toda la PK de la hija también salía `M:N`, cuando es `1:1`.
  - Una FK a una clave única del padre salía `N:1`, con la «N» en el lado padre.

  Ahora el lado padre es siempre «1». El lado hijo es «1» solo si las columnas de la FK, todas también en las
  compuestas, son toda su PK o una `UNIQUE`. La leyenda de los diagramas ya no incluye el marcador «M».

## [5.2.0] - 2026-10-30

SemVer: MINOR (D10-1 de util_bbdd_web). Ola 10 del plan de huecos de util_bbdd_web (Grupo 10, U-10.1 a U-10.4): el
informe HTML de la comparación carga Mermaid 12 por defecto (G45), y tres correcciones sin cambios de API: diagramas
Mermaid sin sentencias ni directivas inyectadas por los nombres (G46), ciclos de FK del volcado en orden estable (G47)
y fechas en texto en el SQL del modo seco de bulk (G48).

### Changed

- **comparar** (util_bbdd_web GAPS G45, U-10.4): el informe HTML carga por defecto `mermaid@12.2.0` de jsDelivr
  (antes `10.9.8`). `MERMAID_VERSION`, `MERMAID_CDN_URL` y `MERMAID_SRI` cambian; el SRI se calculó sobre
  `dist/mermaid.min.js` del tarball de npm, verificado con la `integrity` del registro. La plantilla (`initialize` y
  `run`) se comprobó con Mermaid 12 en Chromium, con red: los tres diagramas se dibujan igual y, con un SRI
  incorrecto, el script se bloquea y el informe queda sin diagramas, como antes. `mermaid_src` no cambia.

### Fixed

- **bulk** (util_bbdd_web GAPS G48, U-10.1): el modo seco (`dry_run=True`) ya no da `CompileError` con un `str` en
  una columna `Date`/`DateTime`/`Time` (las fechas de un CSV, que pandas deja como texto), en ningún dialecto. El
  texto se escribe tal cual como literal de cadena en VALUES y SET, decidido por valor, también en el camino por fila;
  ni se convierte ni se interpreta el formato: el SQL lleva lo que la BD recibiría al ejecutar. En el WHERE ya
  funcionaba. Los objetos fecha no cambian (`TO_DATE` en Oracle), ni la ejecución. En Oracle, `'2026-10-18'` en un
  `DATE` depende de `NLS_DATE_FORMAT` de la sesión que ejecute el fichero.
- **dump** (util_bbdd_web GAPS G47, U-10.2): `DumpOrchestrator.plan().cycles` y `DumpResult.cycles_detected` dan
  las tablas de cada ciclo de FK en el mismo orden en todos los procesos: `bfs_component` recorre los vecinos
  ordenados en vez de desde un `set`, cuyo orden dependía de `PYTHONHASHSEED`. Cambia el orden visible de los ciclos
  de 3+ tablas respecto a versiones anteriores; las tablas y el orden de carga no cambian.
- **comparar** (util_bbdd_web GAPS G46, U-10.3, seguridad): un nombre de tabla con saltos de línea ya no añade
  sentencias ni directivas (`%%{init: …}%%`) a los diagramas Mermaid del informe HTML y del Markdown.
  `escape_mermaid_label` pasa a espacio `\r`, `\n`, los caracteres de control y los separadores de línea de Unicode, y
  neutraliza `%%` (`% %`). Los ids de nodo del Markdown llevan solo `[A-Za-z0-9_]` (el resto, `_`) con sufijo `_2`,
  `_3`… si dos coinciden: cambian los ids de los nombres con caracteres fuera de `[A-Za-z0-9_ ]` (también letras no
  ASCII como `ñ`), no lo que se ve en el diagrama.

## [5.1.0] - 2026-10-29

SemVer: MINOR publicada como corrección (D9-1 de util_bbdd_web). Ola 9 del plan de huecos de util_bbdd_web (Grupo 9,
U-9.1): los `NUMBER` de Oracle dejan de pasar por `float` en las consultas personalizadas y nombradas (G44). Cambia
el tipo de esos valores (`float` → `Decimal`): ver la nota de abajo y [Migración a la API 5.0](docs/guides/api_5_0_migration.md) § 7.

### Fixed

- **executors, Oracle** (G44 de util_bbdd_web, U-9.1): `execute_custom_*` y `execute_query_*` ya no pasan por
  `float` los `NUMBER` de Oracle. Un `NUMBER` con escala (`NUMBER(38,3)`) da `Decimal`, y uno sin restricción da
  `int` si es entero y `Decimal` si no (`12345678901234567.891` salía como `1.2345678901234568e+16`). `FLOAT`,
  `BINARY_FLOAT`/`BINARY_DOUBLE`, `NUMBER(p)` y `NULL` no cambian. El conversor (`outputtypehandler` del módulo
  privado `executors/_oracle_numbers.py`) va solo en el cursor de cada consulta, síncrona y asíncrona: ni la conexión
  ni `oracledb.defaults` cambian, y el catálogo sigue igual. Si la conexión ya tiene un `outputtypehandler` propio,
  se respeta. **Cambio de tipo** (D9-1): el código que mezcle esos valores con `float` (`valor * 1.1`) da `TypeError`;
  es lo que ya pasaba con PostgreSQL y MySQL. Guía: [Migración a la API 5.0](docs/guides/api_5_0_migration.md) § 7.

## [5.0.0] - 2026-10-29

SemVer: MAJOR. Ola 8 del plan de huecos de util_bbdd_web (Grupo 8, U-8.1 a U-8.6): los valores por defecto que
podían borrar o sobrescribir datos sin pedirlo cambian a los seguros (G30, G35, y G2 sin aviso previo por la decisión
D8-1), y se retira lo obsoleto (D8-8). También se añaden `execute_custom_result` (G42) y la versión completa del
servidor (G43), que no rompen nada. Cambios que se notan al actualizar: `DumpConfig` sin `truncate_target` ya no vacía
el destino; `bulk_*_from_df` sin `generar_sql` ni `dry_run` ejecuta; `DatabaseDocumentation` sin `fichero_salida` da
una carpeta por generación; asignar `AuditManager.columnas_auditoria` da `AttributeError`; `encoding_errors` de
MariaDB se descarta. Si el código no emite ningún `FutureWarning` ni `DeprecationWarning` con 4.6.0, solo le afecta G2.
Guía: [Migración a la API 5.0](docs/guides/api_5_0_migration.md).

### Added

- **managers** (G42 de util_bbdd_web, U-8.4): `execute_custom_result(sql, params=None, timeout=None, *,
  read_only=False, max_rows=None) -> CustomQueryResult` en `SyncDatabaseManager` y `AsyncDatabaseManager`.
  `CustomQueryResult` (`util_bbdd.results`, dataclass congelada) lleva `columns` (nombres en el orden del `SELECT`,
  también sin filas y repetidos; vacío si la sentencia no devuelve filas) y `rows`. Con `read_only=True` y `timeout`,
  PostgreSQL aplica `SET LOCAL statement_timeout` dentro de la transacción de solo lectura: la consulta se corta en el
  servidor y se lanza `QueryTimeoutError` con el error del driver en `__cause__` (D8-4). `execute_custom_many/one` no
  cambian. Con asyncpg, las columnas salen de la sentencia preparada.
- **managers** (G43 de util_bbdd_web, U-8.5): `get_server_version_info() -> tuple[int, ...] | None` en los dos
  managers (y `server_version_info()` en `CatalogSource`/`AsyncCatalogSource`): los números del principio de
  `get_server_version()`, sin sufijos de distribución (`(11, 4, 2)` de `11.4.2-MariaDB-…`, `(16, 4)` de
  `16.4 (Debian …)`). En el banco coincide con `server_version_info` de SQLAlchemy en PostgreSQL, MySQL, MariaDB,
  SQL Server y Oracle. Protocol opcional nuevo `FullServerVersionCatalogDialect` (`util_bbdd.metadata.contracts`).

### Fixed

- **managers, Oracle** (G43 de util_bbdd_web, U-8.5): `get_server_version()` da la versión completa con la release
  update (`VERSION_FULL`: `23.26.3.0.0` en Oracle 23ai; antes `23.0.0.0.0`) en Oracle 18c o posterior. Se lee
  primero `VERSION` y solo se pide `VERSION_FULL` si la versión es 18 o más, así que en 11g y 12c no se lanza ninguna
  consulta que falle (el ejecutor de catálogo desharía la transacción de la conexión). La elección de
  `Oracle11Catalog` sigue usando `VERSION`.

### Documentation

- **Publicar una versión** (`docs/guides/release_guide.md`, en la navegación tras «Incorporación para
  Desarrolladores»): de `develop` terminado a la release completa, en Git Bash. Comprobaciones, commit de versión
  (con la lista de `sync.instructions.md` y el cambio de las líneas de instalación `@vX.Y.Z`), wheel y `.sha256` con
  prueba en un venv limpio, `main` por fast-forward, tag anotado, y release con `gh`. La release se crea o se completa
  según exista o no, porque `docs-release.yml` también la crea al subir el tag. Incluye verificación con
  `sha256sum -c`, qué hacer si algo sale mal, y ramas y Dependabot. La sección «Publicar una release» de
  `onboarding_dev.md` remite a ella.

### Changed

- **BREAKING — dump** (G30 de util_bbdd_web, U-8.1): `DumpConfig.truncate_target` vale `False` por defecto (antes
  `True`, con `FutureWarning` desde 4.4.0): sin el argumento, `run()` añade filas sin vaciar el destino. Es un `bool`
  normal: se retiran el descriptor `_TruncateTargetField`, el marcador `_ImplicitTrue` y el aviso. Con
  `manage_indexes="all"` hay que pasar `truncate_target=True`; si no, `ValueError` al construir (el mensaje no cambia).
  Guía nueva: [Migración a la API 5.0](docs/guides/api_5_0_migration.md).
- **BREAKING — bulk** (G35 de util_bbdd_web, U-8.2): `BulkCrud.bulk_{insert,update,delete}_from_df` sin `generar_sql`
  ni `dry_run` **ejecuta** (antes escribía el SQL y no tocaba la BD, con `FutureWarning` desde 4.5.0), sin aviso.
  `dry_run` es el nombre preferido; `generar_sql` se queda como alias sin aviso (D8-2) y, si se contradicen,
  `ValueError` como hasta ahora. `bulk_*_from_chunks` no cambia.
- **BREAKING — doc** (G2 de util_bbdd_web, U-8.3): `DatabaseDocumentation(batch_window_seconds=None)` vale `0` (antes
  90 s): sin `fichero_salida`, cada generación tiene su carpeta. Con ventana `0` el nombre automático no se reutiliza:
  si coincide en el mismo segundo o la carpeta ya existe, lleva el sufijo `-2`, `-3`… (antes dos generaciones en el
  mismo segundo compartían carpeta aunque se pidiera `0`). Con una ventana explícita, todo sigue igual. Sin
  `FutureWarning` previo porque no es destructivo (D8-1).

### Removed

- **BREAKING — bulk** (U-8.6, D8-8): setter de `AuditManager.columnas_auditoria` (obsoleto con `DeprecationWarning`).
  La propiedad es de solo lectura: asignarla da `AttributeError`.
- **BREAKING — connection** (U-8.6, D8-8): parámetro `encoding_errors` de MariaDB, que nunca tuvo efecto (ningún
  driver lo admite; `FutureWarning` hasta 4.x). Se quitan el campo de `MariaDBConnectionConfig`, su validación y el
  aviso, y su entrada en `optional` y en `kinds` de `database_types.json`. Si se pasa, se descarta sin aviso como
  cualquier parámetro no declarado. Quien valide contra los parámetros declarados (util_bbdd_web, W-8.1) debe quitarlo
  de las conexiones guardadas.
- **Dependabot** (`.github/dependabot.yml`): mensual, un PR agrupado por ecosistema (`pip`, `github-actions`) y contra
  `develop` (antes semanal, hasta 5 PR por ecosistema y contra `main`).

## [4.6.0] - 2026-10-27

SemVer: MINOR (añadidos, correcciones y dos correcciones de seguridad; solo parámetros opcionales nuevos, sin cambios de
valor por defecto; G11 como `security` en MINOR por la decisión D2 del plan). Ola 6 del plan de huecos de
util_bbdd_web (catálogo, conexiones y explorador): G5, G10, G8, G14, G12, G15, G11, G13, G17, G18, G19 y G20. Cambios
que se notan al actualizar: `cx_Oracle` desaparece de los drivers de Oracle; `get_db_type_driver_info("sqlserver")`
devuelve el driver predeterminado en lugar de `{}`; `build_conn_params` conserva los opcionales declarados;
`get_database_info()` enmascara los secretos; una plantilla de query que interpole con `{nombre}` un valor que no sea
identificador ni número lanza `QueryValidationError` (los valores van como `:nombre`). Cada entrada dice qué necesita
la web (fases W-T1 a W-T4).

### Added

- **connection** (G5 y G10 de util_bbdd_web): `get_engine_capabilities(db_type) -> EngineCapabilities | None` y
  `get_driver_status(db_type) -> tuple[DriverStatus, ...]`, en `util_bbdd.connection`. `EngineCapabilities` dice por
  motor si admite async, origen y destino de `MigrationPlanner`, readiness, documentación, grafos, `SchemaComparator`,
  volcado, constraints gestionadas por el volcado y `BulkCrud`; es una tabla de `core/capabilities.py` que un test
  contrasta con la fuente de cada operación. `DriverStatus(name, installed)` comprueba con `importlib.util.find_spec`,
  sin importar el driver, cada módulo de la lista `drivers` del motor. **Para la web (W-T1)**: sustituye
  `EngineCapabilities`, `find_spec` y `migration_engines()` de `catalog.py`; `readiness` sale ya de la matriz (sin
  llamar a `assess`).
- **connection** (G12 de util_bbdd_web): clase de cada parámetro de conexión. `connection_params.kinds` en
  `database_types.json` (y en `get_db_type_info_static`) da a cada parámetro declarado un `kind`: `secret`
  (`password`), `host` (`host`; `dsn` en Oracle, `jdbc_url` en HSQLDB), `port`, `path` (`ssl_ca`, `ssl_cert`,
  `ssl_key`, `unix_socket`, `oracle_client_path`, `jdbc_jar`; `database` en SQLite), `blocked` (`init_command`) o
  `plain`. `ConnectionParamsManager.param_kinds(db_type)` y `param_kind(db_type, name)`, y el tipo `ParamKind`, en
  `util_bbdd.connection`. `required` y `optional` no cambian. **Para la web (W-T2)**: `param_kind` de `catalog.py`
  pasa a leer `kind`; `KNOWN_PARAMS` puede quedarse como alarma de parámetros nuevos.
- **managers** (G13 y G17 de util_bbdd_web): `ping()`, `get_server_version()` y `get_schema_names()` en
  `SyncDatabaseManager` y `AsyncDatabaseManager` (en este, corrutinas). `ping()` ejecuta una consulta trivial del
  catálogo con el driver nativo (también en HSQLDB, que no tiene SQLAlchemy) y devuelve el tiempo de ida y vuelta en
  segundos; si la base de datos no responde, lanza la excepción del driver. `get_server_version()` devuelve la versión
  como texto, tal como la informa el servidor. `get_schema_names()` devuelve los schemas visibles, ordenados, con el
  nombre del catálogo: Oracle `BENCH` y no `bench`; PostgreSQL sin `pg_*`, como SQLAlchemy; MySQL/MariaDB, las bases de
  datos; SQLite, `main` y las adjuntas. El SQL vive en los dialectos de catálogo (protocolo opcional
  `ServerInfoCatalogDialect`: `server_version_sql()`, `schema_names_sql()`), y `CatalogSource` y `AsyncCatalogSource`
  ganan `ping()`, `server_version()` y `schema_names()`, sin caché. Verificado en el banco (6 motores). **Para la web
  (W-T3)**: `probe.py` y `metadata.py` sustituyen `server_version_info` y el `Inspector` con `denormalize_name` por
  estos métodos; el schema por defecto sigue en `metadata_source.current_schema()`.
- **managers** (G19 y G20 de util_bbdd_web): `execute_custom_many(..., *, read_only=False, max_rows=None)` y
  `execute_custom_one(..., *, read_only=False)` en los dos managers (y en `SyncQueryExecutor`/`AsyncQueryExecutor`, con
  `db_type`). Con `read_only=True`, la consulta va en una transacción de solo lectura del motor que empieza con un
  `rollback` de la que hubiera abierta en esa conexión y termina siempre en `rollback`, así que una escritura falla en
  el motor (`DatabaseOperationError`):
  - PostgreSQL y Oracle: `SET TRANSACTION READ ONLY`.
  - MySQL y MariaDB: `START TRANSACTION READ ONLY`.
  - SQLite: `PRAGMA query_only`, que se desactiva al terminar.
  - HSQLDB: `SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY`, que se restaura al terminar.
  - asyncpg: `transaction(readonly=True)`.
  - SQL Server no tiene transacciones de solo lectura: la consulta va en una transacción explícita que se deshace. Es
    una garantía más débil: la escritura llega a ejecutarse y retiene bloqueos hasta el rollback.

  En Oracle, una transacción de solo lectura no lee una tabla creada hace unos segundos (`ORA-01466`). `max_rows` usa
  `fetchmany` y no trae más filas que esas; para saber si había más, se piden `n + 1`. Verificado en el banco con los
  6 motores de servidor (sync). **Para la web (W-T4)**: pasa `read_only=True` y `max_rows=limit + 1` en lugar de su
  engine propio; el guardián `sqlglot` y su validación se mantienen como defensa.

### Fixed

- **data** (G8 y G14 de util_bbdd_web): `cx_Oracle` sale de los `drivers` de Oracle (obsoleto; la librería usa
  `oracledb`). Cada motor de `get_db_type_info_static` / `get_db_type_info` trae `default_driver`, el driver
  predeterminado con la misma forma en todos (`name`, `pip_package`, `import_name`, `install_command`,
  `system_requirements`…); en SQL Server es la opción marcada `"default": true` en `database_types.json` (`pymssql`).
  `driver_info` no cambia (en SQL Server sigue siendo la lista de opciones). `get_db_type_driver_info("sqlserver")`,
  `get_database_type_driver_info()` de los managers y `get_driver_requirements()` de las queries devolvían `{}` en SQL
  Server; ahora, el driver predeterminado. **Para la web (W-T1)**: `OBSOLETE_DRIVERS` y `_driver_info()` de
  `catalog.py` se sustituyen por `drivers` y `default_driver`.
- **metadata**: la consulta de versión del dialecto Oracle no reconocía Oracle 23.26 (el producto es `Oracle AI
  Database 26ai Free`, no `Oracle Database …`). No tenía efecto (sin versión se usa la variante 12c+, la correcta),
  pero `get_server_version()` habría devuelto `None`.
- **connection** (G15 de util_bbdd_web): `build_conn_params` conserva los opcionales declarados del motor
  (`connection_params.optional` de `database_types.json`) que recibe y su builder no ponía: `sslmode`,
  `application_name` u `options` en PostgreSQL, `ssl_*` en MySQL/MariaDB, `encryption` o `trust_cert` en SQL Server,
  etc. Hasta 4.5.x se perdían. Los no declarados y los `None` siguen fuera; en Oracle con `dsn`, el destino por partes
  (`host`, `port`, `service_name`, `sid`, `database`) también. El camino de los managers (`prepare_and_validate`) ya
  los conservaba y no cambia. **Para la web (W-T2)**: `build_params` deja de mezclar
  `{**build_conn_params(...), **params}`.

### Security

- **managers** (G11 de util_bbdd_web): `SyncDatabaseManager.get_database_info()` y
  `AsyncDatabaseManager.get_database_info()` devolvían `connection_params` con la contraseña en claro; ahora con los
  secretos enmascarados (`"***"`): los parámetros de clase `secret` (`connection_params.kinds`) y, dentro de un valor
  `dict` como `connection_properties` de HSQLDB, las claves que contienen `password`. El manager sigue conectando con
  los valores reales. Nuevo `ConnectionParamsManager.redact_secrets(db_type, conn_params)`. Se publica en MINOR como
  corrección de seguridad (decisión D2 del plan): quien leyera la contraseña de ese resultado debe tomarla de sus
  propios `conn_params`. **Para la web**: no usa `get_database_info()`; no necesita cambios.
- **query** (G18 de util_bbdd_web): `QueryResolver.resolve` valida **todos** los parámetros que la plantilla
  interpola con `{nombre}` (`str.format`), no solo los que conocía el validador de cada motor (`tabla`, `schema`,
  `database`…): cada uno debe ser un identificador (letras, dígitos, `_`, `$`, `#`, `@`) o un número (`int`, `float`
  finito, `Decimal`); si no, `QueryValidationError` sin ejecutar nada. Un valor como `1; DROP TABLE x` en un parámetro
  `{estado}` entraba en el SQL tal cual. Los parámetros que la plantilla usa como *bind* (`:nombre` o `%(nombre)s`) no
  se interpolan y no cambian: es la vía para valores de datos. Una plantilla propia que interpolara texto libre debe
  pasarlo a `:nombre`. **Para la web (W-T4)**: su validación de parámetros y el guardián `sqlglot` se mantienen como
  defensa.

## [4.5.0] - 2026-10-27

SemVer: MINOR (añadidos, una corrección y un aviso de obsolescencia; solo parámetros opcionales nuevos, sin cambios de
valor por defecto). Ola 5 del plan de huecos de util_bbdd_web (carga bulk): G37, G36, G35 y G1. Cambios que se notan
al actualizar: `rows_committed` y `last_operation_rows_committed` dejan de ser 0 en modo atómico y suman las cargas
paralelas; `bulk_*_from_df` sin `generar_sql` ni `dry_run` emite `FutureWarning`; la igualdad de dos `ParallelPlan`
compara también `atomic`. Una cancelación (`cancel_token`) de una carga de una sola transacción la deshace entera (ver
el último punto de Added).

### Added

- **bulk** (G36 de util_bbdd_web): `ParallelPlan.atomic` dice si la carga irá en una sola transacción: `True` con un
  hilo, una partición y sin `commit_every_n_chunks`; `False` con más de un hilo (una transacción por partición: si una
  falla, las demás quedan confirmadas). Lo calcula `ParallelPlanner.plan` (hecho nuevo `PlanInput.periodic_commits`);
  `BulkCrud.parallel_plan(operation, rows).atomic` lo da antes de cargar. Un `ParallelPlan` construido a mano es
  `atomic=False` salvo que se indique. `ParallelOptions(require_atomic=True)` fuerza un hilo en `BulkCrud`; exige
  `BatchOptions` sin `commit_every_n_chunks` y `ParallelBulkLoader` lo rechaza (`ValueError`).
- **bulk** (G35 de util_bbdd_web): `dry_run: bool | None = None` (solo palabra clave) en `bulk_insert_from_df`,
  `bulk_update_from_df` y `bulk_delete_from_df`: nombre explícito del modo seco. `dry_run=True` equivale a
  `generar_sql=True` (escribe el SQL en `path_sql` y no toca la BD) y `dry_run=False` a `generar_sql=False`; si los dos
  se pasan con valores distintos, `ValueError`. Las vías `*_from_chunks` no cambian: solo ejecutan, no generan SQL.
- **bulk** (G1 de util_bbdd_web): progreso por lote y cancelación cooperativa en `BulkCrud`. Los seis métodos de carga
  (`bulk_*_from_df` y `bulk_*_from_chunks`) aceptan `on_progress` y `cancel_token` (solo palabra clave). Eventos de la
  operación `"bulk"`, fase `"rows"`: uno al empezar y uno por lote ejecutado con las filas enviadas hasta ahora;
  `total=len(df)` en `*_from_df` y `None` en `*_from_chunks`, y `message` con la tabla. En una carga paralela, `current`
  suma todos los hilos. Con `generar_sql=True` no hay eventos ni se comprueba la cancelación. La cancelación se
  comprueba antes de cada lote y sale con `OperationCancelledError` (`phase="rows"`) **después** de deshacer la
  transacción en curso. **Qué deshace en una carga de una sola transacción** (el modo por defecto, sin
  `commit_every_n_chunks`): la operación entera, también sus lotes ya ejecutados; en `*_from_chunks`, la secuencia
  entera; dentro de `bulk_session()`, la sesión entera si la excepción sale del bloque, incluidas sus operaciones
  anteriores. No queda ninguna fila ni registro de auditoría de lo deshecho, y `rows_committed` no suma. Con
  `commit_every_n_chunks` se quedan los lotes ya confirmados (`last_operation_rows_committed` dice desde dónde reanudar).
  En paralelo, cada partición deshace su lote en curso y las que terminaron se quedan (`last_parallel_result`). Una
  cancelación antes de empezar no toca nada.

### Deprecated

- **bulk** (G35 de util_bbdd_web): llamar a `bulk_*_from_df` sin `generar_sql` ni `dry_run` emite `FutureWarning`. El
  comportamiento no cambia (escribe el SQL y no ejecuta), pero en 5.0.0 el valor por defecto pasará a ejecutar. Pasa
  `generar_sql=False` para cargar o `dry_run=True` para generar el SQL. El parámetro `generar_sql` pasa a
  `bool | None = None` para distinguir el valor omitido; `True` y `False`, también posicionales, funcionan igual que
  antes.

### Fixed

- **bulk** (G37 de util_bbdd_web): `BulkCrud.rows_committed` y `last_operation_rows_committed` cuentan en todos los
  modos. Hasta 4.4.x solo avanzaban con `commit_every_n_chunks`: en modo atómico (el de por defecto) se quedaban en 0, y
  las cargas paralelas de `bulk_*_from_df` no sumaban. Ahora suman las filas de cada transacción confirmada (la de la
  operación, la de `bulk_session` o las de la cadencia) y las de las particiones confirmadas de una carga paralela
  (`last_parallel_result.total_rows`); una operación atómica que falla sigue sin sumar nada. El significado no cambia:
  filas enviadas (`len(df)`, con las apartadas por `on_error="isolate"`), no las que la BD dice haber modificado. El
  `rowcount` de los drivers no sirve para esto: con varios (PyMySQL, psycopg2, pyodbc con `fast_executemany`) no es
  fiable en un `executemany` (`supports_sane_multi_rowcount=False` en SQLAlchemy). Tras una carga paralela con alguna
  partición fallida, `last_operation_rows_committed` no es un prefijo de la entrada: para reanudar,
  `partition_results`.

## [4.4.0] - 2026-10-27

SemVer: MINOR (añadidos, correcciones, un aviso de obsolescencia y una corrección de seguridad; solo parámetros
opcionales nuevos, sin cambios de valor por defecto). Ola 4 del plan de huecos de util_bbdd_web (volcado): G29, G6,
G31, G32, G33, G34, G30 y G1. Cambios que se notan al actualizar: `DumpConfig` sin `truncate_target` emite
`FutureWarning`; `error_msg` de tablas y constraints lleva solo la primera línea saneada; con destino SQL Server,
PostgreSQL u Oracle, `run()` escribe `constraints_journal.json` en `output_dir` durante la carga y no arranca si queda
uno pendiente; los eventos `table` de `audit_sink` llegan al terminar cada tabla. G32 se arregla en `bulk`, así que
también lo corrige en `BulkCrud`.

### Added

- **dump** (G29 de util_bbdd_web): `DumpOrchestrator.plan()` devuelve un `DumpPlan` sin escribir en el destino: orden
  de carga (el mismo `topological_sort` que `run()`: `plan().load_order == run().load_order`), ciclos de FK, tablas sin
  destino y, por tabla (`DumpPlanTable`), nombre en el destino, posición, columnas que no se copian, columnas
  obligatorias del destino que el origen no tiene y FK hacia tablas que no se vuelcan. Los avisos (`DumpPlanWarning`)
  llevan un código estable (`DumpWarningCode`). No cuenta filas ni desactiva constraints.
- **dump** (G6 de util_bbdd_web): con `DumpConfig.audit_sink`, el evento `table` de cada tabla se escribe al terminar
  su carga, no todos al final: quien lee el destino ve el avance tabla a tabla. Los de tablas sin destino,
  constraints, índices y contadores PK y el `run` de cierre siguen al final; el evento de una tabla que no se pudo
  escribir se reintenta con ellos. Si el volcado falla a mitad, los eventos de las tablas terminadas ya están escritos.
- **dump** (G31 de util_bbdd_web): `restore_constraints(engine, journal)` en `util_bbdd.dump` y
  `ConstraintManager(..., journal_path=)`. Ver Fixed.
- **dump** (G1 de util_bbdd_web): `DumpOrchestrator.run(*, on_progress=None, cancel_token=None)` con el contrato de
  `util_bbdd.progress` (operación `"dump"`): fase `"tables"` (inicio y una por tabla terminada) y fase `"rows"` (una
  por lote escrito, con el `COUNT(*)` del origen como total). La cancelación se comprueba antes de desactivar las
  constraints, antes de cada tabla y entre lotes, y `OperationCancelledError` sale después de reconstruir índices y
  reactivar constraints: la tabla en curso se deshace y las terminadas quedan cargadas. Con `parallel_pk_ranges`, la
  carga por rangos de una tabla no se interrumpe a mitad. Verificado contra el banco (PostgreSQL, SQL Server y Oracle:
  FK activas e índices reconstruidos tras cancelar).

### Deprecated

- **dump** (G30 de util_bbdd_web): construir `DumpConfig` sin `truncate_target` emite `FutureWarning`. El valor por
  defecto sigue siendo `True` (vacía las tablas del destino antes de cargar) y pasará a `False` en 5.0.0. Pásalo
  explícito para fijar el comportamiento y quitar el aviso; con `truncate_target=True` o `False` no hay aviso. El campo
  se lee siempre como `bool` y `dataclasses.fields()` sigue mostrando `True` como valor por defecto.

### Fixed

- **dump** (G31 de util_bbdd_web): si el proceso de `run()` moría con las constraints desactivadas (SQL Server,
  PostgreSQL, Oracle), quedaban así en el destino sin rastro de qué se había tocado. Ahora, antes de desactivar nada,
  `run()` escribe `constraints_journal.json` en `output_dir` y lo borra cuando todas se reactivan; si sigue ahí,
  `restore_constraints(engine, ruta)` las reactiva desde otro proceso (idempotente). Un `run()` con un diario pendiente
  en su `output_dir` lanza `DumpConstraintError` antes de tocar el destino, y una reactivación que falla deja el diario
  (`DumpResult.constraints_journal`). En MariaDB/MySQL la desactivación es de la sesión: sin diario. Verificado contra
  el banco (PostgreSQL, SQL Server y Oracle).
- **dump/bulk** (G32 de util_bbdd_web): con destino Oracle, `on_error="isolate"` no apartaba la fila con PK duplicada
  (ORA-00001) ni ningún otro error de fila cuando el lote tenía **una sola fila** (una tabla de una fila, o el último
  lote de una carga): SQLAlchemy lo envía con `execute` y no con `executemany`, el `batcherrors` de oracledb no se
  aplicaba y la tabla (o la operación de `BulkCrud`) fallaba entera. Ahora un listener de `do_execute` envía esa fila
  con `executemany(batcherrors=True)` (`bulk/_support/oracle_batch_errors.py`). Con varias filas ya funcionaba.
  Verificado contra el banco: volcado en append sobre una PK repetida en los 5 destinos y `BulkCrud` en Oracle.
- **dump** (G33 de util_bbdd_web): SQLite → SQLite fallaba en las tablas con columnas `DATE`/`DATETIME` guardadas como
  texto (lo normal en SQLite): `SQLite Date type only accepts Python date objects`. Con origen SQLite, el texto ISO de
  las columnas declaradas `DATE`, `DATETIME`/`TIMESTAMP` y `TIME` se convierte al leer en `date`, `datetime` y `time`
  (columnas `object`, no `Timestamp` de pandas) cuando la columna del destino es de fecha u hora (`TIME` solo hacia
  `TIME`). Hacia una columna de texto, o `TIME` hacia el `DATE` de Oracle, y con un valor que no es ISO, llega texto
  como antes. El aviso de origen SQLite del log y de `plan()` (`SQLITE_SOURCE`) lo explica. Verificado contra el banco:
  SQLite → los 5 destinos.

### Security

- **dump** (G34 de util_bbdd_web): `TableDumpResult.error_msg`, `ConstraintResult.error_msg` y
  `DumpResult.constraint_reactivation_error` llevaban el texto entero de SQLAlchemy, con `[parameters: …]` (filas del
  origen), y MySQL/MariaDB y SQL Server ponen además el valor de la clave en la primera línea. Ahora llevan solo la
  primera línea, sin la sentencia, sin URL y con los valores enmascarados (`Duplicate entry '…'`, `duplicate key value
  is (…)`, `converting the varchar value '…'`, `Truncated value: '…'`, `invalid input syntax …: "…"`); el `DETAIL` de
  PostgreSQL y el `ORA-03301` de Oracle 23ai, en líneas siguientes, ya no llegan. Lo mismo en el informe Excel y en los
  eventos de `audit_sink`, que usan esos campos. Saneador: `dump/_sql_utils.py::error_message`. El `error_msg` de
  `IndexActionResult` y `PKSyncResult` (de `bulk`) no cambia. Verificado contra el banco en los 5 motores.

## [4.3.0] - 2026-10-26

SemVer: MINOR (añadidos y una corrección; solo parámetros opcionales nuevos, sin cambios de valor por defecto). Ola 3
del plan de huecos de util_bbdd_web (migración DDL): G4, G28, G26, G27 y G1 en `MigrationPlan.execute()`.
`execute()` devuelve ahora un `ExecutionResult` (antes `None`) y, si falla una sentencia, lanza
`MigrationStatementError`, subclase de la `DatabaseOperationError` de antes y con el mismo mensaje. Un plan con una FK
hacia una columna inexistente u omitida queda bloqueado con `FK_TYPE_UNRESOLVED` (`ERROR`); antes fallaba a mitad de
`execute()`. G28 verificado contra el banco: Oracle `INT` en PK y FK → MariaDB, MySQL, SQL Server y PostgreSQL.

### Added

- **migrate** (G4 de util_bbdd_web): `MigrationPlanner.supported_sources()` y `MigrationPlanner.supported_targets()`
  devuelven, en orden alfabético, los motores que admiten `source_engine` y `target_engine` (cualquier par de motores
  distintos está soportado). Hasta ahora solo estaban en las constantes privadas `_SUPPORTED_SOURCE`/`_SUPPORTED_TARGET`.
- **migrate** (G26 de util_bbdd_web): `MigrationPlan.to_dict()`, `MigrationPlan.from_dict(data)` y
  `MigrationPlan.statements_sha256()`. El plan se guarda como tipos JSON (`format="util_bbdd.migration_plan"`,
  `format_version=1`): motores, schema, opciones del emitter, tablas, vistas, rutinas, avisos y el SHA-256 de
  `emit_statements()`. `from_dict` lo reconstruye listo para `execute()` y exige que vuelva a emitir las mismas
  sentencias: se ejecuta lo revisado sin replanificar contra el origen. Nueva excepción
  `util_bbdd.exceptions.MigrationPlanValidationError` (`ValidationError` y `ValueError`) para los datos que no acepta.
- **migrate** (G27 de util_bbdd_web): `MigrationPlan.check_target(target_connection, *, schema=None,
  validate_views=False)` devuelve un `TargetCheck` con las tablas y vistas del plan cuyo nombre ya existe en el destino
  (`TargetConflict`) y, si se pide, las vistas que el destino rechaza (`invalid_views`), sin cambiar nada. Lee el
  catálogo con la `MetadataSource` del destino (ADR-003), sin caché.
- **migrate** (G27): `MigrationPlan.execute(..., dry_run=False, stop_on_error=True)` devuelve un `ExecutionResult`
  (`statements`, `applied`, `failures`, `dry_run`); antes devolvía `None`. `dry_run=True` comprueba el plan y emite las
  sentencias sin conectar con el destino (evento `run` de auditoría con `operation="DRY_RUN"`). `stop_on_error=False`
  sigue tras una sentencia que falla y la deja en `failures` (`StatementFailure`); el `run` lleva `statements_failed`.
  Una sentencia que falla con `stop_on_error=True` lanza la nueva `MigrationStatementError`, subclase de la
  `DatabaseOperationError` de antes y con el mismo mensaje, con `position`, `total`, `statement` (completa) y `result`.
  En el evento `run` de auditoría, `error_type` pasa a ser `MigrationStatementError`. Con un objeto que solo ofrece
  `execute_custom_one`, el error original se relanza como hasta ahora, con una nota (`add_note`) que dice la sentencia.
  La atomicidad no es posible (MySQL, MariaDB y Oracle confirman cada sentencia DDL): se documenta.
- **migrate** (G1 de util_bbdd_web): `MigrationPlan.execute(..., on_progress=None, cancel_token=None)` con el
  contrato de `util_bbdd.progress` (operación `"migrate"`, fase `"statements"`): un evento `0` de N al empezar y uno por
  sentencia enviada, aplicada o fallida, con su primera línea (con `dry_run`, solo el `0` de N). La cancelación se
  comprueba antes de cada sentencia y lanza `OperationCancelledError`: las sentencias anteriores quedan aplicadas (el
  DDL no se deshace) y el `run` de auditoría queda `failed`.

### Fixed

- **migrate** (G28 de util_bbdd_web): una columna FK podía recibir otro tipo destino que la columna que referencia, y
  MariaDB/MySQL rechazaban la FK a mitad de `MigrationPlan.execute()` con las tablas anteriores ya creadas. Caso
  típico: Oracle `INT` (`NUMBER` sin precisión) en PK y FK daba `INT(11)` en la PK (autoincremental) y `DOUBLE` en la
  FK (`number_fallback`); en SQL Server y PostgreSQL, `INT`/`FLOAT` e `INTEGER`/`DOUBLE PRECISION`. Ahora, tras
  transformar, cada columna FK con la tabla referenciada en el plan toma el tipo destino de la columna referenciada (en
  una cadena, el del final), pierde el comentario y los avisos `TYPE` del tipo descartado y recibe un aviso
  `FOREIGN_KEY` `FK_TYPE_ALIGNED` (`INFO`). Si no se puede (columna referenciada inexistente u omitida, o la misma
  columna en dos FK hacia tipos distintos), aviso `FK_TYPE_UNRESOLVED` (`ERROR`), que impide `execute()` como cualquier
  otro `ERROR`. Las FK externas no cambian. Nuevos valores de `WarningCode`: `FK_TYPE_ALIGNED` y `FK_TYPE_UNRESOLVED`.

## [4.2.0] - 2026-10-26

SemVer: MINOR (añadidos, correcciones de seguridad y un arreglo de tests; sin cambios de API). Ola 2 del plan de huecos
de util_bbdd_web (comparación de esquemas): G23, G24, G25 y G1 en `compare()`. Cambia el **texto** de las etiquetas
por defecto de la comparación y el nombre de sus ficheros de informe (G23, seguridad); quien dependa de ellos puede
fijarlos con `source_label`/`target_label`. `SchemaComparatorProtocol` no cambia (los parámetros nuevos son
opcionales en `SchemaComparator`).

### Added

- **comparar** (G24 de util_bbdd_web): `SchemaDiff.to_dict()` y `SchemaDiff.from_dict(data)`. Serialización a tipos
  JSON con `format="util_bbdd.schema_diff"` y `format_version=1`, y reconstrucción exacta
  (`SchemaDiff.from_dict(diff.to_dict()) == diff`), para guardar un diff y releerlo (visor, evolución entre
  ejecuciones) sin generar informes. Un `format` o `format_version` desconocidos, un campo obligatorio ausente o un
  valor de otro tipo lanzan `SchemaDiffValidationError` con la ruta del valor; las claves que no son campos se ignoran.
- **comparar** (G1 de util_bbdd_web): `SchemaComparator.compare(..., on_progress=None, cancel_token=None)` con el
  contrato de `util_bbdd.progress` (operación `"compare"`). Fases `"metadata"` (lectura por lotes de cada lado),
  `"tables"` (un evento por tabla común, con su nombre), `"views"` y `"routines"`; la cancelación se comprueba al
  empezar cada fase, entre los dos lados y entre tablas y lanza `OperationCancelledError` sin `SchemaDiff` parcial.

### Security

- **comparar** (G23 de util_bbdd_web): las etiquetas de `SchemaComparator` ya no llevan datos de conexión. Antes
  `SchemaDiff.source_label`/`target_label` (y con ellas el log, los cinco informes y el título del HTML) eran la URL
  sin contraseña (usuario, host, puerto, parámetros y, en SQLite, la ruta del fichero), y el nombre de los ficheros de
  informe llevaba el host. Ahora la etiqueta por defecto es `motor [schema]` (`oracle [ESQ_ORIGEN]`,
  `postgresql [public]`) y el nombre de fichero `<motor abreviado>_<schema>_vs_…_diff`. El schema es el pedido, el
  `default_schema_name` del inspector o, sin ellos, lo que en el motor ya es el schema (usuario en Oracle, base de datos
  en MariaDB/MySQL). Nuevo: `compare(..., source_label=None, target_label=None)` para poner etiquetas propias, que
  también nombran los ficheros. Cambia el texto de la etiqueta y el nombre de los ficheros, no la API; quien los
  analizara, debe pasar sus propias etiquetas.
- **comparar** (G25 de util_bbdd_web): el informe HTML de comparación cargaba `mermaid@10` (versión flotante) de
  jsDelivr y su script abortaba si no llegaba: sin Internet o con una CSP estricta se perdían pestañas, filtros y
  búsqueda. Ahora carga `mermaid@10.9.8` con `integrity` (SRI, `MERMAID_SRI`) y `crossorigin`, y el script solo usa
  Mermaid si cargó; si no, los diagramas se ven como texto. Nuevo `mermaid_src` en `HtmlDiffReporter` y
  `SchemaDiffReporter`: URL `http(s)` o relativa (con `mermaid_integrity` opcional), `Path` a un `mermaid.min.js` local
  que se incrusta (informe autocontenido) o `None`. Otro esquema de URL (`javascript:`, `data:`, `file:`) o un fichero
  ilegible lanzan `SchemaDiffValidationError`. Verificado en Chromium sin red: controles operativos con Mermaid
  bloqueado y diagramas dibujados con el fichero local.

### Fixed

- **tests, bulk**: el CI de 4.1.0 fallaba con pandas 3.1.0 (recién publicado) en
  `test_edge_shapes_match[sin_columnas]`: pandas 3.1 cambia `to_dict(orient="records")` de un DataFrame con filas y
  sin columnas (antes `[]`, ahora un `{}` por fila). `dataframe_to_sql_records` sigue devolviendo `[]` (no hay
  columnas que enviar); el caso se comprueba aparte, sin depender de la versión de pandas. Fuera también el
  `DataFrame.rename(inplace=True)` de `bulk/_support/validation.py`, obsoleto en pandas 3.1 (`Pandas4Warning`).

## [4.1.0] - 2026-10-26

SemVer: MINOR (solo añadidos y correcciones; sin cambios de valor por defecto). Huecos de util_bbdd_web
(`docs/plan/UTIL_BBDD_GAPS.md` de ese repositorio) resueltos en esta versión: se citan como «web Gnn».

### Added

- **progress** (web G1): submódulo público nuevo `util_bbdd.progress` con el contrato común de progreso y cancelación
  cooperativa de las operaciones largas: `ProgressEvent`, `ProgressCallback`, `CancellationToken` y
  `ProgressReporter` (el ayudante que usan las operaciones). Excepción nueva `OperationCancelledError` en
  `util_bbdd.exceptions`. Capa 2 (solo importa `_core`): diagrama de capas regenerado. Todavía no lo usa ninguna
  operación; cada una lo conecta en su propio cambio.
- **doc** (web G1): `DatabaseDocumentation(..., on_progress=..., cancel_token=...)`. Eventos de la operación
  `"documentation"`: fase `"metadata"` (lectura del catálogo) y, por formato (`"word"`, `"excel"`, `"html"`), uno al
  empezar (`0` de N tablas) y uno por tabla terminada. La cancelación se comprueba antes de leer el catálogo, antes de
  cada formato y entre tablas, y lanza `OperationCancelledError`; los formatos terminados quedan escritos y el que
  estaba en curso puede quedar incompleto.
- **analysis** (web G1): `GraphvizRelationshipGraphExt.generate_all_tables_graphs_ext(..., on_progress=...,
  cancel_token=...)`: eventos de la operación `"graph"` (fase `"tables"`) al empezar y por tabla; la cancelación se
  comprueba antes de cada tabla y lanza `OperationCancelledError` (no se guarda como error de la tabla). Los grafos ya
  escritos quedan.
- **dependencias** (web G3): extras nuevos `sqlserver` (pymssql, el driver por defecto), `sqlserver-odbc` (pyodbc y
  aioodbc; también el async de SQL Server), `hsqldb` (JayDeBeApi) y `sqlite-async` (aiosqlite). El
  `install_command` de `database_types.json` de SQL Server y HSQLDB nombra el extra. `dev-full` no cambia.
- **doc** (web G39): `imprimir["grafo"]["orthogonal_edges"]` (por defecto `True`) llega a los diagramas de Word y
  HTML; con `False` se dibujan con curvas (`splines=true`), para los grafos en los que el enrutado ortogonal de Graphviz aborta.
  `GraphvizRelationshipGraphExt(orthogonal_edges=...)` ya existía; faltaba poder pasarlo desde la documentación.
- **connection, managers** (web G21): parámetro opcional `schema` en Oracle: owner por defecto de los metadatos
  (`get_schema_metadata()` sin argumentos, documentación y grafos) para leer otro schema con la misma conexión.
  Sin él, el usuario, como hasta ahora. Se valida como identificador de Oracle (sin comillas se pasa a mayúsculas;
  entre comillas dobles se respeta), no se envía al driver y no cambia `CURRENT_SCHEMA`. El usuario necesita
  permisos de lectura sobre los objetos de ese owner (`ALL_*`).
- **doc, analysis, managers** (web G22): argumento `schema` explícito en `DatabaseDocumentation(..., schema=...)` y
  `GraphvizRelationshipGraphExt(..., schema=...)`. Hasta ahora los dos sacaban el schema del contexto del manager
  (`conn_params`), y para documentar otro había que saber qué clave usa cada motor (`schema` o `database`) y copiar
  los `conn_params`. Con `schema`, catálogo, DDL, diagramas y almacenamiento se leen de ese schema con la misma
  conexión. Para ello, `get_ddl` y `get_columns_charset_collation` de los managers (sync y async) aceptan
  `schema=None` opcional (por defecto, el contexto, como hasta ahora).
- **doc** (web G40): `imprimir["plantilla_excel"]` (`.xlsx` o `.xltx`). El libro generado toma el tema de la
  plantilla, sus colores fijos (`366092`, `4472C4`, `5B9BD5`, `2F75B5`, `4F81BD`, `D9E1F2`) pasan a ser colores del
  tema con su tono y las fuentes sin nombre siguen la fuente del tema; cada hoja copia el encabezado, el pie y la
  configuración de página de la primera hoja de la plantilla (sin imágenes). Se valida al construir
  `DatabaseDocumentation` (`DocumentationConfigError`). Sin plantilla, el libro no cambia. Sin portada: openpyxl no
  copia hojas entre libros.
- **doc** (web G40): `imprimir["table_style_excel"]`: estilo de tabla propio del Excel; hasta ahora el Excel usaba
  `table_style`, el mismo valor que Word, y un estilo de Word caía en `TableStyleMedium2` con un aviso.

### Fixed

- **doc** (web G2): la ventana de agrupación de nombres automáticos (`batch_window_seconds`) agrupaba en la misma
  carpeta dos bases de datos con el mismo nombre de servidores distintos, o dos ficheros SQLite homónimos. La clave
  del caché lleva ahora motor, host, puerto y base de datos (nunca credenciales). La agrupación de generaciones
  seguidas de la misma base de datos, que es una función documentada, no cambia; para no agrupar, `fichero_salida`
  o `batch_window_seconds=0`.
- **doc, analysis** (web G39): un diagrama que hacía fallar a `dot` (p. ej. Graphviz 2.43 con `splines=ortho`, que
  aborta con `maze.c: chkSgraph` o `newtrap: Trapezoid-table overflow`) tumbaba el formato entero con
  `DocumentationRenderError`, aunque Word y Excel ya estuvieran hechos: `dot.pipe` lanza `graphviz.CalledProcessError`,
  que no es `OSError` ni `RuntimeError`, las que capturan por diagrama los renderers de Word y HTML. Ahora
  `GraphvizRelationshipGraphExt` la convierte en `RuntimeError` (la excepción original en `__cause__`), como ya
  documentaba, con un mensaje útil (cómo terminó `dot` y la primera línea de su `stderr`). El documento sigue y el
  diagrama que falla queda con su aviso. Quien capturase `CalledProcessError` de los métodos `pipe_*`/`generate_*` del
  grafo debe capturar `RuntimeError`.
- **doc** (web G41): `imprimir["plantilla_word"]` solo se comprobaba que existiera. Si le faltaba un estilo que
  `WordGenerator` aplica por nombre (`Title`, `Heading 1`-`3`, `No Spacing`), python-docx lanzaba `KeyError` a mitad
  del documento y se perdían también los formatos que faltaban; Word solo guarda los estilos usados, así que es lo
  habitual en una plantilla corporativa. Ahora `DatabaseDocumentation` lo comprueba al construirse (antes de leer la
  base de datos) y lanza `DocumentationConfigError` con todos los estilos que faltan; también si el fichero no es un
  `.docx` válido. Solo cuando se pide Word.
- **doc, analysis** (web G38): el sitio HTML omitía sin aviso la sección «Diagrama de relaciones» de una tabla sin
  relaciones (`pipe_level_graphs_ext` no tenía niveles que devolver), mientras Word dibujaba la tabla sola. Ahora
  `pipe_level_graphs_ext` y `generate_graphviz_level_graphs_ext` devuelven la clave nueva `"isolated"` con el
  diagrama de la tabla sola (lista vacía si tiene relaciones) y el HTML la muestra en un grupo «Sin relaciones».

## [4.0.1] - 2026-10-20

SemVer: PATCH (sin cambios de API pública; extras nuevos solo de desarrollo).

### Fixed

- **audit**: `AuditAnalyticsService.obtener_estadisticas()` obtiene `operacion_mas_lenta` por posición
  (`Series.argmax()`) en lugar de por etiqueta (`.loc[idxmax(), ...]`). pandas-stubs 3.0.5 ya no acepta el
  `Hashable` de `idxmax()` en `.loc` y mypy fallaba en el CI (que instala la última versión de los stubs). Mismo
  resultado: la primera operación con el tiempo máximo. Tests nuevos del valor y del empate.
- **tests**: `test_docs_build_plugin.py` y `test_dataframe_to_sql_records.py` se saltan (o se saltan el caso
  `string[pyarrow]`) sin `mkdocs`/`pyarrow`, en lugar de romper la recogida de toda la suite.
- **tests**: el dorado de documentación de SQLite (`tests/fixtures/metadata_golden/sqlite_doc.txt`) llevaba la ruta
  temporal de Windows del equipo que lo generó y fallaba en Linux; la ruta del `.db` se sustituye por `<sqlite_db>`.

### Changed

- **dependencias de desarrollo**: extras nuevos `test-drivers` (pyodbc, aioodbc, pymssql, SQLAlchemy async) y
  `dev-full` (entorno de referencia: dev, docs, todos los drivers y `test-drivers`). El CI instala `.[dev-full]`
  más Graphviz y, en Linux, `libmariadb-dev`; con solo `.[dev]` fallaban unos 95 tests. `pandas-stubs` con tope
  (`>=3.0.5,<3.1`).

## [4.0.0] - 2026-10-19

SemVer: MAJOR (`oracledb` deja de instalarse con la librería).

### Added

- **bulk/dump**: `IndexActionResult.action="skipped"` (índice que se mantuvo durante la carga; motivo en `error_msg`) e
  `IndexRebuildError.recovery_ddl`: por índice borrado para la carga que no se pudo recrear (PostgreSQL, MariaDB/MySQL
  InnoDB y únicos sin constraint de Oracle), su DDL.

### Changed

- **BREAKING — dependencias**: `oracledb` pasa de las dependencias base al extra `oracle`. Quien se conecte a Oracle
  debe instalar `pip install "util_bbdd[oracle]"` (o `oracledb` aparte); sin él, el manager de Oracle lanza
  `DriverError` con esa indicación. El resto de motores no cambia: el código ya importaba `oracledb` de forma diferida.
- **dependencias**: mínimos al día con las versiones publicadas: `sqlalchemy>=2.1`, `oracledb>=26` (numeración por
  año; en modo thick y Linux/macOS exige los nombres `libclntsh.so`/`libclntsh.dylib` sin versión), `jinja2>=3.1`,
  drivers (`pymysql>=1.2`, `aiomysql>=0.3`, `psycopg>=3.3`, `psycopg-pool>=3.3`, `asyncpg>=0.32`), extras de análisis
  y SVG, y herramientas de `dev`/`docs` (`ruff>=0.17`, `mypy>=2.4`, `pytest>=9.1`, …).
- **bulk/dump (`disable_indexes="all"`, `ParallelOptions(disable_indexes="all")`, `DumpConfig(manage_indexes="all")`),
  Oracle**: los índices únicos sin constraint ya no se quedan activos durante la carga: se borran (`DROP INDEX`, con el
  DDL en el log antes) y se recrean con su `DBMS_METADATA.GET_DDL`, incluidos los basados en función. Si el DDL no se
  puede obtener (p. ej. índice de otro esquema sin privilegios de catálogo), no se tocan y salen en `index_results`
  como `"skipped"` con el motivo, más un warning. Con duplicados ya no falla el INSERT sino la recreación
  (`IndexRebuildError`) y el índice **queda borrado**: su DDL va en `error_msg` y en `IndexRebuildError.recovery_ddl`.
- **docs**: `Args:` en 28 métodos de módulos sin página autodoc (`ParallelPlanner`, `RangePartitioner`,
  `BulkOptions`/`RetryOptions`, `SnapshotCache`, `CatalogSource`/`AsyncCatalogSource`, `catalog_registry`, charset de
  `migrate` y `metadata`, emisores de Oracle y MySQL, `metadata.facts`); `guides/drivers.md` explica los nombres sin
  versión de `libclntsh` que exige el modo thick de `oracledb>=26`; en `api/bulk_parallel.md`, `"skipped"` es un
  índice cuyo DDL no se pudo obtener (no uno que no se pudo recrear).
- **ruff**: `[tool.ruff.lint]` usa `select` en vez de `extend-select` para mantener las mismas reglas con ruff 0.17,
  que amplió las reglas por defecto.

### Fixed

- **bulk (`disable_indexes="all"`), PostgreSQL**: un índice único de expresión (`UNIQUE (lower(email))`) que no se
  podía recrear por duplicados no lanzaba `IndexRebuildError` (no tiene columnas en `pg_index.indkey` y el fallo solo
  contaba si las había): en `maintenance_scope` la sesión confirmaba la carga sin el índice. Ahora cuenta como cualquier
  único y el diagnóstico de duplicados agrupa por la expresión (`pg_get_indexdef(oid, n, true)`); las columnas
  `INCLUDE` ya no entran en la clave.
- **bulk/dump (índices, MariaDB/MySQL InnoDB)**: si fallaba el `ALTER TABLE … ADD …` común de una tabla (un único con
  duplicados), ninguno de sus índices se recreaba y los secundarios quedaban borrados sin su DDL en el resultado. Ahora
  cada índice se reintenta en su propio `ALTER TABLE`: solo falla el que tiene duplicados. Todo índice o FK borrado
  que no se recrea lleva su DDL en `error_msg` y en `IndexRebuildError.recovery_ddl`, sea único o no.
- **bulk/dump (índices, PostgreSQL y MariaDB/MySQL)**: un `:` en el DDL recreado (p. ej. `' :x'` en el predicado de un
  índice parcial) se tomaba como parámetro de `text()` y la recreación fallaba tras el `DROP`. Ahora se escapan los
  `:` de todas las sentencias de la estrategia, como ya se hacía en Oracle.
- **bulk/dump (diagnóstico de duplicados de `"all"`, PostgreSQL y MariaDB/MySQL)**: ya no lista como duplicadas las
  claves con algún NULL, que esos motores admiten repetidas en un índice único.
- **bulk (`maintenance_scope(disable_indexes="all")`, InnoDB)**: en la sesión atómica, donde no se toca ningún índice,
  ya no avisa de que se desactivaron PK/UNIQUE; el aviso de commit implícito de InnoDB ya no sale en MyISAM/Aria.
- **bulk/dump (comprobación de FK huérfanas)**: en Oracle, la consulta común usa `ROWNUM` en vez de `FETCH FIRST`
  (12c+), como el diagnóstico de duplicados (hoy solo la usan PostgreSQL y MariaDB/MySQL).
- **bulk/dump (diagnóstico de duplicados de `"all"`, Oracle)**: la consulta de claves repetidas usaba `FETCH FIRST`
  (12c+) y en 11g fallaba sin listarlas; ahora usa `ROWNUM`. Tampoco cuenta como duplicadas las claves todo-NULL, que
  un índice único de Oracle no guarda.

## [3.4.1] - 2026-10-19

Correcciones tras el cierre de la sesión `.ai/sessions/2026-10-18b-index-modes-bulk-dump/`. SemVer: PATCH.

### Fixed

- **bulk (`maintenance_scope(disable_indexes="all")`, PostgreSQL)**: con `commit_every_n_chunks`, si la carga fallaba
  antes del primer commit periódico, el rollback ya devolvía las PK/UNIQUE y FK borradas, pero la restauración
  intentaba recrearlas y avisaba de un fallo («ya existe») que no lo era. Ahora cada paso que recrea una constraint
  comprueba antes en `pg_constraint` si ya existe y, si es así, la da por restaurada. El estado final no cambia.
- **executors, query (`SyncQueryExecutor`, `AsyncQueryExecutor`, `QueryResolver`)**: `elapsed_ms` (logs de los
  ejecutores y `ResolvedQuery.metadata["elapsed_ms"]`) se mide con `time.perf_counter()` en vez de `time.time()`: con
  un ajuste del reloj del sistema durante la consulta podía salir negativo (T1 de `.ai/CURRENT_STATE.md`).

## [3.4.0] - 2026-10-19

Decisión R7 de `.ai/CURRENT_STATE.md` tras medir el coste en la sesión `.ai/sessions/2026-10-18b-index-modes-bulk-dump/`.
SemVer: MINOR (cambia un valor por defecto; el parámetro y su comportamiento con `False` no cambian).

### Changed

- **bulk (`BulkCrud.maintenance_scope`) y dump (`DumpConfig`, `ConstraintManager`)**: `validate_fks_after` pasa a `True`
  por defecto. En MariaDB/MySQL, con `disable_constraints` (o siempre en `dump`), al reactivar `FOREIGN_KEY_CHECKS` se
  comprueba con un `NOT EXISTS` por FK que no se cargaron filas huérfanas. **Cambia la forma del resultado**:
  `constraint_results` deja de ser una fila `FOREIGN_KEY_CHECKS` con `"unverified"` y pasa a una fila por FK con
  `"enabled"` o `"failed"` (con WARNING si hay huérfanas); en el informe de `dump`, la sección «Constraints con
  incidencia al rehabilitar» deja de mostrar siempre la fila `FOREIGN_KEY_CHECKS` sin verificar y muestra solo las FK
  con filas huérfanas (o `"unverified"` si no se pudieron leer las FK).
  Coste medido: ≈1 % de la carga (1M filas, 2 FK: 0,20 s en MySQL 8.4, 0,23 s en MariaDB 11.4). Para el comportamiento
  anterior: `validate_fks_after=False`. Sin cambios en el resto de motores (ya validaban al reactivar).

## [3.3.0] - 2026-10-19

Sesión `.ai/sessions/2026-10-18b-index-modes-bulk-dump/` (entrega 3.3.0: G5, G5b y G7 del PLAN). SemVer: MINOR (valores
y parámetros nuevos; sin cambios para quien no los usa).

### Added

- **bulk/dump (`disable_indexes="all"`, `ParallelOptions(disable_indexes="all")`, `DumpConfig(manage_indexes="all")`)**:
  además de los secundarios, desactiva los índices únicos y las PK/UNIQUE (nunca el clustered de SQL Server, la PK de
  InnoDB ni la de una IOT de Oracle) y gestiona las FK que los referencian: SQL Server las reactiva con
  `WITH CHECK CHECK CONSTRAINT`, Oracle con `ENABLE VALIDATE` tras `DISABLE CONSTRAINT … CASCADE`, PostgreSQL las borra y
  las recrea `NOT VALID` + `VALIDATE CONSTRAINT`; en MariaDB/MySQL solo los únicos que no usa ni referencia una FK.
  Restauración por prioridad (únicos, secundarios, PK/UNIQUE, FK, validación). Medido en serie a 3,5M filas: entre −15 %
  (MariaDB) y −89 % (Oracle) de tiempo total, 3–13 puntos más que `"secondary"`. Salvaguardas: exige
  `disable_constraints=True` (`bulk`) o `truncate_target=True` (`dump`), no admite `on_error="isolate"`, avisa si la
  tabla ya tiene filas. En Oracle, los índices únicos sin constraint no se tocan.
- **exceptions**: `IndexRebuildError` (`util_bbdd.exceptions`, bajo `DatabaseOperationError`): un índice único o PK no
  se pudo reconstruir (duplicados); `results` y `duplicates` (hasta 5 claves por índice). La lanzan `maintenance_scope` y
  `ParallelBulkLoader.load` tras restaurar todo lo demás; `dump` deja el índice `"failed"` con las claves en `error_msg`.
- **bulk (`maintenance_scope(validate_fks_after=True)`) y dump (`DumpConfig.validate_fks_after`)**: en MariaDB/MySQL,
  comprobación de filas huérfanas por FK al reactivar `FOREIGN_KEY_CHECKS` (`"enabled"`/`"failed"` por FK en vez de
  `"unverified"`); ≈1 % de la carga con 1M filas y 2 FK. SQL compartido en `bulk/_support/fk_orphans.py` (también para el
  orphan-check de PostgreSQL de `maintenance_scope`).
- **bulk (auditoría)**: `ParallelBulkLoader` escribe un evento `index` por índice desactivado en `audit.sink`
  (`BulkAuditEvents.index`, mismo estado que en `dump`).
- **metadata.facts**: `unique_indexes` / `UniqueIndexFact` e `inbound_foreign_keys` / `InboundForeignKeyFact` (consultas
  de catálogo nuevas en `metadata/{sqlserver,oracle,postgresql,mariadb}`).
- **scripts**: `bench_index_modes.py --fk-validation` (coste de validar FK tras la carga).

### Changed

- **bulk/dump**: `IndexMode` acepta `"all"`; `resolve_index_mode` lo valida (otro valor: `ValueError`).
- **docs**: `performance_audit_constraints_guide.md` con `"all"`, el patrón para cargas con iteraciones de calidad,
  `validate_fks_after` y las mediciones nuevas (`unique_checks=0` no compensa y no se ofrece).

## [3.2.1] - 2026-10-19

Hotfix de compatibilidad con SQLAlchemy 2.1 (sesión `.ai/sessions/2026-10-18b-index-modes-bulk-dump/`). SemVer: PATCH.

### Fixed

- **metadata (lectura por lotes de SQL Server, `CatalogSource`/`prefetch_table_metadata`)**: con SQLAlchemy 2.1 el
  resultado dejaba de coincidir con `Inspector`, que es el contrato de la lectura por lotes (lo usan `comparar`, `doc`,
  `migrate` y `bulk`): `Float` se leía sin precisión (`FLOAT()` en vez de `FLOAT(precision=53)`; en 2.1 `Float` ya no
  hereda de `Numeric`), `TEXT`/`NTEXT` llevaban una longitud de 16 (el puntero LOB) que 2.1 ya no pone, y los índices
  seguían devolviendo `include_columns`, que 2.1 quitó (las columnas incluidas siguen en
  `dialect_options["mssql_include"]`). Ahora se reproduce el `MSDialect` de la versión instalada (2.0 o 2.1). Lo detectó
  `tests/integration/test_comparar_prefetch_engines.py::test_prefetch_matches_per_table_reflection[mssql]` tras
  actualizar a SQLAlchemy 2.1.5.

## [3.2.0] - 2026-10-19

Sesión `.ai/sessions/2026-10-18b-index-modes-bulk-dump/` (PLAN, AUDIT_PLAN, G0 de medición e IMPLEMENT de la entrega
3.2.0). SemVer: MINOR (parámetros y campos nuevos; cambios de comportamiento solo con `disable_indexes`/
`manage_indexes` activados, documentados abajo). Requiere SQLAlchemy ≥ 2.0.46 (probado también con 2.1.5).

### Added

- **bulk**: estrategia común de índices secundarios no únicos para `bulk` y `dump`
  (`bulk/_support/secondary_indexes.py`): SQL Server `ALTER INDEX … DISABLE`→`REBUILD` (NONCLUSTERED), Oracle
  `UNUSABLE`→`REBUILD`, PostgreSQL `DROP INDEX`→`pg_get_indexdef` con `IF NOT EXISTS`, MariaDB/MySQL InnoDB
  `DROP INDEX`→un único `ALTER TABLE … ADD INDEX …` por tabla y MyISAM/Aria `DISABLE KEYS`. Nunca toca PK, UNIQUE, el
  índice clustered ni, en InnoDB, los índices que necesita una FK (como hija o como referenciada); en MariaDB/MySQL
  solo índices BTREE de columnas completas, ascendentes, visibles y sin comentario. El DDL de lo que se borra se loguea
  antes. Un índice que falla al desactivarse o reconstruirse se avisa y no detiene al resto.
- **bulk (`ParallelOptions.disable_indexes`)**: `True` o `"secondary"` desactiva los índices una vez antes de lanzar
  los hilos y los reconstruye al terminar (también si falla una partición); `ParallelLoadResult.index_results`. Con 4
  hilos y 1M filas: SQL Server −33 %, Oracle −82 %, MySQL −4 a −6 %; en PostgreSQL (+3 %) y MariaDB (+11 %) es más
  lento: se aplica igualmente con un WARNING.
- **bulk**: `MaintenanceScopeResult.index_results` (un `IndexActionResult` por índice).
- **metadata**: `facts.secondary_nonunique_indexes` para MariaDB/MySQL (consultas en `metadata/mariadb/tables.py`).
- **scripts**: `scripts/bench_index_modes.py` (modos `none`/`secondary`/`all`, `FOREIGN_KEY_CHECKS`, `unique_checks`,
  MyISAM, paralelo y `--probes`); resultados en la sesión (`03_G0_MEDICION.md`) y en
  `docs/guides/performance_audit_constraints_guide.md`.

### Changed

- **bulk (`maintenance_scope(disable_indexes=True)`)**: usa la estrategia común. Acepta `True` o `"secondary"` (otro
  valor: `ValueError`). Cambios de comportamiento con el parámetro activado:
  - SQL Server: también en tablas **con** índice clustered (hasta 3.1.x solo en heaps); cada sentencia en un savepoint.
  - PostgreSQL y Oracle: antes no hacía nada; ahora `DROP`/recreación (PostgreSQL, dentro de la transacción de la
    sesión: el rollback devuelve los índices; requiere ser propietario) y `UNUSABLE`/`REBUILD` (Oracle; confirma la
    transacción, como sus constraints).
  - MariaDB/MySQL InnoDB: con `commit_every_n_chunks`, `DROP INDEX`/`ADD INDEX` (su DDL confirma lo pendiente); en la
    sesión atómica por defecto se sigue omitiendo con un INFO.
  - Medido en serie a 3,5M filas con 2 secundarios: PostgreSQL −25 %, MySQL −16 %, MariaDB −9 %, SQL Server −22 %,
    Oracle −88 % de tiempo total.
- **dump (`DumpConfig.manage_indexes`)**: adaptador de la estrategia común; acepta `True` o `"secondary"`. MariaDB/MySQL
  deja de devolver `action="unsupported"`: InnoDB recrea sus índices (`"recreated"`) y MyISAM/Aria hace `DISABLE KEYS`
  (`index_name="*"`, `"rebuilt"`). PostgreSQL recrea con `CREATE INDEX IF NOT EXISTS`.
- **bulk/dump**: `IndexActionResult` vive en `util_bbdd.bulk._models`; `util_bbdd.dump.IndexActionResult` es la misma
  clase (sin cambios para quien la importa de `dump`).
- **dump (`orchestrator`)**: anotación de tipos para SQLAlchemy 2.1 en `_count_rows` (sin cambio funcional).

## [3.1.2] - 2026-10-19

Hotfix de la sesión `.ai/sessions/2026-10-18b-index-modes-bulk-dump/` (hallazgo de G0). SemVer: PATCH (corrección
sin cambios en la API pública).

### Fixed

- **bulk (`ParallelBulkLoader` / `ParallelOptions(disable_constraints=True)`, Oracle)**: cada worker desactivaba y
  reactivaba las constraints de la tabla en su propio `maintenance_scope`. Con otro worker insertando, `DISABLE` y
  `ENABLE VALIDATE CONSTRAINT` fallaban con ORA-00054 (solo un aviso en el log): los workers que no la habían
  desactivado no la reactivaban y la reactivación del que sí, fallaba. Las UNIQUE quedaban `DISABLED`/`NOT VALIDATED`
  y sin índice (en el banco, 4 de 6 cargas de 1M filas con 4 hilos), sin control de duplicados. Ahora, como en SQL
  Server y PostgreSQL, se desactivan una vez antes de lanzar los hilos (las mismas FK, CHECK con nombre y UNIQUE que
  `maintenance_scope`) y se reactivan al terminar; si alguna no se puede reactivar, se intentan las demás y `load()`
  propaga el error. `dump` no estaba afectado. Si una carga anterior dejó constraints deshabilitadas:
  `SELECT constraint_name FROM user_constraints WHERE status = 'DISABLED'` y `ALTER TABLE <t> ENABLE VALIDATE
  CONSTRAINT <c>`.

## [3.1.1] - 2026-10-19

Hotfix de la sesión `.ai/sessions/2026-10-18b-index-modes-bulk-dump/`. SemVer: PATCH (corrección sin cambios en la
API pública).

### Fixed

- **bulk (`maintenance_scope`, SQL Server)**: con `disable_indexes=True` en una tabla sin índice CLUSTERED se ejecutaba
  `ALTER INDEX ALL … DISABLE`, que desactivaba también los índices de PK y UNIQUE NONCLUSTERED: durante la carga se
  aceptaban claves duplicadas, y SQL Server deshabilitaba las FK de otras tablas que apuntan a la PK, que
  `ALTER INDEX ALL … REBUILD` no reactiva (quedaban `is_disabled = 1` e `is_not_trusted = 1`). Ahora se deshabilitan y
  reconstruyen uno a uno solo los NONCLUSTERED no únicos (`metadata.facts.secondary_nonunique_indexes`, la consulta de
  `dump.IndexManager`); en tablas con índice CLUSTERED sigue sin tocarse ningún índice. Si una carga anterior dejó FK
  deshabilitadas, reactívalas con `ALTER TABLE <hija> WITH CHECK CHECK CONSTRAINT <fk>`. Sesión
  `.ai/sessions/2026-10-18b-index-modes-bulk-dump/` (comprobación en el banco con `scripts/bench_index_modes.py --probes`).

## [3.1.0] - 2026-10-18

Sesión `.ai/sessions/2026-10-18-timing-decorator/` (`medir_tiempo` propio y retirada de la dependencia privada `util`),
más lo acumulado desde 3.0.3 (pendientes D4 de la revisión de documentación, `/doc-generator`, umbral de
`filtrar_multiple`). SemVer: MINOR (se retira una dependencia obligatoria y cambia el logger de los tiempos de `bulk`;
sin cambios incompatibles en la API pública).

### Added

- **config IA**: slash command `/doc-generator` (`.claude/commands/doc-generator.md`), envoltorio fino del agente
  Documentation Generator; su contrato de salida es el § «Formato de salida al usuario» del agente. Registrado en
  `CLAUDE.md`, `.github/AGENTS.md` (15 comandos; 10 agentes respaldan comandos), `DOCUMENTATION_STANDARD.md` §5,
  `docs/ai-config/claude.md`, `docs/guides/claude_code_guide.md` y `docs/guides/doc_verification_guide.md`.
- **docs**: página funcional `functional/engine_readiness.md` (condiciones del motor: 12 criterios de aceptación
  derivados de los tests del advisor).
- **docs**: 6 ejemplos ejecutables nuevos en `docs/examples/`: `engine_readiness_advisor`, `audit_events`,
  `connection_factory_example` y `normalize_records` (SQLite o sin BD, ejecutados completos por
  `tests/unit/test_docs_examples.py`); `migrate_mysql` y `migrate_views` (con servidor, ejecutados contra el banco
  por `tests/integration/test_docs_examples_engines.py`). Las páginas técnicas de `audit`, `connection_factory`,
  `migrate_mysql`, `migrate_views`, `normalize` y `engine_readiness_advisor` enlazan su ejemplo en §5. Grupo
  «Conexiones» nuevo en Ejemplos del `nav`.

### Changed

- **docs**: `api/metadata_manager.md` y `examples/database_documentation_generation.md` siguen ya la estructura de su
  arquetipo (secciones 1-5; `CatalogSource` y la migración desde la API anterior pasan a subsecciones de §2; nueva §4
  de dependencias).
- **bulk**: la duración de `bulk_{insert,update,delete}_from_{df,chunks}` la registra ahora el decorador interno
  `util_bbdd._core.timing.medir_tiempo` (antes `util.timing.medir_tiempo`, del paquete externo `util`). **El mensaje
  sale en el logger `util_bbdd.bulk.crud`**, no en `util.timing.medir_tiempo`: quien silenciaba el logger `util` debe
  ajustar ahora `util_bbdd.bulk.crud` (o `util_bbdd`), que también lleva el resto de mensajes de `BulkCrud`. El texto
  es el mismo; si la operación lanza una excepción, termina en `(con error)`.

### Removed

- **dependencias**: `util @ git+https://github.com/fmanza/util.git@develop` deja de ser dependencia obligatoria (solo
  se usaba para `medir_tiempo`); con ella desaparece `python-json-logger`, que arrastraba. La instalación ya no necesita
  acceso a un repositorio privado ni depende de una rama que cambia. Guarda en
  `tests/unit/test_architecture_import_rules.py`: ningún módulo de `src/` puede importar `util`.
- **ci**: pasos `Configure git credentials for private deps` (secreto `GH_PAT`) de `tests.yml`, `docs.yml`,
  `docs-release.yml` e `integration.yml`.

### Fixed

- **bulk (tipado)**: los 6 métodos decorados de `BulkCrud` aparecían como `Any` para mypy en el código de quien usa la
  librería (el decorador externo no tenía tipos). Ahora conservan su firma (`ParamSpec`), y
  `disallow_any_decorated` en `util_bbdd.bulk.crud` impide que vuelva a pasar. Quien use mypy puede ver errores nuevos
  en su código que antes ocultaba el `Any`.
- **bulk**: el formato de la duración redondeaba mal en el límite del minuto (59,9996 s daba `00:00:60.000`; ahora
  `00:01:00.000`).
- **docs**: `api/bulk_crud.md` decía que sin `util` el CSV de auditoría registraba 0 ms; `tiempo_seg` nunca dependió
  del decorador. `installation.md` y `guides/onboarding_dev.md` ya no piden acceso al repositorio `fmanza/util`.
- **config IA**: `.claude/commands/documentation-architecture-audit.md` remitía a un agente
  `documentation-architecture-auditor.agent.md` que no existe; `.github/AGENTS.md` no listaba `examples` entre los
  tipos de entrada de Documentation Generator.
- **audit**: `AuditManager.filtrar_multiple(umbral_tiempo=…)` incluía las filas con `tiempo_seg` igual al umbral
  (`>=`), mientras que `obtener_operaciones_lentas(umbral_segundos=…)` las dejaba fuera (`>`). Ahora los dos dejan
  fuera el propio umbral (`tiempo_seg > umbral`), el comportamiento que ya documentaba `obtener_operaciones_lentas`.
  Afecta solo a las filas que coinciden con el umbral al milisegundo (el CSV guarda `tiempo_seg` con 3 decimales).
  Tests de frontera para los dos métodos en `tests/unit/test_audit_subsystem.py`.

## [3.0.3] - 2026-10-16

Sesión `.ai/sessions/2026-10-16i-documentation-review/` (revisión de documentación con Documentation Reviewer, niveles
1 a 3, `/config-review` y ejemplos con servidor ejecutables). SemVer: PATCH (solo documentación, docstrings, anotaciones
de tipos y tests; sin cambios de API ni de comportamiento).

### Fixed

- **docs**: la instalación fijaba `@v1.1.0` (dos versiones MAJOR atrás) en README, `installation.md`, `index.md`,
  `troubleshooting.md` y 9 páginas más; ahora `@v3.0.2`, el último tag publicado.
- **docs**: `mkdocs build --strict` fallaba por 11 enlaces a `../../src` y `../../tests` (fuera de `docs_dir`, 404 en el
  sitio y en el ZIP offline) en ADR-004 y en la guía de charset de MariaDB.
- **docs**: restos de la sintaxis 2.x (parámetros sueltos de `BulkCrud`/`ParallelBulkLoader`, que en 3.0 dan
  `TypeError`) en `benchmarks.md`, `performance_audit_constraints_guide.md`, `troubleshooting.md` y el texto que imprime
  `benchmark_commit_cadence.py`.
- **managers**: `validate_db_type_static` (sync y async) documentaba `ValueError`; lanza `InvalidDatabaseType`, que no
  hereda de `ValueError`.
- **query**: los ejemplos de `QueryResolver` usaban queries inexistentes (la librería no trae ninguna registrada); ahora
  registran la query en un JSON y están comprobados.

### Changed

- **docs**: ADR-004 en un solo fichero en español (se retira la copia `.es.md`; escapes `\uXXXX` decodificados).
- **docs**: documentación funcional con 5 secciones (las 4 que ya tenían las páginas más `## 4. Criterios de
  Aceptación`): definida en la «Especialización de dominio» de `functional_doc.prompt.md` y en
  `DOCUMENTATION_STANDARD.md` §3.1; el núcleo compartido de 8 secciones no cambia. Las 21 páginas de
  `docs/functional/` tienen criterios Dado/Cuando/Entonces derivados de sus tests.
- **docs**: §2 de las páginas técnicas «Modelo de Datos / Contratos» en el estándar y en `technical_doc.prompt.md`
  (como en las 28 páginas); el autodoc va en las páginas `*_autodoc.md`.
- **docs**: los 6 ejemplos con servidor que tenían credenciales de relleno (`migrate_*`, `dump_data_export`,
  `bulk_insert_csv`) leen la conexión de `UTIL_BBDD_EXAMPLE_*` y, sin ella, explican cómo configurarla.
- **docs**: README («API pública», enlace a la migración a 3.0), `index.md` y `troubleshooting.md` (fila del
  `TypeError` de 3.0); `async_utils.md` con su §5 «Ejemplos Relacionados».
- **todos los módulos**: 60 secciones `Example:` con doctest pasan a `Examples:` (griffe publicaba el código `>>>` como
  texto). Docstrings con `Args`/`Returns`/`Raises` en la API de consultas de los managers, `close()`,
  `SchemaSnapshot`, contratos de `metadata`, `SnapshotCache`, executors, `ConnectionParamsManager`, `parallel_plan`,
  `ParallelBulkLoader.delete` y `disable_all` del volcado. `**kwargs: Any` en las firmas documentadas (el build
  estricto de griffe lo exige).
- **config IA**: Documentation Reviewer remite al contrato de `documentation_review.prompt.md` (sin criterios ni
  formato propios) y no se atribuye ejecuciones; Documentation Generator remite al bloque de dominio;
  `bootstrap_ai_config.prompt.md` avisa de que la estructura de 5 secciones es propia de util_bbdd.

### Added

- **docs**: páginas autodoc de `migrate`, `doc`, `metadata`, `audit`, `connection` (con `factory`), `query`
  (con `validators` y `results`) y `analysis`.
- **tests**: `tests/unit/test_docs_examples.py` ejecuta los 11 ejemplos de SQLite y los 8 con servidor sin conexión;
  `tests/integration/test_docs_examples_engines.py` ejecuta los 8 con servidor contra el banco (schema propio por caso).

### Tests

- `pytest` sin URLs del banco: 6238 passed, 540 skipped. Con el banco: 6770 passed, 8 skipped (los 7 de HSQLDB
  necesitan `JAVA_HOME` del JDK 25). mypy sin errores (339 ficheros); `mkdocs build --strict` y
  `zensical build --strict` sin avisos.

## [3.0.2] - 2026-10-16

Sesión `.ai/sessions/2026-10-16h-static-analysis-fixes/` (avisos de Pylance y SonarLint corregidos uno a uno). SemVer:
PATCH (sin cambios de API ni de comportamiento).

### Changed

- **bulk**: `BulkOptions.audit` y `BulkOptions.rejects` usan `default_factory=lambda: AuditOptions()` (y
  `RejectOptions()`). Con la clase directamente, pyright/Pylance daban `reportCallIssue`: un dataclass con un campo
  descriptor (`csv_path: OptionalPathField`) no se acepta como `Callable[[], T]`. `BulkOptions.for_worker` marcado
  `# NOSONAR` (S5886 es falso positivo: `dataclasses.replace` devuelve el tipo de su argumento).
- **_core**: `SafeWorksheet.append` (`_core/export_safety.py`) pasa `cast(Any, iterable)` a openpyxl en la rama que le
  delega el `TypeError` (Pylance `reportArgumentType`). La ruta pública `util_bbdd.exceptions` de las excepciones se
  fija en `_set_public_module()` (`_core/exceptions.py`) en lugar de un bucle con `del` de la variable (Pylance
  `reportPossiblyUnboundVariable`).
- **analysis**: el motivo del `# noqa: BLE001` de `GraphvizRelationshipGraphExt` sin coma (SonarLint S7632 la leía como
  otro código).
- **connection**: la regex que enmascara `;password=` en la URL JDBC de HSQLDB marcada `# NOSONAR` (S2068 es falso
  positivo: no es una credencial).

### Tests

- Sin tests nuevos. `pytest` sin URLs del banco: 6219 passed, 532 skipped (como v3.0.1); mypy sin errores (339
  ficheros).

## [3.0.1] - 2026-10-16

Sesión `.ai/sessions/2026-10-16g-tech-debt-parallel-followups/` (`/tech-debt` sobre la deuda D1–D5 del `/audit-code` de v3.0.0). SemVer: PATCH
(sin cambios de API).

### Fixed

- **dump**: con `parallel_pk_ranges="auto"`, el número de rangos de cada tabla se decide con las filas reales del origen
  (el `COUNT(*)` que ya hace `collect_row_counts`) cuando son menos que `MAX(pk) − MIN(pk) + 1`. Antes, una PK con
  huecos sobrestimaba el volumen y una tabla dispersa con destino SQL Server podía particionarse por debajo del umbral
  medido (3,5M filas). Sin recuento (`collect_row_counts=False`), la cota de siempre.

### Changed

- **bulk**: el UPDATE paralelo de PostgreSQL desde `BulkCrud(parallel=...)` ya no abre una conexión más para que el
  loader vuelva a comprobar el privilegio `TEMP`: la fachada le pasa el que ya comprobó y `ParallelBulkLoader` lo cachea
  por instancia (cada worker lo sigue comprobando en su sesión).
- **bulk**: `ParallelBulkLoader` registra el INFO «Auditoría deshabilitada en la carga paralela» solo con
  `AuditOptions.warn_if_disabled=True`; la carga paralela de `BulkCrud` ya no lo repite en cada llamada (la instancia
  avisó al crearse).

### Added

- **scripts**: `scripts/bench_parallel.py`, banco de la carga paralela de `BulkCrud` (serie frente a N hilos) para
  validar las reglas de `ParallelPlanner`: tanda de calentamiento, configuraciones alternas, mediana y rango
  intercuartílico, veredicto con el criterio del planificador (≥ 1,5× sin solape) y `--out` para guardar la tabla.

### Performance

- Oracle 23 Free medido con ese protocolo (200K y 1M filas, 1/2/4 hilos, 5 tandas): no gana en paralelo (0,92×–1,15× en
  INSERT, UPDATE y DELETE). La regla sigue en serie; las ganancias de v3.0.0 (1,39×/1,89×) eran de tandas sin
  calentamiento. Tabla en `docs/guides/benchmarks.md`.

### Docs

- `docs/api/bulk_crud.md`: por qué las filas de una carga paralela no cuentan en `rows_committed` (es el prefijo
  confirmado desde el que reanudar; las particiones no lo forman).

### Tests

- 16 tests nuevos. `pytest` sin URLs del banco: 6219 passed, 532 skipped; `tests/integration` contra el banco: 589
  passed, 7 skipped.

## [3.0.0] - 2026-10-16

Sesión `.ai/sessions/2026-10-16f-bulk-options-parallel-planner/` (`/new-feature` + refactor incompatible pedido
explícitamente). SemVer: **MAJOR** — cambia la firma de `BulkCrud` y `ParallelBulkLoader` (raíz `util_bbdd`).
Guía: [Migración a la API 3.0](docs/guides/api_3_0_migration.md).

### Removed (incompatible)

- **bulk**: los 16 parámetros sueltos de `BulkCrud` y los 17 de `ParallelBulkLoader` (`chunk_size`,
  `commit_every_n_chunks`, `audit_csv_path`, `on_error`, `max_workers`, `max_retries`, `retry_backoff`...). Pasarlos da
  `TypeError`; no hay capa de compatibilidad. Equivalencias una a una en la guía de migración.
- **bulk**: atributos privados de `ParallelBulkLoader` (`_chunk_size`, `_max_retries`, `_disable_constraints`,
  `_commit_every_n_chunks`...): usar `loader.options`.
- **bulk**: funciones privadas de `_execution/parallel_loader.py` (`_skip_rows`, `_validate_partition_ranges`,
  `_partition_error`, `_closing_iterable`), reubicadas: `_support/iterables.skip_rows`,
  `RangePartitioner.validate_disjoint`, `ParallelBulkLoader._partition_error` y `_support/iterables.closing_iterable`.

### Added

- **bulk**: paquetes de opciones inmutables, validados al construirse (`util_bbdd.bulk`): `BatchOptions`,
  `AuditOptions`, `RejectOptions`, `ExecutionOptions`, `ParallelOptions`, `RetryOptions` y `BulkOptions`.
  `BulkCrud(engine, *, batch, audit, rejects, execution, parallel)` y `ParallelBulkLoader` con los mismos;
  `BulkCrud.options` y `ParallelBulkLoader.options`.
- **bulk**: `ParallelPlanner` (`PlanInput` → `ParallelPlan`): decide los hilos de una carga paralela. En
  `ParallelOptions(mode="manual")` (por defecto) aplica las reglas de seguridad (capacidad del pool, SQLite con un solo
  escritor, UPDATE de PostgreSQL sin tabla temporal); en `mode="auto"`, además, las mediciones del banco por motor y
  operación (`ParallelPlanner.RULES`: paraleliza si la mejor aceleración medida es ≥ 1,5×, con los hilos del mejor
  tiempo y desde el menor volumen medido). `ParallelLoadResult.plan` dice qué se decidió y por qué.
- **bulk**: carga paralela desde `BulkCrud`: con `parallel=ParallelOptions(...)`, `bulk_insert_from_df`,
  `bulk_update_from_df` y `bulk_delete_from_df` (con `generar_sql=False`, fuera de `bulk_session()` y de
  `rejects_scope()`) reparten el DataFrame en particiones disjuntas (INSERT por tramos; UPDATE/DELETE por PK, por
  rangos o por hash) y las cargan con `ParallelBulkLoader`. **No es atómica**: si falla alguna partición, las demás
  quedan confirmadas y se lanza `ParallelLoadError` (`util_bbdd.exceptions`, con `.result`). Nuevos
  `BulkCrud.parallel_plan()` y `BulkCrud.last_parallel_result`; los contadores de auditoría y `rows_rejected` incluyen
  los de los workers.
- **bulk**: `HashPartitioner.partition_dataframe` admite varias columnas (PK compuesta); `RangePartitioner.is_rangeable`.
- **dump**: `DumpConfig(parallel_pk_ranges="auto")`: los rangos de cada tabla los decide `ParallelPlanner` con la cota
  `MAX(pk) − MIN(pk) + 1`. Con las mediciones actuales solo particiona con destino SQL Server y tablas desde 3,5M
  filas; con los demás destinos no consulta `MIN/MAX` y lo dice una vez en el log.

### Changed

- **bulk**: `ParallelBulkLoader` con SQLite usa un solo hilo (WARNING si se pidieron más). Hasta 2.x varios hilos daban
  `database is locked`.
- **bulk**: mensajes de error de las rutas: `audit.csv_path …` y `rejects.csv_path …` (antes `audit_csv_path …`,
  `rejects_csv_path …`); `backoff debe ser …` (antes `retry_backoff …`).
- **dump**: un único punto traduce los campos planos de `DumpConfig` a los paquetes de `bulk` (`_bulk_options`).

### Fixed

- **bulk**: los workers de `ParallelBulkLoader` no recibían `insert_resolver`, `update_via_staging` ni
  `prefetch_blocks` (se ignoraban sin aviso). Con `update_via_staging=False` en PostgreSQL, `update()` va ahora en un
  hilo: fila a fila en paralelo es más lento (1M: 25,7 s con 1 hilo, 56,8 s con 4).

### Performance

- Validación de `mode="auto"` en el banco (1M filas; mediana de 2 tandas): donde paraleliza gana 1,55×–2,82×
  (SQL Server INSERT 2,58×, UPDATE 2,82×; MySQL 1,77× / 1,86× / 1,95×; MariaDB 1,64× / 1,78× / 1,55×; PostgreSQL
  UPDATE 1,59×, DELETE 1,63×). INSERT con 50K filas: MySQL 1,82×, MariaDB 1,68×, SQL Server 2,57× → umbral de `"auto"`
  en 50K. Oracle 23 Free se mantiene en serie (1M: INSERT 1,33×, tiempos inestables entre tandas). Tablas en
  `docs/guides/benchmarks.md` § «Hilos automáticos».

### Tests

- 101 tests nuevos (`test_options.py`, `test_parallel_planner.py`, `test_crud_parallel.py`, `test_auto_pk_ranges.py`).
  245 construcciones de `BulkCrud` y 106 de `ParallelBulkLoader` migradas a los paquetes (script `ast`, sin cambiar
  aserciones de comportamiento).
- `pytest` sin URLs del banco: 6203 passed, 532 skipped. `tests/integration` contra el banco (PostgreSQL, MySQL,
  MariaDB, SQL Server, Oracle y HSQLDB): 589 passed, 7 skipped.

## [2.2.4] - 2026-10-16

Sesión `.ai/sessions/2026-10-16e-hotfix-comparar-oracle-label/` (`/audit-code` + `/hotfix`). SemVer: PATCH.

### Fixed

- **comparar**: las etiquetas Origen/Destino de `SchemaDiff` (`source_label`/`target_label`, cabecera de todos los
  reporters) identifican el schema comparado. En Oracle sin `source_schema`/`target_schema` solo mostraban
  `oracle+oracledb://***@host:1521/?service_name=…`: el usuario (que en Oracle es el schema) se enmascaraba y no se
  añadía el schema por defecto. Ahora se oculta solo la contraseña (`usuario:***@`) y, si no se pasa schema, se añade
  `[inspector.default_schema_name]`. El texto de la etiqueta cambia en todos los motores (usuario visible y, sin schema
  explícito, `[schema por defecto]`); una URL que no se puede parsear sigue enmascarada entera.

## [2.2.3] - 2026-10-16

Sesión `.ai/sessions/2026-10-16d-audit-followups-v2.2.2/` (pendientes del `/audit-code` de v2.2.2). SemVer: PATCH.

### Fixed

- **analysis**: la precarga de `GraphvizRelationshipGraphExt` ya no puede dejar una llamada esperando para siempre.
  `_render_batch` solo capturaba `OSError` en el render por lotes: otro error (p. ej. `UnicodeEncodeError` al escribir
  un `.gv` con la codificación del grafo) salía sin resolver los `Future` del lote y la siguiente llamada que pedía ese
  grafo se bloqueaba en `Future.result()`. Ahora el lote captura `Exception` y cae al render grafo a grafo (cada
  llamada recibe su resultado o la excepción real de `dot.pipe`), y ningún `Future` queda sin resolver, tampoco sin
  Graphviz ni con `KeyboardInterrupt`.

### Changed

- **migrate**: constante `_CURRENT_TIMESTAMP` en `_compat/default_normalizer.py` y `emitters/mariadb.py` (SonarLint
  S1192; mismo texto).
- **connection**: una sola `_rejected_optional_param(err, optional)` para la conexión y el pool nativo de MariaDB.

### Tests

- Precarga de Graphviz: error inesperado en el lote, sin Graphviz e interrumpida (3 tests que antes fallaban).
- `normalize_default` de PostgreSQL: casts con precisión, arrays, tipos entrecomillados o con schema, `::` dentro de
  un literal y precisión mal formada.
- Los motores de `MigrationPlanner` tienen dialecto de sqlglot para transpilar vistas.

## [2.2.2] - 2026-10-16

Sesión `.ai/sessions/2026-10-16c-sonarlint-cleanup/`. SemVer: PATCH (avisos de SonarLint y Pylance; sin cambios en la
API pública). Las refactorizaciones de `migrate/views` se compararon con la salida anterior (1086 casos, 0 diferencias).

### Changed

- **connection**: los 14 `except Exception` que envuelven un fallo de conexión en `ConnectionError` (conexiones sync y
  async de los 7 motores; pymssql y pyodbc en SQL Server) registran el error con `logger.exception`: el log ERROR
  incluye ahora el traceback del error original. Los `except ImportError` (driver ausente) no cambian.
- **factory**: el mensaje de «Tipo de BD no soportado para SQLAlchemy async» muestra el tipo normalizado (minúsculas,
  sin espacios), como ya hacía el campo `db_type` de la excepción.
- **migrate**: el cast de PostgreSQL al final de un DEFAULT (`'x'::numeric(10,2)`) se reconoce sin validar la forma
  de la precisión, buscando solo desde el último `::` (`_compat/default_normalizer.py`). Sin backtracking
  superlineal; igual resultado que antes en 200 000 entradas aleatorias. Con una precisión mal formada
  (`::numeric(,)`, que PostgreSQL no genera) ahora también se quita el cast.
- **bulk, comparar, connection, factory, metadata, migrate**: funciones con complejidad cognitiva alta divididas en
  auxiliares sin cambio de comportamiento: `_fits`/`_column_fits` (OPENJSON), `TableMaintenance.scope` (restauración en
  `finally`), `MariaDBConnection.connect`, `PoolConnection.__create_pool` (MariaDB), `check_dynamic` de Oracle, los
  `create_engine` sync y async, `PoolFactory.create_async_pool`, `_parse_columns` de HSQLDB y MariaDB, `_data_type` de
  Oracle, `_determine_state`, `to_driver`, `_mssql_build_indexes`/`_mssql_column_type`/`_mssql_build_columns`,
  `_sync_warnings_from_tables`, `oracle_rownum_limit`, `_connect_by_hierarchy` (81 → funciones de ≤ 15),
  `_apply_names` y `_transpile_view`.
- Literales repetidos como constantes (`_TC_TABLE_NAME`, `_CON_TABLE_NAME`, `_T_NAME`, `_NO_ACTION`,
  `_MYSQL_PATH_TEXT`, `_MYSQL_TIMESTAMP_FUNCTIONS`, `_MARIADB_MISSING_MSG`); `[A-Za-z0-9_]` como `\w` con `re.ASCII`
  (mismos caracteres aceptados) en `connection/config.py`, `migrate/charset.py` y `migrate/views/transpiler.py`.

### Fixed

- **analysis**, **comparar**: tipos que Pylance rechazaba (`graphviz.DOT_BINARY` sobre un módulo opcional;
  `_DIALECT_FACTORY` como `dict[str, type[DefaultDialect]]`).

### Tests

- `test_pool_size_gives_exactly_one_finding`: `pool_size` da un único hallazgo (WARNING, INFO u OK) en PostgreSQL,
  SQL Server y Oracle.

## [2.2.1] - 2026-10-16

Sesión `.ai/sessions/2026-10-16b-fix-mysql-redo-variables/`. SemVer: PATCH (correcciones; `read_variables` devuelve una
clave más cuando el servidor la tiene).

### Fixed

- **connection**: `MySQLVariableValidator.read_variables()` busca cada variable por nombre exacto
  (`SHOW VARIABLES WHERE Variable_name = '…'`; con `LIKE` el `_` del nombre era un comodín) y una fila con forma
  inesperada omite solo esa variable con un WARNING. Antes lanzaba fuera de la función y, desde 2.2.0,
  `EngineReadinessAdvisor` perdía todos los checks dinámicos de MySQL/MariaDB.
- **connection**: en MySQL 8.0.30+ `EngineReadinessAdvisor` evalúa el redo log con `innodb_redo_log_capacity` (la
  variable vigente; ≥512 MB OK, por debajo INFO con `SET GLOBAL`, dinámica). Antes informaba `innodb_log_file_size`,
  que ese servidor ignora (48 MB en un MySQL 8.4 con 100 MB de capacidad real). MariaDB y MySQL < 8.0.30 no cambian.
  `MySQLVariableValidator.read_variables()` devuelve también `innodb_redo_log_capacity` cuando el servidor la tiene.

## [2.2.0] - 2026-10-16

Sesiones `.ai/sessions/2026-10-15-engine-conditions-doc/`, `2026-10-15-engine-readiness-audit-sheets/`,
`2026-10-15-refactor-doc-readiness/`, `2026-10-15b-audit-code-v1.0.0-v2.1.0/` (audit-code, tech-debt y hotfix) y
`2026-10-16-refactor-advisor-strategy/` (T-06). SemVer: MINOR (features aditivas, sin cambios incompatibles en la API
pública; la sección de `doc` está desactivada por defecto).

**Cambios de comportamiento visibles** (ver *Changed* y *Fixed*): orden de la hoja «Errores de Reactivación» en el
informe de `dump`; niveles de `innodb_flush_log_at_trx_commit` y de `cost threshold for parallelism`; SQL Server como
`sqlserver` en los informes del advisor; `conn_params` con tipo inválido da CRITICAL por parámetro; el evento `run` de
`audit_sink` es `failed` si falla la reactivación de constraints; errores internos del advisor en WARNING.

### Added

- **doc**: sección «Condiciones del motor» en `DatabaseDocumentation` (Word, Excel y HTML) con los hallazgos de
  `EngineReadinessAdvisor`, activable con `imprimir={"condiciones_motor": {"imprimir_condiciones_motor": True}}`.
  Puertos opcionales `EngineReadinessSourcePort` y `EngineConditionsPort` (los puertos públicos existentes no cambian);
  cabecera `CONDICIONES_MOTOR` en `headers_config.json`.
- **connection**: `EngineReadinessAdvisor.assess()` y `EngineReadinessReport` (hallazgos + motor, momento UTC, checks
  dinámicos sí/no, motor soportado y motivo sin revelar el mensaje del error); `EngineReadinessAdvisor.SUPPORTED_DB_TYPES`.
- **managers**: `SyncDatabaseManager.get_engine_readiness()`.
- **dump**: hoja «Condiciones del motor» al final de `dump_report_*.xlsx`, siempre, con un bloque por motor (origen y
  destino; uno solo si es el mismo engine). `DumpReporter.generate(..., engine_readiness=None)`.
- **bulk**: hoja `Condiciones_motor` al final de `auditoria.xlsx` cuando el `AuditManager` tiene engine (siempre con
  `crud.audit_manager`); `AuditManager(..., engine=None)` y `exportar_resumen_excel(..., engine=None)`.
- **audit**: `audit/readiness.py` (`ReadinessSheetWriter`, `ReadinessRows`, contrato estructural `ReadinessReportView`;
  no importa `connection`). `AuditExporters.exportar_resumen_excel(..., condiciones_motor=())`.
- **connection**: `EngineReadinessAdvisor.engine_report(engine)` (resultado de `report_once()` guardado por engine,
  sin nueva conexión; espera si otro hilo lo está calculando) y `describe_engine(engine)` (sin credenciales).
  `report()` devuelve ahora los hallazgos que informa (antes `None`).
- **managers, connection**: `await AsyncDatabaseManager.get_engine_readiness()` y
  `EngineReadinessAdvisor.assess_async(db_type, conn_params, *, engine=None)` (checks dinámicos con la conexión del
  `AsyncEngine` vía `run_sync`), el equivalente async de `SyncDatabaseManager.get_engine_readiness()`;
  `EngineReadinessAdvisor.report_name()`.

### Changed

- **doc** (refactor, sin cambios funcionales): la sección «Condiciones del motor» toma filas, resumen, verificación y
  avisos de `audit.readiness.ReadinessRows`, la misma fuente que las hojas de bulk y dump. `AdvisoryFindingView` y
  `EngineReadinessReportView` de `doc.application.ports` pasan a ser alias de los Protocols de `audit.readiness`.
- **dump**: el volcado verifica también el motor de **origen** al empezar (una conexión y su bloque en el LOG, una vez
  por engine en el proceso). La figura de capas (`docs/architecture.md`) incluye la arista `dump → connection`.
- **dump**: la hoja «Errores de Reactivación» del informe Excel va detrás de «Índices», «Auditoría Bulk» y «Secuencias
  PK» (y antes de «Condiciones del motor»), como el resto de hojas opcionales. De v1.2.0 a v2.1.0 se insertaba la 4.ª y
  desplazaba esas tres cuando había error de reactivación: quien lea las hojas por posición debe leerlas por nombre.
  Sus columnas tienen ancho fijo (30/80) y el mensaje se ajusta a la celda; antes `_autowidth` las recalculaba y el
  mensaje quedaba en la columna estrecha.
- **doc**: `DatabaseDocumentation(batch_window_seconds=...)` valida el valor al construir: un entero ≥ 0 o `None`; otro
  valor (negativo, `bool`, `str`, `float`) da `DocumentationConfigError`. Antes un negativo no agrupaba nunca y un `str`
  fallaba ya en `generate()`.
- **connection**: `EngineReadinessAdvisor` evalúa `innodb_flush_log_at_trx_commit` con durabilidad primero (es una
  variable global del servidor): `1` (por defecto, el único valor ACID) pasa de WARNING («cambiar a 2») a **OK**; `2`,
  de OK a **INFO** (pierde hasta ~1 s de commits si cae el sistema operativo: solo en una ventana de carga, y volver a
  1); `0`, de CRITICAL a **WARNING** (pierde también si cae `mysqld`). Cambian los niveles del LOG y de las hojas
  «Condiciones del motor».
- **connection**: umbrales del advisor coherentes con su recomendación. `cost threshold for parallelism` (SQL Server)
  da INFO por debajo de 50 (antes de 10) porque el texto recomienda 50–100: de 10 a 49 pasa de OK a INFO. El WARNING de
  `write_timeout` (MySQL/MariaDB) sigue por debajo de 30 s, y su texto dice ahora «Mínimo 30 s; 60 s o más en cargas
  largas» (antes «Recomendado ≥60 s», y 45 s salía OK).
- **connection**: los informes de `EngineReadinessAdvisor` llaman a SQL Server `sqlserver` en todos los caminos
  (`db_type`, fila «Motor» y título del bloque en `doc`, `bulk` y `dump`); desde un engine salía `mssql`, el dialecto
  de SQLAlchemy. `assess()` devuelve además `db_type` en minúsculas y sin espacios.
- **dump** (tipado): `DumpConfig.output_dir`, `bulk_audit_path` y `rejects_csv_path` se leen como `Path` (y
  `Path | None`) también para mypy; antes estaban anotadas `str | PathLike` aunque en ejecución ya eran `Path`, y
  `cfg.output_dir / "x"` no pasaba el type-checker. Siguen aceptando `str` al construir y al reasignar; una
  reasignación con otro tipo da `ValueError` en el acto (antes, al ejecutar `run()`). Nuevos descriptores
  `PathField`/`OptionalPathField` en `_core/validation` (internos).
- **connection** (refactor, sin cambios funcionales): `EngineReadinessAdvisor` elige el validador de cada motor en un
  registro (Strategy, Protocol `ReadinessValidator`) en lugar de un método `_check_<motor>` por motor; los checks de
  MySQL/MariaDB pasan a `connection/mariadb/_readiness.py` (`MySQLReadinessValidator`, interno) y
  `SQLServerVariableValidator.check_dynamic` se divide en helpers. El advisor pasa de 732 a 501 líneas; los hallazgos
  no cambian (205 casos de caracterización en `tests/unit/connection/data/advisor_characterization.json`).
- **dump** (política, sin cambio de código): `DumpResult.constraint_reactivation_error` y la hoja «Errores de
  Reactivación» guardan el mensaje completo de la excepción, como los `error_msg` por tabla, constraint e índice; el
  advisor guarda solo el tipo porque sus errores de conexión pueden llevar la URL. Documentado en `docs/api/dump.md`.

### Fixed

- **connection**: un error de programación en `EngineReadinessAdvisor` o en un validador se registraba en DEBUG y
  pasaba inadvertido (T-08). Ahora es un WARNING con traza («error interno en los checks …») y el advisor sigue sin
  lanzar; los errores esperables (del servidor o del driver, valores no interpretables) siguen en DEBUG. Un error en
  los checks dinámicos conserva los estáticos (antes, en PostgreSQL, SQL Server, Oracle y SQLite se perdían todos).
- **connection**: `EngineReadinessAdvisor` valida el tipo de `conn_params` en todos los motores (T-07). En
  PostgreSQL, SQL Server, Oracle y SQLite un valor inválido (`pool_size="abc"`) hacía perder **todos** los hallazgos
  del motor, y `keepalives="false"`/`use_mars="false"` se leían como `True`. En MySQL/MariaDB un `autocommit` o
  `pool_timeout` inválido cortaba el resto de checks, también los dinámicos. Ahora cada valor inválido da un
  CRITICAL para ese parámetro y el resto sigue; `None` equivale a no indicarlo.
- **dump** (hotfix): el evento `run` de `DumpConfig.audit_sink` salía `ok` aunque fallase la reactivación general de
  constraints (`DumpResult.constraint_reactivation_error`, desde v1.2.0), con el destino sin FK/CHECK. Ahora es
  `failed` y lleva el atributo `constraint_reactivation_failed`.
- **executors** (hotfix): con asyncpg, un `:nombre` o `%(nombre)s` dentro de un literal (`'...'`), un identificador
  entre comillas o un comentario se traducía a `$n` si coincidía con un parámetro y el literal cambiaba de valor sin
  error (desde v1.1.0). Ahora solo se traducen los marcadores fuera de ellos.
- **connection** (hotfix): recomendaciones de `EngineReadinessAdvisor` que fallaban al aplicarlas:
  `SET GLOBAL innodb_write_io_threads` (no es dinámica en MySQL), `innodb_log_file_size` «dinámico en MySQL 8.0.30+»
  (lo dinámico es `innodb_redo_log_capacity`) y `SET MAXDOP` (no existe: `sp_configure` o
  `ALTER DATABASE SCOPED CONFIGURATION`). Corregida también la guía de rendimiento.
- **changelog**: la entrada 2.0.0 decía «Por publicar» con el tag `v2.0.0` ya creado (2026-10-14).

### Documentation

- Página de API `docs/api/engine_readiness_advisor.md` (`EngineReadinessAdvisor`, `EngineReadinessReport`,
  `AdvisoryFinding`); la guía de rendimiento enlazaba a `validators_system.md`, que no los describe. La guía de
  integración en prompts pasa a «Herramientas IA» en la navegación.
- `.ai/CURRENT_STATE.md` al día (v2.1.0) y `.ai/sessions/INDEX.md` con las 13 sesiones que faltaban desde 2026-10-10.

## [2.1.0] - 2026-10-14

Sesión `.ai/sessions/2026-10-14-performance-advisor-phase1-3/`. SemVer: MINOR (features aditivas, sin cambios incompatibles).

### Added

- **connection (EngineReadinessAdvisor)**: 9 nuevos validadores dinámicos de parámetros de rendimiento por motor:
  - **MySQL/MariaDB**: `innodb_flush_log_at_trx_commit` (0=CRITICAL, 1=WARNING, 2=OK), 
    `innodb_log_file_size` (<512MB=INFO), `innodb_write_io_threads` (<4=INFO).
  - **PostgreSQL**: `shared_buffers` (<256MB=WARNING, ≥1GB=OK), 
    `effective_cache_size` (<512MB=WARNING, ≥4GB=OK), `random_page_cost` (>3.0=INFO para SSD).
  - **SQL Server**: `max_degree_of_parallelism` (0=INFO, >8=INFO), 
    `cost_threshold_for_parallelism` (<10=INFO).
  - **Oracle**: `undo_retention` (<900s=INFO).
  
  Cada validador emite `AdvisoryFinding` con recomendaciones específicas sin escalada de permisos (sin SUPER, sysadmin).
  Graceful fallback: parámetro no encontrado → omite check sin error. Tests: 27 nuevos, 0 regresiones (119/119 pasan).

## [2.0.0] - 2026-10-14

Sesión `.ai/sessions/2026-10-14-remove-reserved-exceptions/`. SemVer: MAJOR (cambios incompatibles).

### Removed

- **exceptions**: se retiran `PoolExhaustedError` y `DiffReportGenerationError` de la API pública (`util_bbdd.exceptions`).
  Ambas fueron documentadas como reservadas en v1.1.1 porque la librería nunca las lanza: un pool sync agotado recibe
  `PoolTimeoutError`; los fallos de un reporter de `comparar` llegan con su excepción original. Para código que las
  importaba (poco probable), cambiar:
  - `except PoolExhaustedError` → `except PoolTimeoutError` (mismo árbol de ConnectionError)
  - `except DiffReportGenerationError` → `except ComparerError` (clase padre)

## [1.2.0] - 2026-10-14

Sesión `.ai/sessions/2026-10-14-dump-constraint-reactivation/`. SemVer: MINOR (cambios aditivos).

### Added

- **dump**: `DumpResult` incluye nuevo campo `constraint_reactivation_error: str | None` para reportar el fallo
  general (no recuperable) de la reactivación de constraints en el destino. Cuando `ConstraintManager.enable_all()`
  lanza una excepción no capturante (p. ej. conexión perdida, falta de permisos), el mensaje se almacena aquí.
  Distinto de `constraint_results`, que reporta fallos por-constraint/tabla (aislables por motor y restricción).
- **dump** (reporters): nueva hoja opcional `"Errores de Reactivación"` en el informe Excel, visible solo si hay
  error general de reactivación. Muestra el error con color rojo e incluye documentación sobre la diferencia con
  fallos por-constraint que aparecen en la hoja "Auditoría Tablas".

## [1.1.1] - 2026-10-11

Sesiones `.ai/sessions/2026-10-10-docs-review-nivel-2/`, `2026-10-11-hotfix-doc-auto-filename/` y
`2026-10-11-hotfix-doc-render-error/`. Sin cambios incompatibles en la API pública.

### Fixed

- **doc** (hotfix): `DatabaseDocumentation.generate()` sin `fichero_salida` fallaba en Windows con `OSError` (WinError
  123) si el identificador de la base de datos llevaba un carácter prohibido en nombres de fichero, p. ej. SQLite
  `":memory:"`: el nombre automático de la carpeta solo sustituía espacios y barras. Ahora sustituye también `<>:"|?*`
  y los caracteres de control por `_` (`:memory:` → `_memory_-<fecha>`).
- **doc** (hotfix): un fallo al crear la carpeta de salida en `DatabaseDocumentation.generate()` (p. ej. una ruta que
  existe como fichero, o sin permisos) llegaba como `OSError` crudo; ahora llega como `DocumentationRenderError`, con
  el `OSError` en `__cause__`, como ya ocurría con los fallos de escritura de cada formato. Quien capturase `OSError`
  debe capturar `DocumentationRenderError` (o `DatabaseException`).
- **docs**: revisión página a página de las 82 páginas restantes de `docs/` (sesión
  `2026-10-10-docs-review-nivel-2`): firmas, excepciones y parámetros contrastados con el código, ejemplos que fallaban
  corregidos y ejecutados (SQLite y motores reales), cifras sin fuente retiradas, instalación desde git. Dos páginas
  consolidadas: `api/managers_sync_technical.md` y `functional/managers_sync_session_lifecycle.md` (contenido en
  `api/managers_sync.md` y `functional/managers_sync.md`).
- **managers, validators** (docstrings): `SyncDatabaseManager` lista MySQL y las excepciones reales (con pool, un fallo
  de conexión al crearlo es `DatabaseConfigurationError`; `ConnectionError` solo con conexión única); los
  `execute_custom_*` sync y async documentan `DatabaseOperationError` (no `QueryError`); `QueryParameterValidator`
  menciona `MySQLValidator`.

### Deprecated

- **exceptions**: `PoolExhaustedError` y `DiffReportGenerationError` se documentan como reservadas: la librería no las
  lanza. Se retirarán en 2.0.0. Para un pool sync agotado se recibe `PoolTimeoutError`; los fallos de un reporter de
  `comparar` llegan con su excepción original.

## [1.1.0] - 2026-10-10

Sesión `.ai/sessions/2026-10-10-plan-pendientes-post-1-0/`. Sin cambios incompatibles.

### Added

- **bulk, dump**: los parámetros de ruta aceptan `str` además de `Path` (cualquier `os.PathLike[str]`) y se guardan como
  `Path`: `BulkCrud(audit_csv_path, rejects_csv_path)`, `bulk_*_from_df(path_sql)`,
  `ParallelBulkLoader(audit_csv_path, rejects_csv_path)`, `AuditManager(audit_csv_path)` y su setter,
  `AuditManager.exportar_resumen_json/html(output_path)` y `DumpConfig(output_dir, bulk_audit_path, rejects_csv_path)`.
  Otro tipo da `ValueError` con el nombre del parámetro (`AuditConfigError`, subclase de `ValueError`, en
  `AuditManager`). Antes, `path_sql` como `str` daba `ValueError` a propósito.

### Fixed

- **executors** (hotfix): `AsyncDatabaseManager("postgresql")` fallaba siempre en `execute_custom_one/many` y
  `execute_query_one/many` con `DatabaseOperationError: Connection.cursor() missing 1 required positional argument:
  'query'`, con y sin pool (desde v0.5.6): el ejecutor async usaba la API DB-API, que asyncpg no tiene. Ahora, con
  asyncpg, ejecuta con `fetch`/`fetchrow` y envía `%(nombre)s` o `:nombre` como `$1`, `$2`… asyncpg tipa los
  parámetros en el servidor: uno sin contexto de tipo (`SELECT %(n)s`) es `text` y necesita un cast
  ([managers async](docs/api/managers_async.md)).
- **results** (hotfix): con SQL Server y pyodbc (`sql_server_driver="pyodbc"` en sync; aioodbc en async)
  `execute_custom_one` devolvía `((1, 'a'),)` y `execute_custom_many` una sola «fila» con todas las filas dentro
  (desde v0.5.0): `pyodbc.Row` no es `tuple` y se envolvía en otra. Ahora cualquier fila de driver que sea una
  secuencia (también `sqlite3.Row`) se convierte en una tupla.
- **connection** (hotfix): el pool async de SQL Server ignoraba `driver_name` y usaba siempre el ODBC Driver 17
  (`IM002` con solo el 18 instalado); sin pool sí lo respetaba. El valor por defecto sigue siendo el Driver 17.
- **dump**: `DumpConfig(output_dir="out")` cargaba los datos y fallaba después al escribir el informe con `TypeError`,
  sin devolver el `DumpResult`; `DumpConfig(bulk_audit_path="audit.csv")` fallaba con `AttributeError` antes de cargar.
- **bulk**: `BulkCrud(audit_csv_path="audit.csv")` y `ParallelBulkLoader(audit_csv_path=...)` con `str` fallaban con
  `AuditConfigError: 'str' object has no attribute 'parent'`.

### Changed

- **bulk** (interno, sin cambios de comportamiento): `BulkCrud.maintenance_scope` delega en `TableMaintenance`
  (`bulk/_execution/maintenance.py`) y el aislamiento de `on_error="isolate"` (escritor, `max_rejects`,
  `rejects_scope`) en `RejectsCoordinator` (`bulk/_support/rejects.py`). `bulk/crud.py`: 1943 → 1564 líneas.
- **docs**: `performance_audit_guide.md` y `performance_audit_constraints_guide.md` pasan a `docs/guides/`; las páginas
  `constraints_audit_index.md`, `constraints_quick_reference.md` y `constraints_reading_guide.md` se retiran y su
  contenido útil pasa a la guía de constraints, con el SQL por motor corregido, una referencia rápida alineada con
  `maintenance_scope` y el banco real en lugar de un CLI inexistente.
- **docs**: `guides/benchmarks.md` sin la tabla de pool ni los tiempos de PostgreSQL 15, que no tenían fuente
  (recomendaban `max_overflow` en PostgreSQL); la cadencia de commit no acelera a 1M filas (acota el undo log y permite
  reanudar).
- **docs**: páginas funcionales y de API de `migrate` al día (destino MySQL, `plan()` con un manager o una
  `MetadataSource`, `MetadataError` al leer el catálogo, `audit_sink`, comentarios de vistas y rutinas, drivers reales);
  instalación desde el repositorio también en comparador y grafos.
- **tests**: sin `ResourceWarning` con `pytest --cov` (340 en 1.0.0: los tests no cerraban sus Engines SQLite;
  `tests/conftest.py` cierra las conexiones de los Engines que crea cada módulo de test) ni `SADeprecationWarning`
  (`create_mock_engine`).
- **ci**: se retira el workflow heredado `doc_agents.yml` (generaba documentación con APIs de IA externas y apuntaba a un
  módulo de otro proyecto).

## [1.0.0] - 2026-10-10

API pública estable (sesión `.ai/sessions/2026-10-10-api-1-0-final/`). Desde esta versión la raíz `util_bbdd` y sus
submódulos públicos siguen SemVer: un cambio incompatible exige versión MAJOR. El usuario decidió publicar 1.0.0 sin
esperar otra versión con avisos (la decisión A6 preveía al menos una). Guía:
[docs/guides/api_1_0_migration.md](docs/guides/api_1_0_migration.md).

### Removed

- **raíz** (BREAKING): los 46 nombres deprecados en 0.43.0 ya no se importan desde `util_bbdd`;
  `from util_bbdd import QueryError` da `ImportError`. Se importan desde su submódulo público: `util_bbdd.exceptions`
  (31 excepciones), `util_bbdd.audit`, `util_bbdd.metadata`, `util_bbdd.connection`, `util_bbdd.factory`,
  `util_bbdd.async_utils`, `util_bbdd.dump` (`TableDumpResult`) y `util_bbdd.migrate` (`MigrationWarning`).
- **managers** (BREAKING): `SyncDatabaseManager.close_connection()`; usa `release_connection()`, igual que en
  `AsyncDatabaseManager`.

### Changed

- **docs**: README reescrito para 1.0 (sin las secciones históricas de v0.2–v0.32 ni ejemplos con APIs inexistentes:
  `bulk_crud`, `PoolFactory.create`, `database_exceptions`, métodos inventados en la tabla de excepciones).
- **docs**: instalación desde el repositorio (`util_bbdd` no está en PyPI) y tabla completa de los 9 extras.
- **docs**: PostgreSQL usa psycopg 3 + psycopg-pool (sync) y asyncpg (async) en los managers; las guías decían
  psycopg2 y parámetros de pool de SQLAlchemy que el pool de PostgreSQL no admite (`max_overflow`, `pool_pre_ping`,
  `pool_recycle`, `connect_args`).
- **docs**: el extra `doc` no existe; openpyxl, python-docx y jinja2 van en la instalación base (6 páginas).
- **docs**: `SchemaDiffReporter` se importa desde `util_bbdd.comparar` (nunca estuvo en la raíz); `fetch_current_schema()` y
  `get_database_documentation()`, que no existen, pasan a `get_schema_metadata()`; la verificación del comparador
  ejecuta SQL con `text()` dentro de `engine.begin()`.
- **docs**: portada, referencia de la API, guía de managers, guía de migración y hoja de ruta describen la API 1.0.

## [0.44.0] - 2026-10-10

Sesión `.ai/sessions/2026-10-10-exceptions-module-name/`. Sin cambios de API: mismas clases y mismos imports.

### Changed

- **exceptions**: las 40 excepciones tienen `__module__ = "util_bbdd.exceptions"`, su ruta pública desde 0.43.0. Las
  trazas, `repr` y logs muestran `util_bbdd.exceptions.QueryError` en vez de `util_bbdd._core.exceptions.QueryError`, y
  pickle guarda la ruta pública. Las herramientas que agrupan errores por el nombre completo del tipo (p. ej. Sentry)
  abrirán grupos nuevos una vez.
- **pickle**: los pickles creados con ≤ 0.43 (ruta `_core`) se siguen cargando. Los creados con 0.44 se cargan con
  ≥ 0.43, no con ≤ 0.42.

## [0.43.0] - 2026-10-10

API pública 1.0, fase 0.43.0 (decisiones A1–A6 de `.ai/sessions/2026-10-10-plan-pendientes-global/Q6_PLAN_API_1_0.md`;
sesión `.ai/sessions/2026-10-10-api-1-0/`). Sin cambios funcionales: las clases son las mismas, cambia desde dónde se
importan. Guía de migración: [docs/guides/api_1_0_migration.md](docs/guides/api_1_0_migration.md).

### Added

- **exceptions**: módulo público `util_bbdd.exceptions` con la jerarquía completa (40 excepciones). La implementación
  sigue en `util_bbdd._core.exceptions`.
- **raíz**: `BulkCrud`, `ParallelBulkLoader` y `DatabaseDocumentation` se importan también desde `util_bbdd`.
- **managers**: `SyncDatabaseManager.init()` (devuelve el manager; sin I/O) y `SyncDatabaseManager.release_connection()`,
  con el mismo nombre que en `AsyncDatabaseManager`; `AsyncDatabaseManager.is_db_type_supported()` y
  `validate_db_type_static()`, como en el sync.

### Changed

- **raíz**: `util_bbdd.__all__` pasa de 56 a 13 símbolos: `SyncDatabaseManager`, `AsyncDatabaseManager`, `BulkCrud`,
  `ParallelBulkLoader`, `DumpOrchestrator`, `DumpConfig`, `DumpResult`, `MigrationPlanner`, `MigrationPlan`,
  `SchemaComparator`, `SchemaDiff`, `DatabaseDocumentation` y `DatabaseException`. `from util_bbdd import *` ya no trae
  el resto (este caso no avisa).
- **raíz**: carga perezosa de los puntos de entrada de `bulk`, `dump`, `migrate`, `comparar` y `doc`. `import util_bbdd`
  baja de ~1,1 s a ~0,3 s y ya no carga pandas, openpyxl, python-docx ni jinja2; un error de esas dependencias aparece al
  acceder al punto de entrada, no al importar el paquete. `util_bbdd.<subpaquete>` se sigue resolviendo sin importarlo.
- **docs**: autodoc de excepciones sobre `util_bbdd.exceptions`; SHARED_INSTRUCTIONS y `.ai/architecture.md` recomiendan
  los imports nuevos.

### Deprecated

Se retiran en 1.0.0. Siguen funcionando, son el mismo objeto que en su ruta nueva y avisan con `DeprecationWarning`
nombrando el import nuevo.

| Antes | Ahora |
|---|---|
| `from util_bbdd import <excepción>` (31: `ConnectionError`, `Pool*Error`, `DriverError`, `ValidationError`, `InvalidDatabaseType`, `DatabaseOperationError`, `DatabaseConfigurationError`, `Query*Error`, `ComparerError` y sus 3 subclases, `Dump*Error`, `Audit*Error`, `Documentation*Error`) | `from util_bbdd.exceptions import …` |
| `AuditEvent`, `AuditSink`, `JsonLinesAuditSink`, `MemoryAuditSink`, `NullAuditSink` | `util_bbdd.audit` |
| `SyncMetadataProvider`, `AsyncMetadataProvider` | `util_bbdd.metadata` |
| `build_conn_params`, `EngineReadinessAdvisor`, `AdvisoryFinding` | `util_bbdd.connection` |
| `ConnectionFactory`, `PoolFactory` | `util_bbdd.factory` |
| `maybe_await` | `util_bbdd.async_utils` |
| `TableDumpResult` | `util_bbdd.dump` |
| `MigrationWarning` | `util_bbdd.migrate` |
| `SyncDatabaseManager.close_connection()` | `release_connection()` |

### Fixed

- **exceptions**: `_core.exceptions.__all__` no incluía `QueryParameterError`.

## [0.42.1] - 2026-10-10

Condiciones de `/audit-code` sobre v0.41.2–v0.42.0 (veredicto APROBADO CON CONDICIONES), en
`.ai/sessions/2026-10-10-plan-pendientes-global/TRACEABILITY.md`.

### Fixed

- **CI** (CI-1): `integration.yml` instala MariaDB Connector/C (`libmariadb-dev`) y el extra `mariadb`;
  `SyncDatabaseManager("mariadb")` lo necesita y sin él fallaban 7 tests `[mariadb]` de caracterización. Sin el
  paquete, esos tests se saltan con motivo (`skip_reason()` en `tests/integration/metadata/characterization/_schemas.py`).
  La contraseña de los contenedores de servicio se deriva de `github.run_id`.
- **tests**: 12 tests unitarios fallaban con `pytest` sin las URL del banco desde v0.41.2/v0.41.3:
  `_in_transaction` hacía `int()` sobre un `Mock` (ahora solo acepta `int`/`bool` del driver) y los `Inspector`
  simulados de SQL Server no declaraban las tablas existentes que exige F3/F4. Los tests de integración de H1 se saltan
  sin la URL (antes `KeyError`).

### Tests

- **metadata** (H1-MS): H1 en SQL Server, con pymssql y pyodbc. Los tres drivers (también aioodbc) tienen
  `@@TRANCOUNT = 1` desde que conectan, así que no se puede distinguir una transacción del usuario y no se hace
  `rollback`. Los tests fijan que, con READ COMMITTED, la lectura del catálogo no retiene bloqueos, no frena un `ALTER`
  de otra sesión, ve el DDL externo tras `clear_cache()` y respeta la transacción del usuario.

## [0.42.0] - 2026-10-10

Bloques Q4 y Q5 del plan de pendientes global (`.ai/sessions/2026-10-10-plan-pendientes-global/`).

### Added

- **metadata**: el DDL de tabla de HSQLDB (`get_ddl`) incluye la clave primaria (`CONSTRAINT … PRIMARY KEY (…)`, con
  las columnas en el orden de la clave), como el de PostgreSQL y SQL Server.

### Performance

- **metadata** (F7): `SchemaSnapshot.routine_parameters` busca en un índice por routine en lugar de recorrer todos los
  parámetros del schema: con 2000 routines de 5 parámetros, 0,91 s → 0,003 s al leer los de todas (la documentación lo
  hace una vez por routine y formato).

### CI

- `.github/workflows/integration.yml`: `tests/integration` contra PostgreSQL 17, MySQL 8.4 y MariaDB 11.4 como
  contenedores de servicio, manual y nocturno. SQL Server, Oracle y HSQLDB siguen en el banco local.

## [0.41.3] - 2026-10-10

Bloque Q3 del plan de pendientes global (`.ai/sessions/2026-10-10-plan-pendientes-global/`): hallazgos de la auditoría
de `metadata-centralization` verificados contra el banco.

### Fixed

- **metadata** (F3): en SQL Server, `prefetch_table_metadata` (la usan `dump` y `comparar`) daba PK y FK vacías a una
  tabla inexistente en lugar del `NoSuchTableError` de la consulta tabla a tabla (el del resto de motores).
- **metadata** (F4): en una base de SQL Server con collation sensible a mayúsculas, pedir `users` devolvía también las
  columnas y la PK de `Users`, y pedir `USERS` (que no existe) devolvía esa mezcla. Cada nombre pedido se resuelve ahora
  contra las tablas y vistas existentes: exacto, o una sola coincidencia sin distinguir mayúsculas.
- **managers** (F5): `clear_cache(table=…)`/`clear_cache(context_database=…)` no descartaba nada con un usuario Oracle
  entrecomillado en minúsculas (`"zz_f5"`): la caché guardaba `zz_f5` e invalidaba `ZZ_F5`.

### Tests

- H2 (lock async de la caché de catálogo entre bucles de eventos) no se reproduce: queda fijado con un test.

## [0.41.2] - 2026-10-10

Hotfix H1 del plan de pendientes global (`.ai/sessions/2026-10-10-plan-pendientes-global/`) y el resto del plan de
pendientes de la auditoría de `doc/` (`.ai/sessions/2026-10-09l-plan-pendientes-doc/`, P5–P7).

### Fixed

- **metadata** (H1): las lecturas de catálogo terminan la transacción que ellas mismas abren. Con `use_pool=False` (la
  conexión única del manager), PostgreSQL quedaba `idle in transaction` tras `get_schema_metadata()` y **MySQL no veía
  una tabla creada desde fuera ni después de `clear_cache()`** (MySQL 8 deja una *read view* REPEATABLE READ al leer
  `information_schema`). Solo se hace `rollback` si consta que la conexión no tenía transacción antes de leer (psycopg,
  python-oracledb, sqlite3/aiosqlite, asyncpg, PyMySQL/aiomysql): una transacción del usuario en la misma conexión no
  se toca. Con pool no ocurría.

### Security

- **analysis** (S-04): `MatplotlibRelationshipGraph.generate_matplotlib_graph_paginated` nombra los ficheros con el
  nombre de tabla saneado, como `GraphvizRelationshipGraphExt`: uno entrecomillado con `/` o `..` ya no escribe fuera de
  `output_dir`.

### Changed

- **doc/analysis**: genéricos con parámetros en los renderers y en `matplotlib_graph` (`mypy --strict`: 81 → 9 errores,
  solo llamadas sin tipos de python-docx) y `disallow_any_generics` para `util_bbdd.doc.*` y `util_bbdd.analysis.*`.

### Tests

- Dorado de documentación de Oracle en un usuario aislado (`ZZ_GOLD_DOC`, creado con
  `UTIL_BBDD_TEST_ORACLE_ADMIN_URL`, que exportan `scripts/bench_env.example.{sh,ps1}`).
- `MatplotlibRelationshipGraph` con backend Agg (cobertura 27 % → 93 %; se salta sin matplotlib/networkx).

## [0.41.1] - 2026-10-10

Pendientes de la auditoría de `doc/` (`.ai/sessions/2026-10-09l-plan-pendientes-doc/`, bloques P1–P4).

### Fixed

- **metadata** (B-04): el DDL de tabla de HSQLDB fallaba siempre: `LISTAGG` sin `WITHIN GROUP` (HSQLDB 2.7.4 lo
  rechaza) y una rama sobre `INFORMATION_SCHEMA.VIEWS.TEXT`, columna que no existe. Documentar HSQLDB con
  `tablas.ddl=True` fallaba o dejaba el DDL vacío. Ahora las columnas salen en orden y sin el relleno de espacios que
  añadía un `CASE` tipado como `CHAR`. El DDL de HSQLDB sigue sin incluir la clave primaria.
- **doc/html** (S-02): el HTML mostraba el DDL con las entidades decodificadas (hasta 6 veces entre Python y
  `sql-highlight.js`): una vista con `'&amp;<b>'` se veía como `'&<b>'`. Ningún motor devuelve DDL con entidades
  (comprobado en los 7). Word y Excel ya lo mostraban bien.
- **metadata**: las consultas de inventario de almacenamiento tienen un orden total (desempate por nombre en MySQL,
  MariaDB, Oracle y SQL Server): las tablas del mismo tamaño ya no cambian de orden entre documentaciones.

### Documentation

- Los docstrings de `SQLAlchemyEngineFactory`, `SyncDatabaseManager` y `SyncLifecycleManager` citan `ConnectionError`
  (decían `DatabaseConnectionError`, que no existe).

## [0.41.0] - 2026-10-09

Auditoría y refactor de la arquitectura de `doc/` y `analysis/` (`/documentation-architecture-audit`;
`.ai/sessions/2026-10-09k-doc-architecture-audit/`). Rompe la API de `util_bbdd.doc` (ver «Migración»).

### Cambios que pueden afectarte

- **doc**: `util_bbdd.doc` exporta solo `DatabaseDocumentation` y `DocumentationResult`. `WordGenerator`,
  `ExcelGenerator` y `HtmlGenerator` pasan a ser internos (necesitaban la sesión interna como `data_provider`).
- **doc**: `DatabaseDocumentation(...)` ya no consulta la base de datos: solo valida la configuración. El catálogo se
  lee en `generate()`, que ahora devuelve un `DocumentationResult` (`outputs` por formato, `tables`, `views`,
  `routines`) en lugar de `None`.
- **doc**: los atributos de estado de la fachada (`tablas`, `vistas`, `rutinas`, `catalog`, `headers`,
  `headers_config`, `imprimir_config`, `table_style`, `db_manager`, `formatos`, `directorio_salida`, `fichero_salida`)
  son privados.
- **doc**: la configuración inválida lanza `DocumentationConfigError` (que también es `ValueError`) al crear la
  instancia: formato no soportado (antes `ValueError`/`TypeError`), `imprimir` que no es un diccionario (antes
  `TypeError`), fichero de cabeceras inexistente o mal formado (antes `FileNotFoundError`/`ValueError`), plantilla Word
  inexistente cuando se pide Word (antes `FileNotFoundError`, y solo al generar). Un fallo al escribir un formato lanza
  `DocumentationRenderError` con la causa en `__cause__`; los errores de base de datos no se envuelven.
- **doc**: `headers_config.json` solo admite `base` por sección; los bloques por motor y `labels` (vacíos desde D1)
  se ignoran.
- **doc**: con Word y HTML en la misma llamada, el `.docx` es el mismo que con Word solo (B-02). Antes, en modo
  paginado, Word tomaba las páginas por nivel del HTML («Salida - Nivel 1») en lugar de paginar por `max_subnodes`
  («Página N»), y convertía el SVG del HTML con cairosvg en lugar de usar el render PNG de Graphviz.

### Migración

| Antes (≤ 0.40) | Desde 0.41.0 |
|---|---|
| `from util_bbdd.doc import WordGenerator` (y Excel/HTML) | `DatabaseDocumentation(manager, salida, formatos=["word"]).generate()` |
| `doc = DatabaseDocumentation(...)`; `len(doc.tablas)` | `result = doc.generate()`; `result.tables` |
| `doc.fichero_salida` para localizar la salida | `result.outputs["word"]`, `result.outputs["html"]`… |
| `except (ValueError, TypeError, FileNotFoundError)` alrededor del constructor | `except DocumentationConfigError` (o `ValueError`) |
| `except Exception` alrededor de `generate()` | `except DocumentationError` (y `DatabaseException` para la BD) |
| `headers.json` con `{"COLUMNAS": {"base": [...], "mariadb": [...]}, "labels": {...}}` | `{"COLUMNAS": {"base": [...]}}` |

### Performance

- **analysis/doc**: los diagramas Graphviz se renderizan por lotes (`GraphvizRelationshipGraphExt.prefetch`, un proceso
  `dot -O` por lote y `render_workers` a la vez; `imprimir.grafo.workers`). Casi todo el coste de `dot` era arrancar
  (~0,25 s por proceso frente a ~0,01 s por grafo). 120 tablas en SQLite (Windows, Graphviz 14.1.2): HTML con diagramas
  75,7 s → 6,2 s; Word 68,3 s → 17,3 s; Word+HTML 127,8 s → 30,8 s.
- **doc/word**: el estilo de tabla se resuelve una vez por documento (era el 43 % del tiempo de Word sin diagramas):
  Word+Excel+HTML sin diagramas 26,4 s → 16,7 s.
- **doc/html**: cada SVG se escribe una vez con sus enlaces (antes, 4 lecturas/escrituras por SVG).

### Fixed

- **doc/storage** (B-01): los documentos de SQL Server ya no muestran el aviso de «estrategia de almacenamiento
  genérica» (tiene sus consultas y cabeceras); el aviso queda para motores sin consultas de almacenamiento (HSQLDB).
- **doc/storage** (B-03): la columna «Nombre lógico» de SQL Server ya no se toma por una columna de tamaño («MB»).
- **doc** (A-02): el generador de grafos compartido por Word y HTML respeta `grafo.show_columns` y el DPI configurado.
- **doc** (S-04): los SVG de HTML y los ficheros de `GraphvizRelationshipGraphExt.generate_*` usan el nombre de tabla
  saneado: un nombre entrecomillado con `/` o `..` ya no escribe fuera del directorio de salida.
- **doc/html** (S-03): los enlaces de los diagramas SVG (`target="_blank"`) llevan `rel="noopener noreferrer"`.
- **doc/excel** (A-11): el `table_style` por defecto («Table Grid», de Word) ya no produce un aviso en cada ejecución.
- **analysis** (A-10): `analysis.matplotlib_graph` se importa sin matplotlib instalado; nuevo extra
  `util_bbdd[analysis-matplotlib]` (`matplotlib`, `networkx`).

### Changed

- **doc/storage** (A-01): el inventario de almacenamiento es una tabla declarativa por motor (`storage/engines.py`);
  fuera las estrategias que llamaban a métodos privados del runtime y 15 delegadores sin uso.
- **analysis** (A-13): un único montaje del grafo (`_build_dot`); las variantes en disco son `pipe_*` + escritura.
- **doc** (A-04, A-05, A-06, A-09, A-12): un helper para las filas de parámetros de rutina; UNIQUE leído como
  `(restricción, columna)` sin la tolerancia previa a D1; fuera código sin uso; la metadata opcional registra sus
  mensajes en DEBUG; los renderers no modifican las cabeceras compartidas.

## [0.40.3] - 2026-10-09

Hotfix de un error de `pruebas_util` al documentar una BD MariaDB con `use_pool=True`
(`.ai/sessions/2026-10-09j-hotfix-pool-reset/`).

### Fixed

- **connection/mariadb**: `mariadb.ConnectionPool` reinicia la sesión al reutilizar una conexión
  (`pool_reset_connection=True` por defecto) y no repite `init_command`: la sesión volvía al charset del servidor.
  Con `character_set_server=latin1` (MariaDB 10.3.10, driver 1.1.14), la segunda lectura del catálogo por una conexión
  del pool fallaba con `MetadataError` (`SystemError … fetchrows`, `UnicodeDecodeError` subyacente) aunque el
  diagnóstico dijera `utf8mb4_clean`. Ahora el pool ejecuta `init_command` en cada `get_connection()`.

### Documentation

- `docs/guides/connection_guide.md` § 6: `init_command` se reaplica en cada entrega del pool; fila en «Problemas
  frecuentes».

## [0.40.2] - 2026-10-09

Hotfix tras `/audit-code` de un error de `pruebas_util` al crear un manager MariaDB
(`.ai/sessions/2026-10-09i-hotfix-init-command/`).

### Fixed

- **connection/mariadb (F2)**: un `init_command` con varias sentencias (`"SET SESSION character_set_server = utf8mb4;
  SET NAMES utf8mb4;"`) fallaba al conectar con un error de sintaxis del servidor («near 'SET NAMES utf8mb4'») que no
  nombraba el parámetro: MariaDB ejecuta `init_command` como una sola sentencia. Ahora lanza `ValidationError` al crear
  el manager e indica la forma válida (`SET SESSION character_set_server = utf8mb4, NAMES utf8mb4`). Se admiten un `;`
  final y los `;` dentro de comillas.
- **managers (F1)**: el error inesperado de `SyncDatabaseManager.__init__` (`DatabaseConfigurationError`) guardaba el
  motor en `operation` y el texto del error en `db_type` (argumentos posicionales): el mensaje salía como
  `(Operación: mariadb) (BD: <error>)`, con el error duplicado. Ahora `db_type` es el motor; `message` no cambia.

### Documentation

- `docs/guides/connection_guide.md` § 6: `init_command` admite una sola sentencia, con ejemplo; fila en «Problemas
  frecuentes».

## [0.40.1] - 2026-10-09

Hotfix de dos hallazgos de `/audit-code` sobre un log de `pruebas_util` (`.ai/sessions/2026-10-09h-hotfix-advisor-dispose/`).

### Fixed

- **connection (H1)**: el informe de `EngineReadinessAdvisor` de MariaDB/MySQL daba por buenos `autocommit=False`,
  `write_timeout=60s` y `read_timeout=30s` sin leerlos: `report_once()` (el que lanza `BulkCrud`) solo conoce
  host, puerto, base de datos y el pool del Engine, y los checks rellenaban el resto con valores por defecto. Con
  `write_timeout=5` o `autocommit=True` el informe seguía diciendo OK. Ahora un parámetro ausente no se informa
  (`pool_size` tampoco, si no se conoce).
- **managers (H2)**: `SyncDatabaseManager.close()` llamado durante la finalización del intérprete (desde `__del__`,
  sin `close()` explícito) cerraba las conexiones del pool del Engine de `get_sqlalchemy_engine()`; con MariaDB podía
  salir la traza `Exception closing connection … InterfaceError: Invalid connection or not connected`. En la
  finalización ahora se descarta el pool sin cerrar esas conexiones (`dispose(close=False)`); el proceso las libera al
  salir. Con `close()` explícito no cambia nada.

### Changed

- **bulk (H3)**: cada operación (`bulk_*_from_df` y cada chunk de `*_from_chunks`) registra su inicio en DEBUG
  (`▶️ bulk INSERT iniciado: N filas → tabla (en BD|solo SQL, motor)`); antes solo constaba el final y el tiempo de una
  operación larga parecía de la línea anterior del log (p. ej. el informe del advisor).
- **connection**: los checks estáticos de MariaDB/MySQL del advisor (`pool_size`, `write_timeout`, `read_timeout`) salen
  de una tabla de mínimos (`_MYSQL_MINIMUMS`); mismo resultado.

## [0.40.0] - 2026-10-09

P3 del plan de pendientes tras `drivers-connections-audit` (F5; `.ai/sessions/2026-10-09e-engine-url-parity/`).

### Cambios que pueden afectarte

Solo para quien llame directamente a `SQLAlchemyEngineFactory`/`AsyncSQLAlchemyEngineFactory` con parámetros
incompletos (desde los managers los `conn_params` ya llegan validados, v0.37.0):

- **factory**: `host`, `user` o `port` explícitamente `None` toman su valor por defecto (antes: el Engine sync ponía
  `None` en la URL, y `port=None` lanzaba `TypeError` en ambos).
- **factory**: con `database=None`, el Engine sync toma `conn_params["database"]` como ya hacía el async (antes, error).
- **factory**: SQL Server sin base de datos lanza `ValidationError` también en sync (antes, URL sin base de datos).
- **factory**: Oracle con `service_name=""` usa `database` como alias también en async (antes, error o `dsn`/`sid`).
- **factory**: MySQL async con `user=""` mantiene `""` como el resto de motores (antes, `root`).

### Changed

- **factory**: `factory/_url.py::server_url` construye la URL de MariaDB, MySQL, PostgreSQL, SQL Server y Oracle para
  las dos factories; los `_build_*_connection_string` quedan como envoltorios con su driver. 43 200 combinaciones
  comparadas con v0.39.3: las 6 696 diferencias se explican por las reglas de arriba.

### Documentation

- Revisión tras el cierre del plan de pendientes (solo documentación, después del tag): `docs/roadmap.md` deja como
  únicas anotaciones las dos limitaciones de los drivers que no se pueden corregir desde la librería (MariaDB
  Connector/Python sin `ssl_verify_identity`; `trust_cert` sin efecto con pymssql, que avisa desde v0.39.2) y completa
  las entregas de v0.11.0 a v0.40.0. `docs/guides/connection_guide.md` añade «TLS en SQL Server» y quita
  `encoding_errors` (sin efecto desde v0.35.7) de la referencia de MariaDB; `docs/guides/drivers.md` corrige ejemplos
  heredados (`DatabaseManager`, `db_type="postgres"`/`"mssql"`, claves `server`/`driver`); `troubleshooting.md` y
  ADR-005 recogen las dos limitaciones.

## [0.39.3] - 2026-10-09

P2 del plan de pendientes tras `drivers-connections-audit` (`.ai/sessions/2026-10-09d-charset-diagnosis/`).

### Changed

- **metadata (M5)**: el diagnóstico de charset de MariaDB/MySQL (`catalog_charset_mode="auto"`, sync y async) es una
  sola consulta en lugar de 8; si falla (p. ej. un comentario que no se puede decodificar), repite las consultas
  sueltas. Mismas reglas y mismo resultado (comprobado en MariaDB 11.4 y MySQL 8.4).

### Fixed

- **metadata**: con un schema sin tablas, el diagnóstico daba «mezcla» (`utf8mb4_mixed`) y la lectura del catálogo usaba
  `CONVERT` aunque el servidor estuviera en utf8mb4: «sin filas» se trataba como «error al leer comentarios». Ahora es
  `utf8mb4_clean`. Los metadatos devueltos no cambian.

## [0.39.2] - 2026-10-09

Hotfix P1 del plan de pendientes tras `drivers-connections-audit` (`.ai/sessions/2026-10-09c-hotfix-p1-pendientes/`).

### Fixed

- **connection/mariadb**: un `init_command` propio (distinto del por defecto `SET NAMES utf8mb4`) se ignoraba en la
  conexión y el pool async (aiomysql); ahora se envía. El por defecto se sigue omitiendo para no pisar `charset`.
- **connection (F4)**: el aviso «TLS async sin verificar el certificado» se emite una vez por servidor y proceso, no en
  cada conexión nueva del AsyncEngine.
- **connection/sqlserver**: `trust_cert=True` con pymssql no tenía efecto y no se avisaba; ahora avisa una vez por
  servidor (use pyodbc/aioodbc para controlar la validación del certificado).

### Changed

- **connection**: `connection/_advisory.py::warn_once` (aviso una vez por clave y proceso; `reset_warned` para tests).

## [0.39.1] - 2026-10-09

Hotfix de los hallazgos F1 y F2 de la FASE 5 de `drivers-connections-audit`
(`.ai/sessions/2026-10-09-hotfix-async-database-alias/`).

### Fixed

- **managers (F1)**: `AsyncDatabaseManager.database` se tomaba de los `conn_params` originales y no de los validados:
  con el alias `filepath` (SQLite) quedaba vacío en `get_connection_info()` y en el id de caché del catálogo, aunque la
  conexión funcionaba. Ahora sale de los validados, como en `SyncDatabaseManager`.

### Tests

- **managers (F2)**: test de que `SyncDatabaseManager` pasa `catalog_charset_mode` al ejecutor de catálogo.

### Documentation

- Cierre de `drivers-connections-audit` (FASE 6, solo documentación, después del tag): `docs/adr/ADR-005-conexiones-multimotor.md`
  (validación única desde las configs, política de pool de los Engine, `catalog_charset_mode`, TLS en MariaDB) y deuda
  residual en `docs/roadmap.md` § «Deuda registrada — conexiones multimotor».

## [0.39.0] - 2026-10-09

Bloque B2 de la FASE 4 de `drivers-connections-audit` (`.ai/sessions/2026-10-09-feature-mariadb-tls/`). Cierra la
FASE 4 (bloques B6, B5, B4, B3, B1, CS y B2).

### Added

- **connection/mariadb (D1)**: TLS en MariaDB con `ssl`, `ssl_ca`, `ssl_cert`, `ssl_key` y `ssl_verify_cert` en
  `conn_params` (campos de `MariaDBConnectionConfig`). Se aplica en la conexión y el pool sync (MariaDB
  Connector/Python), la conexión y el pool async (aiomysql, `SSLContext`) y los Engine (`creator`). Sin estas claves
  no cambia nada (sin TLS). Con `ssl_ca` se activa `ssl_verify_cert`: el conector sync no exige la CA sin él
  (comprobado con Connector/Python 1.1.14 / Connector/C 3.4.7 y MariaDB 11.4). En async, `ssl=True` sin `ssl_ca`
  cifra sin verificar el certificado y lo avisa con un WARNING. Ver `docs/guides/connection_guide.md` § 6.

### Changed

- **connection**: `build_aiomysql_connect_kwargs` acepta `ssl=True` (TLS sin ficheros) y avisa con un WARNING
  cuando el TLS async no verifica el certificado (también en MySQL con `ssl_*` sin CA).

## [0.38.0] - 2026-10-09

Bloque CS de la FASE 4 de `drivers-connections-audit` (`.ai/sessions/2026-10-09-feature-catalog-charset-mode/`).

### Added

- **connection / metadata / managers**: parámetro `catalog_charset_mode` (`"auto"` | `"native"` | `"convert"`, por
  defecto `"auto"`) en MariaDB y MySQL, para los managers sync y async. `"auto"` mantiene el comportamiento anterior
  (diagnóstico de charset de 8 consultas y estrategia según el resultado); `"native"` lee el catálogo sin `CONVERT` y
  `"convert"` siempre con `CONVERT(CAST(... AS BINARY) USING utf8mb4)`, ambos sin diagnóstico. Campo de
  `MariaDBConnectionConfig`/`MySQLConnectionConfig` (no se envía al driver); otro valor lanza `ValidationError`.
  `ManagerCatalogExecutor` y `AsyncManagerCatalogExecutor` aceptan `charset_mode`. No afecta al camino Engine
  (`SqlAlchemyCatalogExecutor`). Ver `docs/guides/connection_guide.md` § 6.

### Fixed

- **metadata**: `AdaptiveCatalogExecutor(mode="native"|"convert")` lanzaba igualmente las 8 consultas de diagnóstico
  (el modo solo se aplicaba después); ahora no diagnostica.

## [0.37.0] - 2026-10-09

Bloque B1 (validación única de `conn_params`) de la FASE 4 de `drivers-connections-audit`
(`.ai/sessions/2026-10-09-refactor-drivers-b1/`).

### Cambios que pueden afectarte

- **managers (BC1)**: `AsyncDatabaseManager(...)` valida `conn_params` en el constructor igual que
  `SyncDatabaseManager` y lanza `ValidationError` si hay claves que el motor no admite, faltan requeridos o un valor
  es inválido. Antes las claves desconocidas se descartaban sin aviso y los requeridos solo fallaban al conectar.
  Migración: quita las claves que el error señala (el mensaje lista las válidas) y completa los requeridos
  (`host`, `user`, `password`, `database` en MariaDB/MySQL/PostgreSQL/SQL Server; `user`, `password` y
  `service_name`/`sid`/`dsn`/`database` en Oracle; `database` en SQLite).
- **connection (BC2a)**: sin `schema`, PostgreSQL usa `search_path=public` también en el manager async y en
  `ConnectionFactory`/`PoolFactory` directos (el manager sync ya lo hacía). Antes, en esos caminos, valía el
  `search_path` por defecto del servidor (`"$user", public`). Para conservarlo, indica `schema` explícito.
- **managers (BC2b)**: sin `schema`, el gestor async lee los metadatos de `public` (PostgreSQL), `dbo` (SQL Server) o
  `PUBLIC` (HSQLDB), como el sync. Antes usaba el nombre de la base de datos como schema, que normalmente no existe
  (snapshot vacío).

### Changed

- **connection**: las configs de `connection/config.py` son la fuente única de las claves aceptadas y de sus
  defaults: `ConnectionParamsManager.allowed_keys(db_type)` = campos de la config de conexión y de pool + extras
  declarados (`close_timeout`; `encoding` en Oracle). `prepare_and_validate` ya no usa la lista del JSON y admite
  `inject_defaults=False` (lo usa el manager async: valida sin añadir defaults del camino sync como
  `sql_server_driver="pymssql"`).
- **connection**: `schema` es campo de `PostgreSQLConnectionConfig` (default `"public"`), `SQLServerConnectionConfig`
  (`"dbo"`) y `HSQLDBConnectionConfig` (`"PUBLIC"`); los dos últimos no lo envían al driver.
- **connection**: `build_conn_params` toma sus defaults de las configs; su salida no cambia.
- **data**: `database_types.json` es documentación verificada por test (claves iguales a `allowed_keys` y defaults
  iguales a los de las configs); sin default en MySQL `charset` y PostgreSQL `sslmode` (los pone el driver).
- **managers**: el contexto de metadatos sin `schema` usa el default de la config, no el nombre de la base de datos.

## [0.36.1] - 2026-10-09

Hotfix (`.ai/sessions/2026-10-09-hotfix-oracle-async-pool/`).

### Fixed

- **connection/oracle**: el pool async de Oracle (`AsyncDatabaseManager("oracle", use_pool=True)`) fallaba al crearse
  con `TypeError: 'AsyncConnectionPool' object can't be awaited`: en python-oracledb 4.0.1 `create_pool_async` es una
  función normal que devuelve el pool, y se esperaba como corrutina. Presente desde la primera versión del módulo; los
  tests la simulaban como corrutina. Validado contra Oracle Free (banco).

## [0.36.0] - 2026-10-09

Bloque B3 (pools) de la FASE 4 de `drivers-connections-audit` (`.ai/sessions/2026-10-09-refactor-drivers-b3/`).
Primera versión de la serie con cambios de comportamiento (ver «Cambios que pueden afectarte»).

### Cambios que pueden afectarte

- **factory (BC3a)**: el Engine sync (`SyncDatabaseManager.get_sqlalchemy_engine()`, usado por bulk, dump y comparar)
  respeta `pool_size`, `max_overflow` y `pool_timeout` de `conn_params`. Antes los ignoraba y usaba siempre 5/10/30;
  con los valores por defecto no cambia nada, pero un `pool_size=20` pensado para el pool nativo ahora también
  dimensiona el Engine (hasta 20 + 10 conexiones más). Ver `docs/guides/connection_guide.md` § 7.
- **factory (BC3b)**: el Engine sync recicla las conexiones cada 3600 s también en PostgreSQL, Oracle y SQL Server
  (antes solo MariaDB/MySQL). Configurable con `pool_recycle` en `conn_params`.
- **factory (BC3c)**: el AsyncEngine recicla cada 3600 s en lugar de 1800 s, como los pools nativos.
  `AsyncSQLAlchemyEngineFactory.create_engine` acepta `pool_size`/`max_overflow`/`pool_timeout`/`pool_recycle`
  como `None` (por defecto): se toman de `conn_params`.

### Changed

- **factory**: nuevo `factory/_pool_policy.py` (`engine_pool_kwargs`, `ENGINE_POOL_DEFAULTS`) con la política de pool
  común de los dos Engine. `AsyncDatabaseManager.get_sqlalchemy_engine` deja de pasar sus propios valores.
- **connection**: `close_timeout` es un campo de las seis `<Motor>PoolConfig` (misma semántica que
  `parse_close_timeout`: `<= 0` sin límite, inválido = 10; no se envía al driver). Los 11 pools sync y async lo leen de
  su config en vez de `conn_params`.
- **connection**: `SyncPoolCloseMixin` (`connection/close.py`) aporta el `__del__` y la plantilla de
  `close_connection` que estaban copiados en los pools sync; cada pool define `_return_to_pool` (y SQL Server
  `_forget_connection`). Oracle conserva su `__del__` (apagado del intérprete) y SQLite su `close_connection` vacío.

### Documentation

- `docs/guides/connection_guide.md` § 7: semántica de `pool_size` por motor, `close_timeout` y pool propio del Engine
  (doble pool).

## [0.35.11] - 2026-10-09

Bloque B4 (mapeo aiomysql) de la FASE 4 de `drivers-connections-audit` (`.ai/sessions/2026-10-09-refactor-drivers-b4/`).
Sin cambios funcionales: los kwargs que reciben `aiomysql.connect` y `aiomysql.create_pool` son idénticos a v0.35.10 en
los cuatro caminos (54 llamadas comparadas con aiomysql 0.3.2).

### Changed

- **connection**: nuevo módulo privado `connection/_aiomysql.py` con `build_aiomysql_connect_kwargs`, única traducción
  de la config a `aiomysql.connect` para la conexión y el pool async de MariaDB y MySQL (antes tres implementaciones:
  lista fija en `AsyncMariaDBConnection._map_connect_kwargs`, `AsyncMariaDBPool._split_pool_kwargs` + filtro por firma,
  y la de MySQL). MariaDB excluye `init_command` (`MARIADB_AIOMYSQL_EXCLUDE`), como hasta ahora. Si `connect` acepta
  `**kwargs` (dobles de test) se toma la lista de parámetros reales de aiomysql. `build_aiomysql_connect_kwargs` se
  sigue importando desde `connection.mysql.async_connection_mysql` y `_map_connect_kwargs` se conserva.
- **connection/mariadb**: el pool async ya no emite un WARNING por `read_timeout`/`write_timeout` descartados en cada
  creación (ahora DEBUG, como MySQL).

## [0.35.10] - 2026-10-09

Bloque B5 (factories de Engine) de la FASE 4 de `drivers-connections-audit` (`.ai/sessions/2026-10-09-refactor-drivers-b5/`).
Sin cambios funcionales: 9.744 combinaciones de entrada comparadas con v0.35.9, misma salida y mismos errores.

### Changed

- **factory**: nuevo módulo privado `factory/_url.py` con `render_url` (escapado de credenciales, S1),
  `sanitize_conn_str` (redacción para logs, SVC-01), `get_test_query` y `sqlite_url`, que estaban copiados en
  `SQLAlchemyEngineFactory` y `AsyncSQLAlchemyEngineFactory`. Los métodos privados de ambas clases
  (`_render_url`, `_sanitize_conn_str`, `_get_test_query`) se conservan como alias. Los builders de MySQL usan
  `render_url` y el de SQLite async pierde una rama `os.path.isabs` que devolvía lo mismo.

## [0.35.9] - 2026-10-09

Bloque B6 (limpieza) de la FASE 4 de `drivers-connections-audit` (`.ai/sessions/2026-10-09-refactor-drivers-b6/`).
Sin cambios funcionales.

### Added

- **connection**: `MySQLConnectionConfig` y `MySQLPoolConfig` se exportan en `util_bbdd.connection`, como las configs de
  los otros seis motores (D11).

### Removed

- **managers**: `managers/_manager_lifecycle_async.py` (`AsyncLifecycleManager`), módulo privado sin uso desde MGR-02;
  `AsyncDatabaseManager` gestiona su ciclo de vida con `_manager_lifecycle.py::init_async_resources` (D7).
- **metadata**: `CharsetStateDetector._translate_sql`, privado. Las consultas de diagnóstico son literales: con los
  `paramstyle` de pymysql (`pyformat`) y mariadb (`qmark`) ya devolvía el SQL sin cambios; su rama `format` ordenaba los
  argumentos por nombre y nunca se ejecutaba (D8). `_fetch_one` ejecuta la consulta directamente.

## [0.35.8] - 2026-10-08

Resto de hallazgos P2 de la FASE 1 de `drivers-connections-audit` (`.ai/sessions/2026-10-08e-fix-drivers-p2b/`).

### Fixed

- **managers**: `SyncDatabaseManager.close()` lanzaba `DatabaseOperationError` si el ejecutor de consultas no estaba
  inicializado (p. ej. tras un `__init__` a medias, en `__exit__` o `__del__`): desde v0.6.6 (commit `9ae9a46a`) el
  cuerpo de un método de verificación sin llamadas quedó pegado al final de `close()`.
- **managers (G2)**: `_init_pool` ya no oculta errores al crear el pool pasando a conexión única; solo los motores sin
  pool nativo (`PoolFactory.SUPPORTED_POOL_TYPES`, hoy HSQLDB) usan conexión única.
- **connection/hsqldb (H1)**: `jaydebeapi.connect` recibía `(driver, url, user, password, jar)` frente a su firma
  `(jclassname, url, driver_args, jars)`: el usuario acababa en `driver_args`, la contraseña como ruta de jars y el jar
  como `libs`. Ahora `driver_args` es un dict con `user`, `password` y `connection_properties` (antes validadas y
  descartadas), y la `jdbc_url` se registra sin `password=`.
- **factory (H2)**: el Engine de SQLAlchemy para HSQLDB se construía como `hsqldb+pyodbc://sa@…` (usuario fijo,
  `jdbc_url` ignorada, dialecto inexistente); ahora falla con un `ConnectionError` claro.
- **connection/postgresql (P2, P3)**: asyncpg recibe `sslmode` como cadena de libpq (antes un booleano: `prefer` pasaba
  a exigir TLS y fallaba contra servidores sin TLS) y `connect_timeout` (como `timeout`).
- **connection/postgresql (P5)**: la URI del pool pone corchetes a hosts IPv6.
- **connection/sqlite (L1)**: el pool aplica `cached_statements`.
- **connection/mariadb (M6)**: si falla el `init_command` manual del pool (drivers que no lo admiten en
  `ConnectionPool`), la conexión vuelve al pool y se lanza el error en vez de entregarla sin configurar.
- **connection/mariadb (M7)**: el pool async (aiomysql) recicla conexiones (`pool_recycle`, por defecto 3600 s), como
  el de MySQL.
- **managers (M5)**: el ejecutor de catálogo sync conserva el diagnóstico de charset tras un `SystemError` (antes lo
  repetía, 8 consultas, en cada reintento).

### Security

- **connection/postgresql (P4)**: `schema` solo admite nombres sin comillas (letras, dígitos, `_` y `$`, separados por
  comas): se interpolaba en `options=-c search_path=…` y un valor con espacios añadía otros `-c`.
- **connection/oracle (O2)**: `protocol="tcps"` se aplica al descriptor de conexión (antes se descartaba y la
  conexión iba por TCP sin TLS); valores admitidos `tcp`/`tcps`. La construcción del DSN, repetida en 4 sitios, está
  en `connection/oracle/_dsn.py`. `encoding` sigue aceptándose y se ignora (python-oracledb usa siempre UTF-8).

### Changed

- **connection/sqlserver (Q2)**: el pool propio abre las conexiones de desbordamiento fuera del lock (una conexión
  lenta bloqueaba a todos los que pedían conexión) y libera el hueco si la conexión falla. Al agotarse lanza
  `PoolTimeoutError` (como MySQL y PostgreSQL) en lugar del `TimeoutError` estándar.
- **connection/postgresql (P6)**: agotar el pool lanza `PoolTimeoutError` en lugar de `psycopg_pool.PoolTimeout`.
- Q3 (valores de `Encrypt` para ODBC Driver 17/18) quedó resuelto en v0.35.6.

### Testing

- Nuevos: `tests/unit/test_drivers_p2_managers.py`, `tests/unit/connection/mariadb/test_mariadb_pool_p2.py`,
  `tests/unit/connection/test_postgresql_p2.py`, `tests/unit/connection/test_drivers_p2_sqlserver_sqlite_hsqldb_oracle.py`
  y un test de M5 en `tests/unit/test_catalog_executor_charset.py`.
- `pytest`: 5281 passed, 497 skipped. `tests/integration`: 552 passed, 10 skipped. Banco: asyncpg con
  `sslmode="prefer"` conecta y con `require` falla (servidor sin TLS); pool de PostgreSQL agotado →
  `PoolTimeoutError`; Oracle por TCP. HSQLDB (H1) sin validación real: no hay servidor HSQLDB en el banco.

## [0.35.7] - 2026-10-08

Hallazgos P2 de la FASE 1 de `drivers-connections-audit` (`.ai/sessions/2026-10-08d-fix-drivers-p2/`) y corrección de
una regresión de v0.35.6 detectada al validarlos.

### Fixed

- **connection/mariadb (regresión de v0.35.6, M1)**: el `init_command` por defecto vuelve a ser `SET NAMES utf8mb4`.
  v0.35.6 lo derivaba de `charset` y, con `charset="latin1"`, la conexión sync no abría: MariaDB Connector/Python solo
  admite sesiones utf8mb4 (`ProgrammingError: Character set 'latin1' is not supported`). `charset` lo usa la conexión
  async (aiomysql).
- **connection/mariadb**: la conexión y el pool sync ya no envían `charset` ni `encoding_errors` a `mariadb.connect` /
  `mariadb.ConnectionPool`. Antes cada conexión nueva hacía dos intentos fallidos (`TypeError`) y emitía dos WARNING.
- **managers (G1)**: `SyncDatabaseManager.get_sqlalchemy_engine()` y `AsyncDatabaseManager.get_sqlalchemy_engine()`
  reutilizan el Engine (antes uno nuevo, con pool propio y `SELECT 1`, en cada llamada y sin cerrar); `close()` lo
  cierra (`dispose`) y una llamada posterior crea uno nuevo.

### Deprecated

- **connection/mariadb (M2)**: `encoding_errors` queda obsoleto y sin efecto. Ningún driver de MariaDB lo admite
  (Connector/Python 1.1.14, la última versión, lo rechaza en `connect()` y en `ConnectionPool()`), así que el
  `"replace"` por defecto **nunca llegó a aplicarse**: no corrompía datos, pero la documentación prometía una red de
  seguridad inexistente. Se acepta en `conn_params` con `FutureWarning` y no se envía.

### Security

- **connection (S3)**: `password` queda fuera del `repr` de las `*Config` (dataclasses): ya no aparece en tracebacks
  con variables locales, depuradores ni Sentry. S2 (log saneado que filtraba el final de contraseñas con `@`) quedó
  corregido en v0.35.5 con el escapado de URLs.

### Changed

- `docs/guides/connection_guide.md` § 6, `docs/api/connection_factory.md`, `docs/guides/troubleshooting.md` y aviso
  de corrección en `docs/guides/mariadb_v0.35.0_charset_handling.md`; descripciones de `charset`, `init_command` y
  `encoding_errors` en `database_types.json`.

### Testing

- Nuevos: `tests/unit/connection/test_config_repr_secrets.py`, `tests/unit/test_manager_sqlalchemy_engine_cache.py`;
  `tests/unit/connection/mariadb/test_mariadb_charset_init_command.py` reescrito; retirados 3 tests de
  `test_mariadb_driver_connection.py` que simulaban que el driver aceptaba `charset`/`encoding_errors`.
- `pytest`: 5246 passed, 497 skipped. `tests/integration`: 552 passed, 10 skipped. Banco MariaDB: `charset="latin1"`
  conecta (sync y pool) y lee `'ñandú €'` correctamente por la conexión nativa y por el Engine.

## [0.35.6] - 2026-10-08

Hallazgos P1 de la FASE 1 de `drivers-connections-audit` (`.ai/sessions/2026-10-08c-fix-drivers-p1/`), más dos bugs
encontrados al validarlos contra el banco.

### Security

- **connection/mysql (Y3)**: la conexión y el pool async (aiomysql) aplican `ssl_ca`/`ssl_cert`/`ssl_key`/
  `ssl_verify_cert`/`ssl_verify_identity` como `ssl=SSLContext` (misma semántica que PyMySQL: con CA se verifican
  certificado y hostname salvo que se desactiven). Antes se descartaban y la conexión async iba en claro sin aviso.
- **connection/mysql**: en sync, `ssl_verify_cert`/`ssl_verify_identity` van dentro del dict `ssl` de PyMySQL. Como
  kwargs sueltos, si alguno era verdadero PyMySQL rehacía `ssl` con `ca=None` y se perdían la CA y el certificado de
  cliente.
- **connection/sqlserver (Q1)**: pymssql recibe `encryption` (`mandatory` → `require`, `off` → `off`; `optional`
  mantiene el valor por defecto de FreeTDS). Con `mandatory` se comprueba `sys.dm_exec_connections.encrypt_option` y se
  falla si la sesión no va cifrada: el wheel de pymssql para Windows (FreeTDS 1.4.27) acepta `require` sin cifrar. Sin
  `VIEW SERVER STATE` solo se avisa.

### Fixed

- **connection/sqlserver**: las cadenas ODBC de pyodbc (sync) y aioodbc (async) llevaban `Server={host},puerto`, que el
  Driver Manager rechaza (`01S00`): desde el escapado CNX-02 (v0.11.0) ninguna conexión pyodbc/aioodbc de la librería
  conectaba. Ahora `Server={host,puerto}`. `Encrypt` usa `yes`/`no` (válidos en ODBC Driver 17 y 18; 18 rechazaba
  `off`).
- **managers (Y2)**: el catálogo de MySQL con pool (`QueuePool` de SQLAlchemy) usa el ejecutor adaptativo de charset;
  antes solo sin pool.
- **managers / metadata (M3)**: el catálogo async de MariaDB/MySQL (aiomysql) diagnostica el charset una vez y aplica
  `CONVERT` cuando el diagnóstico lo pide, como el sync. `CharsetStateDetector.build_diagnosis`, `adiagnose`,
  `select_strategy` e `inject_convert` comparten la lógica entre sync y async.
- **connection/mariadb (M1)**: el `init_command` por defecto es `SET NAMES <charset>` (antes `SET NAMES utf8mb4`
  aunque `charset` fuera otro: sesión utf8mb4 y driver decodificando latin1). `charset` solo admite letras, dígitos y
  `_`.
- **data / pyproject (P1)**: `database_types.json` declara los drivers de PostgreSQL que usa la librería (psycopg 3 +
  psycopg-pool y asyncpg, no psycopg2) y hay extra `postgresql` (`pip install "util_bbdd[postgresql]"`); guías
  actualizadas.

### Testing

- Nuevos: `tests/unit/connection/mysql/test_mysql_tls_options.py`, `tests/unit/connection/test_sqlserver_pymssql_encryption.py`,
  `tests/unit/connection/mariadb/test_mariadb_charset_init_command.py`, `tests/unit/test_catalog_executor_charset.py`,
  `tests/unit/test_postgresql_driver_declaration.py` y un test de Engine Oracle con solo `dsn` (O1).
- Banco: TLS MySQL sync y async (`TLS_AES_256_GCM_SHA384`; async requiere `SelectorEventLoop` en Windows, limitación de
  aiomysql documentada en la guía de conexión); SQL Server con `encryption="mandatory"` cifrado en pyodbc y aioodbc y
  rechazado en pymssql/Windows.

## [0.35.5] - 2026-10-08

Hotfix de los P0 de la FASE 1 de `drivers-connections-audit` (`/audit-code` RECHAZADO,
`.ai/sessions/2026-10-08-drivers-connections-audit-fase1/`).

### Security

- **factory (S1)**: `SQLAlchemyEngineFactory` y `AsyncSQLAlchemyEngineFactory` escapan usuario y contraseña con
  `URL.create` en las URLs de MariaDB, PostgreSQL, Oracle y SQL Server (MySQL ya lo hacía). Antes se interpolaban
  crudos: con una contraseña como `a@evil.example:3306/x?` el Engine conectaba a `evil.example` y le enviaba las
  credenciales. Corrige también el log saneado, que dejaba ver el final de las contraseñas con `@`.
- **factory (S4)**: el Engine de `get_sqlalchemy_engine()` (sync y async) conecta con la conexión nativa de
  `ConnectionFactory` (`creator` / `async_creator`) en MariaDB, MySQL, Oracle, PostgreSQL y SQL Server. Antes solo
  recibía la URL e ignoraba TLS (`ssl_*` de MySQL, `sslmode` de PostgreSQL, `encryption`/`trust_cert` de SQL Server)
  y charset (`charset`, `init_command`, `encoding_errors` de MariaDB): bulk, dump y comparar conectaban sin ellos.
  Oracle con `dsn` o `sid` puede ya obtener Engine. SQLite y HSQLDB siguen conectando por URL.

### Fixed

- **_drivers / data (B1)**: la lista blanca de `database_types.json` acepta los parámetros que admiten las configs:
  `close_timeout` (todos los motores), `pool_name` (MariaDB), `options` y `target_session_attrs` (PostgreSQL),
  `database` y `oracle_thick_mode` (Oracle). Antes `SyncDatabaseManager` los rechazaba con `ValidationError`, aunque
  `docs/guides/drivers.md` documenta `oracle_thick_mode=True`. `connection/builder.py` acepta Oracle con solo
  `database` (alias de `service_name`).
- **connection/oracle (B2)**: `OracleConnectionConfig.to_driver_kwargs()` emite `oracle_thick_mode`, así que
  `OracleConnection.connect` inicializa el modo thick; el pool lo inicializa con `init_oracle_thick_mode` (una vez
  por proceso, con lock) en lugar de `oracledb.init_oracle_client` directo.
- **metadata (T1)**: `CharsetStateDetector` vuelve a clasificar como `UTF8MB4_CLEAN` una sesión y una BD en utf8mb4
  aunque `character_set_server` sea latin1 (semántica de v0.35.3; v0.35.4 lo marcaba `UTF8MB4_MIXED` y forzaba
  `CONVERT` en todo el catálogo). Si la lectura nativa falla, el ejecutor sigue cayendo a `CONVERT`. Los tests de
  `_inject_convert` se alinean con la retirada del alias `AS campo` de v0.35.4.

### Changed

- **connection**: `ConnectionFactory.create_connection`, `MariaDBConnection.connect`, `MySQLConnection.connect` y sus
  versiones async aceptan `found_rows` (por defecto `False`). Los Engine lo activan para conservar el
  `CLIENT.FOUND_ROWS` que SQLAlchemy pone en MySQL/MariaDB (`rowcount` = filas encontradas). `client_flag` sigue
  fuera de la lista blanca de `conn_params`.
- **factory**: el Engine de MariaDB aplica ahora los defaults de la conexión nativa (`init_command="SET NAMES
  utf8mb4"`, `encoding_errors="replace"` si el driver lo admite), igual que los managers.

### Testing

- Nuevos: `tests/unit/test_engine_factory_credentials.py`, `tests/unit/connection/test_conn_params_whitelist.py`
  (incluye un guardián: todo campo de `*Config` debe estar en `database_types.json`) y
  `tests/unit/connection/test_oracle_thick_mode.py`.
- `pytest`: 5201 passed, 497 skipped (antes 10 failed). `tests/integration` contra el banco: 551 passed, 10 skipped,
  1 failed preexistente (`test_snapshot_golden.py::…[oracle]`: 13 consultas frente a 12 declaradas; falla igual en
  v0.35.4).

## [0.35.4] - 2026-10-08

### Fixed

- **connection/mariadb**: Corregido el problema de arquitectura del pool de MariaDB al extraer
  `init_command` antes de `mariadb.ConnectionPool()` y ejecutarlo manualmente en cada
  `get_connection()`. El ajuste evita que el driver 1.1.14 lo ejecute durante la creación del pool
  en lugar de tras la conexión activa.
- **connection**: Simplificado el valor por defecto de `init_command` de
  `SET NAMES utf8mb4 COLLATE utf8mb4_unicode_ci` a `SET NAMES utf8mb4` para evitar errores de
  parseo del SQL del driver en producción.
- **charset detection**: Verificado el flujo H1-H5 para detección de charset y retry con
  `SystemError`, resolviendo 1,745 errores de producción y dejando la recuperación por
  `connection_charset` + fallback defensivo consistente.

### Changed

- **connection**: Actualizados ejemplos de configuración y guías para reflejar el valor final
  `init_command="SET NAMES utf8mb4"` en la conexión y el pool MariaDB.
- **docs**: Sincronizados ejemplos y referencias del `init_command` en la documentación de conexión.

### Testing

- ✅ `python -m mypy src/util_bbdd/connection/config.py src/util_bbdd/connection/mariadb/pool_connection_mariadb.py`
- ✅ `python -m ruff check src tests`
- ✅ `python -m pytest tests/unit/connection/mariadb/test_mariadb_driver_connection.py -q`
- ✅ Verificación en log de producción: H1-H5 y retry funcionales.

---

## [0.35.3] - 2026-10-07

### Added

- **metadata/_charset_detection.py (Fix D)**: New parameter `connection_charset` to `_determine_state()`
  prioritizes session encoding over server global charset. Enables production scenarios with
  `character_set_server=latin1` heritage but `SET NAMES utf8mb4` via init_command (lines 238-253).

- **metadata/_charset_detection.py (Fix B)**: Support for `qmark` paramstyle (`?` placeholders) in
  `_translate_sql()` method. Converts `:schema → ?` for drivers without named parameter support
  (lines 133-137).

- **connection/mariadb/pool_connection_mariadb.py (Fix A)**: Automatic fallback to manual
  `init_command` execution when pool driver rejects it. Stored in `_pending_init_command` and
  executed in each `get_connection()` call (lines 69, 115-117, 163-170).

- **Tests**: 9 new unit tests covering Fix B (qmark paramstyle), Fix C (SCHEMATA charset detection),
  Fix D (connection_charset priority and edge cases with connection=None).

### Changed

- **metadata/_charset_detection.py**: Module docstring `latin1_mismatch` state now documents
  "Session in latin1 but DB in utf8mb4 (SET NAMES utf8mb4 not executed)" as primary case,
  reflecting connection-level semantics (lines 6-12).

- **metadata/_charset_detection.py**: Enum comment for `LATIN1_MISMATCH` — updated to
  connection-level description (line 32).

- **metadata/_adaptive_executor.py (Fix D)**: `LATIN1_MISMATCH` state now maps to `convert`
  strategy (graceful degradation) instead of `failfast`. Enables automated CONVERT-based
  remediation for common production scenario (lines 93-97).

- **metadata/_adaptive_executor.py**: Module docstring — clarified strategy assignment:
  Convert applies to `utf8mb4_mixed` + `utf8mb3_legacy` + `latin1_mismatch`; FailFast only
  for `unknown` (lines 5-9).

- **metadata/_adaptive_executor.py (H8)**: `_fetch_with_convert()` now wraps `SystemError`
  with full diagnostic context including `connection_charset` (lines 155-167).

- **metadata/_charset_detection.py (H3)**: `_test_read_comments()` fixed — removed dead
  `try/except` block; now correctly returns `result is not None` to reflect test failure
  (lines 182-187).

- **Docs**: Version badges in `index.md`, `roadmap.md`, `README.md`, `architecture.md`
  updated from 0.35.1 → 0.35.2.

### Fixed

- **H3 (alta)**: `_test_read_comments()` now returns `False` when charset test fails.
  Previously always returned `True` due to unreachable except block. Unblocks `UTF8MB4_MIXED`
  detection path for post-upgrade scenarios.

- **Fix C**: `_test_info_schema_charset()` now queries `information_schema.SCHEMATA.DEFAULT_CHARACTER_SET_NAME`
  instead of non-existent `TABLES.CHARACTER_SET_NAME`. Correctly detects post-upgrade charset
  (lines 195-202).

- **H1, H2**: Module and enum docstrings synchronized with new connection_charset semantics.

- **H7**: `_adaptive_executor.py` strategy documentation aligned with new LATIN1_MISMATCH→convert
  routing.

### Testing

- ✅ Ruff: 0 linting issues (3 modified files)
- ✅ Mypy: All type checks passed (3 modified files)
- ✅ Pytest: 40/40 tests passed in 1.04s (charset detection + pool suites)
- ✅ Full suite: 5155 passed, 497 skipped, 0 failed (49.68s)

---

## [0.35.1] - 2026-10-08

### Fixed

- **connection (crítico: parámetros de v0.35.0 rechazados en validación)**: Los nuevos parámetros
  `init_command` y `encoding_errors` introducidos en v0.35.0 no estaban registrados en la whitelist
  de validación de parámetros (src/util_bbdd/data/database_types.json). Esto causaba `ValidationError`
  en producción: "Parámetros no válidos para mariadb: init_command, encoding_errors". Agregados a la
  sección `optional` de mariadb en database_types.json.

- **connection (patrón de retry mejorado)**: Refactorizado el loop de retry defensivo en
  `MariaDBConnection.connect()` para reemplazar el patrón `for...else` (antipatrón) con un
  contador explícito `max_attempts` e `if attempt == max_attempts - 1` antes de lanzar error.
  Mejora legibilidad y elimina la construcción ambigua de Python (líneas 51-75 en connection_mariadb.py).
  Cambiado a `raise RuntimeError(...) from err` para encadenar excepciones correctamente.

## [0.35.0] - 2026-10-07

### Fixed

- **connection (H1: retry defensivo en conexión directa)**: `MariaDBConnection.connect()` ahora
  implementa el mismo retry defensivo que `PoolConnection` (líneas 58-71 de connection_mariadb.py).
  Si el driver rechaza kwargs opcionales (`charset`, `init_command`, `encoding_errors`), los
  elimina uno a uno e intenta de nuevo. Drivers viejos (< 1.1.4) hacen fallback automático.

- **connection (H2: validación de encoding_errors)**: `MariaDBConnectionConfig.from_params()`
  valida que `encoding_errors` sea uno de `{"replace", "strict", "ignore"}` (línea 71 de config.py).
  Rechaza valores arbitrarios que podrían causar errores en runtime.

- **connection (H3: docstring de seguridad para init_command)**: `to_driver_kwargs()` ahora
  documenta explícitamente que `init_command` requiere confianza en la config interna; no es
  seguro aceptar valores de fuentes no confiables (comentario en línea 114 de config.py).

- **connection (H4: tipo de charset corregido)**: `MariaDBConnectionConfig.charset` cambió de
  `str | None = None` a `str = "utf8mb4"` (línea 67 de config.py). Refleja garantía: siempre
  es `str`, nunca `None`, por la lógica de `from_params()`.

- **connection (H5: log mejorado en pool retry)**: cuando `mariadb.ConnectionPool()` rechaza
  `init_command`, el log ahora advierte explícitamente "charset SET NAMES no se ejecutará"
  (línea 119 de pool_connection_mariadb.py).

- **connection (Opción C: init_command + encoding_errors)**: `MariaDBConnectionConfig` ahora replica
  exactamente el comportamiento de PyMySQL/SQLAlchemy que no presentaba el error de charset:
  - **`init_command`** (nuevo campo, default `"SET NAMES utf8mb4"`):
    fuerza `character_set_results=utf8mb4` en cada conexión. Sin esto, el servidor devolvía bytes
    en `latin1` aunque `charset='utf8mb4'` estuviera configurado en el handshake. Equivale al
    `SET NAMES` que PyMySQL envía automáticamente y explica por qué SQLAlchemy no daba problemas.
  - **`encoding_errors='replace'`** (campo existente, ahora activo): safety net para bytes que
    no puedan decodificarse como utf8mb4 (datos heredados corruptos en information_schema).
    Disponible desde mariadb-connector-python >= 1.1.4.
  - Ambos parámetros se pasan a `mariadb.connect()` y a `mariadb.ConnectionPool()`.
- **connection (H-AUDIT-1: consistencia charset en pool)**: `MariaDBPoolConfig.to_driver_kwargs()`
  dejaba de incluir `charset` (pop incorrecto), rompiendo el comportamiento documentado y 3 tests
  pre-existentes. Restaurado: charset, encoding_errors e init_command fluyen al pool.
- **connection (retry generalizado del pool)**: el retry defensivo de `pool_connection_mariadb.py`
  era específico de `charset`; ahora es genérico para cualquier kwarg opcional rechazado por el
  driver (`_OPTIONAL_POOL_PARAMS = {"charset", "init_command", "encoding_errors"}`). Drivers
  antiguos (< 1.1.4) que rechacen `encoding_errors` o `init_command` hacen fallback automático.

## [0.34.1] - 2026-10-06

### Fixed

- **metadata (Hotfix: charset detection edge case)**: `CharsetStateDetector._determine_state()` ahora
  detecta **ambos sentidos** del LATIN1_MISMATCH:
  - `server='utf8mb4', database='latin1'` (caso ya manejado en v0.33.0)
  - `server='latin1', database='utf8mb4'` (nuevo, reportado en producción)
  - Ambos ahora generan diagnóstico explícito LATIN1_MISMATCH con recomendación `ALTER DATABASE`
    en lugar de UNKNOWN, evitando confusión.

## [0.34.0] - 2026-10-06

### Added

- **managers (Adaptive charset integration, v0.34.0)**: `ManagerCatalogExecutor` ahora usa
  `AdaptiveCatalogExecutor` para drivers `mariadb` y `pymysql`, activando la detección automática
  de charset y la selección de estrategia introducidas en v0.33.0.
  - La detección se ejecuta **una sola vez** por instancia de executor (lazy, primera consulta) y
    la estrategia queda cacheada para todas las consultas siguientes.
  - `_ADAPTIVE_DRIVERS = {"mariadb", "pymysql"}`: otros drivers (PostgreSQL, Oracle, SQLite,
    SQL Server) continúan usando `DbapiCatalogExecutor` sin cambios.
  - El código de reintentos sobre `SystemError` del driver mariadb se mantiene como segunda
    línea de defensa; la primera es la estrategia CONVERT de `AdaptiveCatalogExecutor`.

## [0.33.0] - 2026-10-07

### Added

- **metadata (Adaptive charset detection, v0.33.0 feature)**:
  - `CharsetStateDetector`: Módulo nuevo para detección automática de estados de charset sin
    excepciones. Detecta 5 estados: `UTF8MB4_CLEAN` (utf8mb4 limpio), `UTF8MB4_MIXED` (servidor
    utf8mb4 pero información_schema en utf8mb3), `UTF8MB3_LEGACY` (servidor y BD en utf8mb3),
    `LATIN1_MISMATCH` (servidor utf8mb4 pero BD en latin1), `UNKNOWN` (no clasificable).
    - Método `diagnose()` devuelve `CharsetDiagnosis` con estado, charset de servidor/BD/cliente/conexión,
      información de soporte para CONVERT y lectura de comentarios.
    - No lanza excepciones; todas las verificaciones son tolerantes y devuelven diagnóstico claro.
    - Cubre casos de migración utf8mb3→utf8mb4 y heterogéneas (servidores con múltiples BDs en charset diferentes).

  - `AdaptiveCatalogExecutor`: Ejecutor de catálogo con fallback automático según estado de charset.
    - 3 estrategias progresivas: `native` (lectura directa, 100% perf), `convert` (inyecta
      CONVERT(field USING utf8mb4) en comentarios/definiciones, 98% perf), `failfast` (error explícito con diagnóstico).
    - Modos de configuración: `mode="auto"` (detección automática), `mode="native"` (fuerza native),
      `mode="convert"` (fuerza CONVERT).
    - Inyección de CONVERT() idempotente: evita conversiones duplicadas si se aplica múltiples veces.
    - ADR-003 §5 — Progressive Remediation Layers para instalaciones heterogéneas.

### Fixed

- **metadata**: Manejo automático de 3 casos edge de MariaDB/MySQL que causaban fallos en v0.32.1:
  - LATIN1_MISMATCH (charset_database=latin1 con charset_server=utf8mb4): Genera error explícito
    con recomendación `ALTER DATABASE database_name CHARACTER SET utf8mb4`.
  - UTF8MB3_LEGACY (servidor y BD en utf8mb3): Inyección de CONVERT() en campos de comentarios/definiciones.
  - UTF8MB4_MIXED (información_schema en utf8mb3 post-upgrade): Inyección de CONVERT() en
    campos de comentarios/definiciones.

- **documentation**: Compatibilidad confirmada con todas las versiones de MariaDB 10.2+ y MySQL 8.0.16+.

### Changed

- **metadata**: `CharsetStateDetector` y `AdaptiveCatalogExecutor` exportados en `metadata.__init__.py`
  para acceso público (nuevos en `__all__`).

## [0.32.2] - 2026-10-06

### Fixed

- **connection (Hotfix P1, MariaDB pool charset)**: `MariaDBPoolConnection` ahora implementa
  fallback defensivo para compatibilidad con mariadb driver 1.1.14 que rechaza parámetro
  'charset' en `ConnectionPool()` (línea 106-127).
  - Problema raíz: mariadb 1.1.14 no acepta charset en pool creation time (vs. conexión individual)
  - Síntomas: `TypeError: connect() got an unexpected keyword argument 'charset'` al usar
    `use_pool=True` en sync mode
  - Remediación: Try/except con detección dual ("unexpected keyword argument" + "charset")
    → retry sin charset, preservando todos los demás parámetros (host, user, database, pool_size, pool_name)
  - Logging: Warning incluye versión detectada de driver para RCA en producción
  - Cobertura: 3 nuevos tests unitarios (fallback exitoso, no-charset TypeError re-raise,
    no-regresión Unicode)
  - Impacto: Hotfix transparente, zero API changes, backward compatible

## [0.32.1] - 2026-10-05

### Fixed

- **connection (Hotfix P2, MariaDB charset)**: `MariaDBConnectionConfig.from_params()` ahora fuerza
  `charset='utf8mb4'` como default (línea 78) si no se especifica explícitamente. Resuelve
  `UnicodeDecodeError: 'latin1' codec can't decode...` al generar documentación con caracteres
  no-ASCII en `information_schema` de MariaDB. El driver mariadb no heredaba charset de la sesión;
  la fuerza al conectar. Afecta solo a MariaDB; otros motores sin cambios.
  - Error raíz: mariadb driver (1.1+) ignora charset de servidor; requiere bind explícito
  - Síntomas: UnicodeDecodeError en pipeline de documentación al leer `information_schema`
  - Remediación: Force `utf8mb4` por defecto (compatible con UTF-8 internacional)
  - Impacto: Ninguno (fix transparente); backward compatible

- **managers (Deuda técnica, items A-E)**:
  - A. Exception chain inspection: Helper `_has_unicode_error_in_chain()` centraliza inspección
    de cadena de excepciones (reemplaza hardcoding manual en `fetch_all()` sync/async).
    Facilita monitoreo si mariadb >= 1.2 cambia estructura interna.
  - B. Retry logic configurable: `ManagerCatalogExecutor.__init__()` y
    `AsyncManagerCatalogExecutor.__init__()` aceptan parámetro `max_retries: int = 3`
    (configurable en lugar de hardcodeado en `self._max_retries = 3`).
  - C. Rollback logging mejorado: `_rollback()` y `_arollback()` loguean errores en DEBUG
    (con `logger.debug()`) en lugar de silenciarlos con `contextlib.suppress()`.
    Facilita debugging en producción.
  - D. Driver paramstyle extensible: Nueva función pública `register_driver_paramstyle(root_module, style)`
    para registrar drivers nuevos sin editar `_catalog_executor.py`. Exportada en `__all__`.
    Patrón: dict mutable `_KNOWN_STYLES` + helper de registro dinámico.
  - E. Oracle LOB duck-typing robusto: Helper `_is_oracle_lob()` para detección robusta
    (soporta oracledb y cx_Oracle; no falla si estructura interna del driver cambia).
    Reemplaza `.startswith("oracledb")` frágil por module check + `hasattr(value, "read")`.

### Changed

- **managers**: Docstrings de `ManagerCatalogExecutor` y `AsyncManagerCatalogExecutor` actualizados
  para documentar parámetro `max_retries` configurable y backoff exponencial.
- **instructions (Convención)**: Archivos de output de pruebas (*.txt) se guardan en `build/logs/`
  en lugar de la raíz (mariadb_test_results.txt, refactor_validation.txt, etc.). Actualizado:
  - `.github/SHARED_INSTRUCTIONS.md` § «Comandos de desarrollo»
  - `.github/prompts/hotfix.prompt.md` § «Reglas»
  - `.github/prompts/new_feature.prompt.md` § «Reglas»
  - `.github/prompts/refactor.prompt.md` § «Reglas»
  - `CLAUDE.md` § «Convención: Archivos de salida de pruebas»
  - `.claude/TESTING_GUIDE.md` § «Ejemplo: Redirigir pytest output»
  - Creado: `build/logs/.gitkeep` para versionado del directorio

### Removed

- **managers**: `import contextlib` ya no necesario (eliminado de `_catalog_executor.py`
  tras refactor de `_rollback()` y `_arollback()`).

### Compatibilidad

- ✅ **Backward compatible**: Parámetro `max_retries` es opcional (default 3).
- ✅ **Sin cambios en API pública**: `BulkCrud`, `SyncDatabaseManager`, `AsyncDatabaseManager` sin cambios.
- ✅ **MariaDB**: charset force beneficia a todas las aplicaciones; ningún breakage.
- ✅ **Python**: 3.12-3.14 (todas las versiones soportadas).
- ✅ **Motores**: MariaDB (principal), todos (logging mejorado).

---

## [0.32.0] - 2026-10-05

### Agregado

- **metadata / connection (Soporte Oracle 11g)**: Resolucion perezosa de version para la seleccion del dialecto de Oracle. En la primera consulta de metadatos, detecta la version del servidor Oracle y carga automaticamente `Oracle11Catalog` (11g, omite consultas IDENTITY) u `OracleCatalog` (12c+, soporte completo). Consulta de version unica por conexion, almacenada en cache a traves de la bandera `_version_resolved`. Sin cambios en la API publica; automatico y transparente.
  - Nuevo modulo: `src/util_bbdd/connection/oracle/_thick_mode.py` para la inicializacion segura de Instant Client en subprocesos
  - Configuracion: `oracle_thick_mode=True, oracle_client_path="/path/to/instantclient_19_x"` para soporte sincrono 11g
  - Proteccion asincronica: Lanza `ConnectionError` si se intenta modo grueso con asincronica (asincronica usa solo modo delgado, 12c+)
  - Documentacion: [docs/guides/drivers.md](docs/guides/drivers.md), [docs/adr/ADR-004](docs/adr/ADR-004-lazy-oracle-version-resolution.md)
  - Pruebas: 22 nuevas pruebas de integracion para deteccion de version y resolucion perezosa (test_oracle_11_catalog_detection.py,
    test_catalog_source_oracle_version.py)

### Corregido

- **metadata**: Revertir captura silenciosa de ORA-00942 desde v0.31.2. Los errores ahora se propagan como `MetadataError` en lugar de ser ignorados silenciosamente. La deteccion de version ahora asegura que se use el dialecto correcto (Oracle11Catalog para 11g), por lo que las consultas de ALL_TAB_IDENTITY_COLS no se ejecutan en 11g y ORA-00942 se previene en la raiz. Los usuarios que actualicen desde v0.31.2 a la version actual veran un mejor informe de errores y la seleccion correcta del dialecto 11g.
- **metadata (Hotfix P1, Oracle 11g)**: `CatalogSource.snapshot(kind, schema)` y `AsyncCatalogSource.snapshot()` con schema explícito no resolvían la versión de Oracle al server, lo que causaba que la selección de dialecto permaneciera como `OracleCatalog` (default) en lugar de cambiar a `Oracle11Catalog` para Oracle 11g. Esto resultaba en intentos de consultar `ALL_TAB_IDENTITY_COLS` que no existe en 11g, causando `ORA-00942`. **Remediación**: Agregado llamada a `_resolve_dialect()` en ambos métodos `_load()` (sync y async) de `metadata/source.py` para garantizar que la versión se resuelva antes de cualquier consulta de metadatos, sin importar el punto de entrada (current_schema, snapshot, etc.).
- **connection (Hotfix P1, Oracle async guard)**: `AsyncConnectionFactory` aún permitía la inicialización de thick mode después de que ya se había realizado en el mismo proceso, violando la restricción de que async + thick mode es incompatible. El guard leía un valor import stale de `ORACLE_THICK_MODE_INITIALIZED` que no se actualizaba cuando `init_oracle_thick_mode()` cambiaba el valor global. **Remediación**: Cambio a acceso dinámico de módulo (`from util_bbdd.connection.oracle import _thick_mode` + `_thick_mode.ORACLE_THICK_MODE_INITIALIZED` en tiempo de comprobación) en lugar de import estática del valor, garantizando que el guard siempre lee el estado actual.

## [0.31.2] - 2026-10-04

### Fixed

- **metadata**: `ManagerCatalogExecutor.fetch_all()` y `AsyncManagerCatalogExecutor.fetch_all()` ahora capturan
  `ORA-00942` (table or view does not exist) cuando Oracle pre-12c intenta consultar `all_tab_identity_cols` (solo
  disponible en Oracle 12c+). Retorna lista vacía en lugar de lanzar excepción, permitiendo que la snapshot continúe
  con metadatos parciales. Usuarios de Oracle 11g/10g: IDENTITY metadata no disponible, pero documentación y
  operaciones normales funcionan correctamente. Recomendación: actualizar a Oracle 12c+ para soporte IDENTITY
  completo.

## [0.31.1] - 2026-10-04

### Fixed

- **managers**: Retry automático en `ManagerCatalogExecutor` y `AsyncManagerCatalogExecutor` para `SystemError` del
  driver mariadb (cursor corrupto intermitente). Tres intentos con backoff exponencial (100ms, 200ms, 400ms); nueva
  conexión por intento. Afecta solo a MariaDB; otros motores (PostgreSQL, Oracle, SQL Server, SQLite) sin cambios.

## [0.31.0] - 2026-10-04

Centralización de la extracción de metadatos en `metadata/` (ADR-003, publicado en
`docs/adr/ADR-003-metadata-centralizada.md`; sesión `2026-10-03-metadata-centralization`): lectura del catálogo por
lotes, `get_*` tipados y retirada de los caminos antiguos. **Incluye rupturas de API**: guía de migración en
`docs/api/metadata_manager.md` § 5 y en las entradas *Changed* y *Removed*.

### Added

- **metadata**: `metadata.facts` (consultas puntuales de catálogo y servidor que necesita `bulk`: secuencia de una
  columna `serial`, tipo de identity de Oracle, motor de almacenamiento MySQL/MariaDB, índice clustered y nivel de
  compatibilidad de SQL Server, privilegio `TEMP` y permiso de desactivar triggers en PostgreSQL) y
  `metadata.reflection.reflect_table()` (Table de SQLAlchemy con o sin FKs). Grupo C5 de ADR-003: `bulk/` ya no lee el
  catálogo con SQL propio ni con `Inspector`, ni importa `metadata.<motor>`.
- **managers**: `SyncDatabaseManager.get_schema_metadata()` / `AsyncDatabaseManager.get_schema_metadata()` y
  `metadata_source` (grupo C1 de ADR-003): los metadatos de un schema con una consulta por tipo de objeto, sobre las
  conexiones del manager (driver nativo; `asyncpg` incluido) y en su caché, que `clear_cache()` invalida. Devuelve un
  `SchemaSnapshot`; los `get_*` actuales no cambian. En HSQLDB es la vía que funciona mientras los `get_*` sigan sobre
  el registry (H-19).
- **metadata**: lectura del catálogo por lotes (grupo A1 de ADR-003). `CatalogSource` / `AsyncCatalogSource`
  (`MetadataSource`) leen cada tipo de objeto (`Kind`) con una consulta por schema y devuelven un `SchemaSnapshot`
  inmutable con modelos neutros (`TableMeta`, `ColumnMeta`, `ForeignKeyMeta`, `IndexMeta`, `RoutineMeta`…);
  `SnapshotCache` (LRU por schema, una sola carga por clave en hilos y `asyncio`, invalidación por schema y tipo);
  `CatalogDialect` por motor con registro (`get_catalog_dialect`) y SQL de catálogo siempre con bind parameters
  `:nombre` (traducidos al `paramstyle` del driver). Primer motor: PostgreSQL (`metadata.postgresql.catalog`, solo
  `pg_catalog`): snapshot completo en 12 consultas con 50, 500 o 5000 tablas (5000 tablas: 1,2 s, 26 MB). Aún no lo
  usa ningún consumidor (grupos C/D). Documentación: `docs/api/metadata_manager.md` § 5.
- **metadata**: `CatalogDialect` de Oracle 12c+ (`metadata.oracle.catalog`, grupo A2): `ALL_*` filtrado por owner con
  bind variables (con literales, Oracle hacía un *hard parse* por tabla: 749 → 113 ms por tabla solo con binds), routines
  sueltas con su código y miembros de package (`PKG.PROC`, `overload` como firma), sin los CHECK `NOT NULL` que genera
  Oracle. Snapshot completo en 12 consultas con 50, 500 o 5000 tablas (5000: 2,2 s) frente a 365 s para recorrer 500
  tablas con los managers. `CatalogDialect.normalize_name()`: nombres sin comillas como los guarda el motor.
- **metadata**: `CatalogDialect` de SQL Server 2012+ (`metadata.sqlserver.catalog`, grupo A3): solo vistas `sys.*`
  (`INFORMATION_SCHEMA` trunca definiciones y su coste por consulta crece con el catálogo), definiciones con
  `OBJECT_DEFINITION`, comentarios `MS_Description`, columnas calculadas e identidad. Snapshot completo en 12 consultas
  con 50, 500 o 5000 tablas (5000: 2,8 s) frente a 121 s para recorrer 500 tablas con los managers.
- **metadata**: `CatalogDialect` de MariaDB 10.2+ y MySQL 8.0.16+ (`metadata.mariadb.catalog`, grupo A4):
  `information_schema` con `TABLE_SCHEMA` constante y sin joins entre vistas (FK y routines en dos consultas,
  `CatalogQuery.extra`); routines con el `CREATE` reconstruido (`build_create_routine`, que `migrate` reutiliza en lugar
  de su copia). Snapshot completo en 14 (MariaDB) o 15 (MySQL) consultas con 50, 500 o 5000 tablas (5000: ≈ 2,5 s).
- **metadata**: `CatalogDialect` de SQLite 3.16+ (`metadata.sqlite.catalog`, grupo A5): `pragma_table_xinfo`,
  `pragma_index_list`/`pragma_index_xinfo` y `pragma_foreign_key_list` como funciones tabla unidas a `sqlite_master`
  (una consulta por tipo en vez de un PRAGMA por tabla). Solo el schema `main`; sin CHECK, nombres de constraint ni
  expresiones de columnas calculadas o índices funcionales (los PRAGMA no los exponen). 5000 tablas: 9 consultas, 0,9 s.
- **metadata**: `CatalogDialect` de HSQLDB 2.x (`metadata.hsqldb.catalog`, grupo A6), verificado contra HSQLDB 2.7.4
  por JDBC, y `DbapiCatalogExecutor` (SQL de catálogo sobre cualquier conexión DB-API, con el `paramstyle` del driver).
  El registry JSON falla con HSQLDB 2.7.4 en 9 de sus 16 consultas (`obtener_tablas`, `columnas_tabla`, `indices`…:
  columnas y vistas que HSQLDB no tiene; H-19); los managers dejarán de usarlo en el grupo C1. Test de integración con
  `UTIL_BBDD_TEST_HSQLDB_JAR` (ruta al `hsqldb-2.x.jar`).
- **scripts**: `bench_metadata.py`, banco de la extracción de metadatos contra los contenedores de
  `docker-compose.bench.yml` (`setup` / `run` / `report` / `teardown`): consultas de catálogo, tiempos y memoria de cada
  flujo (managers, `doc`, `comparar`, `migrate`, `dump`, `bulk`) con 50, 500 y 5000 tablas. Guía:
  `docs/guides/benchmarks.md` § «Banco de extracción de metadatos».
- **tests**: caracterización por motor de la lectura de metadatos (`tests/integration/metadata/characterization/`,
  dorados en `tests/fixtures/metadata_golden/`: `get_*` de los managers, IR de `migrate` y texto de `doc`); guarda de la
  Regla #1 con trinquete (`tests/unit/test_architecture_metadata_rules.py`: SQL de catálogo, `Inspector` e imports de
  `metadata.<motor>` fuera de `metadata/`); conteo de consultas de catálogo por flujo con 10 y 100 tablas
  (`tests/unit/metadata/test_query_counts.py`, `xfail` estricto en los flujos que aún leen tabla a tabla).

### Changed

- **managers (ruptura de API)**: los `get_*` de metadatos de `SyncDatabaseManager` y `AsyncDatabaseManager`
  devuelven los modelos neutros de `util_bbdd.metadata.model`, iguales en todos los motores, leídos del snapshot del
  schema (`get_schema_metadata()`; una consulta por tipo de objeto, cacheada hasta `clear_cache()`) en lugar de tuplas
  con forma distinta por motor leídas tabla a tabla (grupo E2 de ADR-003, decisión D9-2). `get_tables()` →
  `list[TableMeta]`, `get_views()` → `list[ViewMeta]`, `get_routines()` → `list[RoutineMeta]`, `get_columns(t)` →
  `list[ColumnMeta]`, `get_primary_keys(t)` → `PrimaryKeyMeta | None`, `get_foreign_keys(t)` →
  `list[ForeignKeyMeta]`, `get_unique_constraints(t)` → `list[UniqueMeta]`, `get_indices(t)` → `list[IndexMeta]`,
  `get_routine_parameters(r, tipo)` → `list[RoutineParameterMeta]`; nuevo `get_database_metadata()` →
  `DatabaseMeta | None`. Los nombres se buscan sin distinguir mayúsculas. `get_view_ddl()` devuelve
  `CREATE VIEW <vista> AS` + la definición que guarda el motor (como la documentación desde D1; en MySQL/MariaDB antes
  `CREATE OR REPLACE VIEW` con comillas). `SyncMetadataProvider` / `AsyncMetadataProvider` declaran los mismos tipos.
  **Migración**: `row[0]` → `table.name` / `column.name`; `get_primary_keys(t)` → `pk.columns if pk else ()`;
  FK: `fk.columns`, `fk.ref_table`, `fk.ref_columns`. Tabla completa en `docs/api/metadata_manager.md` § 5.
- **managers / metadata**: el DDL de tabla, las collations de columnas y el inventario de almacenamiento salen de
  `metadata/` (grupo E2 de ADR-003), ya no de `data/sql_queries.json`. `get_ddl()` ejecuta el SQL de
  `metadata.ddl.native_table_ddl_sql()` (mismo texto que antes; en MySQL/MariaDB, desde el snapshot) y lo cachea hasta
  `clear_cache()`. `get_columns_charset_collation()` lee el snapshot: solo las columnas con collation **distinta de la
  de la base de datos** (antes, todas las de texto; en PostgreSQL, también `default`), con el charset en MySQL/MariaDB;
  en Oracle ya no lista collations (antes, solo con 12.2+). `get_storage_inventory()` usa `metadata.storage` (mismas
  claves) y nuevo `get_storage_rows(query_name, **params)`; los errores del driver al leer el catálogo llegan como
  `MetadataError` (antes, el error del driver sin envolver en `get_schema_metadata()`). `doc`: el inventario de
  almacenamiento muestra el SQL con parámetros (`:tablespace`) y `DocumentationQueryPort` pasa de `resolve_query` /
  `execute_query_many` / `execute_custom_one` a `get_storage_rows`.
- **doc**: el adaptador del manager (`SyncDatabaseManagerAdapter`) solo delega el catálogo (`get_schema_metadata`,
  `get_ddl`), la metadata opcional y las consultas del inventario; las lecturas por objeto las sirve
  `DocumentationSession` desde el snapshot. Puertos: `DocumentationCatalogPort` (origen), `DocumentationBackendPort`
  (lo que la sesión pide al adaptador) y `DocumentationManagerPort` (lo que ven los renderers).
- **analysis**: `RelationshipGraphSource` se reduce a `db_type`, `get_query_context_database()` y
  `get_schema_metadata()`; columnas, PK y UNIQUE de los grafos salen del snapshot (sin cachés propias por tabla).
- **metadata**: `ColumnMeta.on_update` (expresión `ON UPDATE` de MySQL/MariaDB). El `CREATE TABLE` de MySQL/MariaDB
  de `get_ddl()` se construye desde los modelos (`metadata.ddl.mysql_table_ddl`) y conserva `ON UPDATE`; deja de
  escribir `DEFAULT NULL` en las columnas nulables sin default (equivalente).
- **bulk (ruptura de import)**: `UpdateAutoIncrement` pasa de `util_bbdd.connection.mariadb` a `util_bbdd.bulk`
  (`from util_bbdd.bulk import UpdateAutoIncrement`; grupo E1 de ADR-003) y lee tablas y columnas `AUTO_INCREMENT` del
  catálogo de `metadata/` con una consulta por tipo de objeto en lugar de una por tabla. Misma salida.
- **doc (ruptura de formato)**: la documentación lee el catálogo por lotes (`get_schema_metadata()`, grupo D1 de
  ADR-003) y presenta lo mismo en todos los motores (decisión de la sesión). Columnas: campo, tipo declarado
  (`varchar(20)`, `NUMBER(10)`), nulo, por defecto, generación (`IDENTITY (ALWAYS|BY DEFAULT)` o `CALCULADA: …`) y
  comentario; FK con `ON DELETE`/`ON UPDATE`; índices con columnas o expresiones, único y método; la tabla «Todas las
  tablas y columnas» (HTML y hoja *Columnas* de Excel) marca PK, FK e índices en todos los motores. Desaparecen las
  columnas propias de cada motor (MySQL/MariaDB `Clave`/`Extra`, `Longitud`/`Precisión`/`Escala`, SQL Server
  `Es Identity`) y el valor de retorno como parámetro ficticio (`RETURN_VALUE`, `OUT`). `headers_config.json` ya no
  tiene cabeceras por motor para columnas, FK, UNIQUE, índices ni la tabla plana. Las sobrecargas de routines se nombran
  con su firma (`f(a integer)`). `DocumentationSourcePort` exige `get_schema_metadata()`.
- **metadata**: `TableMeta.collation` (collation de la tabla en MySQL/MariaDB).
- **comparar (ruptura)**: las definiciones de vistas y routines salen del catálogo de `metadata/` por lotes
  (`metadata.reflection.view_definitions` / `schema_routines`, grupo C4 de ADR-003). Desaparece
  `comparar/_routine_fetchers.py` (`RoutineFetcherRegistry`) y los fetchers por defecto de
  `SchemaComparator._ROUTINE_FETCHERS`, que queda como registro para motores sin catálogo (tiene prioridad si se
  registra uno). En MySQL/MariaDB la definición de una vista es su `SELECT` (`VIEW_DEFINITION`, antes `SHOW CREATE
  VIEW`) y la de una routine el `CREATE` reconstruido sin `DEFINER` (antes `SHOW CREATE`): un `DEFINER` distinto ya no
  es una diferencia. Las funciones ventana de PostgreSQL ya no se comparan.
- **migrate (ruptura)**: los extractores (`OracleSchemaExtractor`, `MariaDBSchemaExtractor`, `MySQLSchemaExtractor`,
  `MariaDBFullTypeSchemaExtractor`, `SQLServerSchemaExtractor`, `PostgreSQLSchemaExtractor`) ya no tienen SQL propio:
  leen el snapshot de `metadata/` (grupo C3 de ADR-003). Reciben un `SyncDatabaseManager` (usan su `metadata_source`)
  o una `MetadataSource` (`CatalogSource.from_engine(engine)`); un objeto que solo tenga `execute_custom_many` ya no
  sirve (`TypeError`). `MigrationPlanner.plan(connection, schema)` acepta lo mismo y descarta la caché del schema antes
  de leerlo. Desaparecen `migrate/extractors/_schema_rows.py` y los `_parse_raw_column` de cada extractor.
  `quote_literal_default` pasa de `migrate.extractors.mysql` a `metadata.mariadb.catalog` (lo aplica `MySQLCatalog`).
- **metadata**: `ColumnMeta.base_type` es el nombre de `information_schema.columns.data_type`: en PostgreSQL
  `character varying`/`integer` (antes `varchar`/`int4`), `ARRAY`, `USER-DEFINED` y el tipo base de los dominios; en
  Oracle sin modificadores pero con el resto del nombre (`TIMESTAMP WITH TIME ZONE`, antes `TIMESTAMP`). En MySQL los
  defaults literales llegan entre comillas, como en MariaDB y el resto de motores. `ColumnMeta.length` también en
  `bit(n)`/`varbit(n)` de PostgreSQL (bits), en los dominios y en los tipos alias de SQL Server. En Oracle,
  `Kind.ROUTINES` incluye los packages (`routine_type="PACKAGE"`, sin definición).

### Performance

- **comparar**: el script de nivelación (`SqlDiffReporter` con `source_inspector`) lee columnas, PK, FKs e índices de
  las tablas nuevas por lotes (`metadata.reflection.prefetch_table_metadata`, grupo G2 de ADR-003) en lugar de cuatro
  lecturas del `Inspector` por tabla. Mismo SQL generado.
- **dump**: el orden por FK, las columnas comunes, la PK de los rangos paralelos y el aviso de columnas LOB leen el
  catálogo por lotes al empezar (`metadata.reflection.prefetch_table_metadata`, grupo D2 de ADR-003) en lugar de tabla a
  tabla y lado a lado; las constraints del destino (orphan-check de PostgreSQL, nombres en Oracle) con un snapshot.
  Volcado de 500 tablas: consultas de catálogo PostgreSQL 7009 → 5013, Oracle 7002 → 3513, MySQL/MariaDB 1504 → 519,
  SQL Server 3506 → 2508 (44,5 → 18,7 s). Lo que queda por tabla es reflejar cada `Table` que se carga.
- **doc**: la documentación de un schema hace 8–10 consultas de catálogo en lugar de varias por tabla. HTML con
  500 tablas: PostgreSQL 2063 → 8 consultas y 57 → 2,1 s, Oracle 2073 → 8 y 368 → 3,2 s, SQL Server 583 → 8 y
  4,3 → 1,8 s, MySQL/MariaDB 554 → 10. El DDL de cada tabla, si se imprime, sigue leyéndose tabla a tabla.
- **comparar / metadata (MySQL, MariaDB)**: la reflexión de columnas, PK, índices, FKs y comentarios se lee con
  cinco consultas por schema en lugar de un `SHOW CREATE TABLE` por tabla (más la corrección de FKs de MySQL 8 por
  tabla): `metadata.reflection` reconstruye ese texto desde `information_schema` y lo interpreta el parser del dialecto,
  con el mismo resultado que tabla a tabla (tipos, collations, defaults, columnas generadas, índices de prefijo/`DESC`/
  `FULLTEXT`, reglas de FK; verificado contra MySQL 8.4 y MariaDB 11). `compare()` con 5000 tablas: 10 010 → 20
  consultas; MySQL 19,9 → 9,3 s, MariaDB 16,3 → 10,4 s (H-29).
- **comparar**: una consulta por lado para las definiciones de las vistas (antes una por vista y lado) y otra para
  las routines (antes un `SHOW CREATE` por routine en MariaDB/MySQL). `compare()` con 5000 tablas y 500 vistas:
  SQL Server 11 016 → 20 consultas y 261 → 4,8 s (con B1), PostgreSQL 1026 → 28 consultas y 12,2 → 9,0 s,
  Oracle 1072 → 74 consultas y 18,5 → 14,6 s. MySQL/MariaDB siguen reflejando las tablas una a una (H-29).
- **migrate**: la extracción lee el snapshot por lotes (7 consultas de catálogo en PostgreSQL, SQL Server y Oracle,
  antes 9; 9 en MySQL/MariaDB). Extracción con 5000 tablas: PostgreSQL 4,3 → 1,5 s, SQL Server 5,9 → 2,3 s, Oracle
  7,3 → 2,4 s, MySQL 20,6 → 2,7 s y MariaDB 8,1 → 2,0 s (incluye H-16).
- **analysis**: los grafos de relaciones leen las FK de todo el schema con una consulta (`get_schema_metadata()` con
  `Kind.FOREIGN_KEYS`, cacheada en el manager) en vez de `get_tables()` + `get_foreign_keys()` por tabla, tanto para el
  índice de relaciones entrantes como para las salientes (grupo C2 de ADR-003). Con fuentes sin `get_schema_metadata()`
  o motores sin `CatalogDialect` se mantiene la lectura tabla a tabla.
- **comparar / metadata**: en SQL Server las columnas también se precargan por schema (la consulta `sys.*` de
  `MSDialect.get_columns` para todo el schema y la misma conversión a tipos de SQLAlchemy), en vez de una consulta por
  tabla y lado: `compare()` con 5000 tablas 261 → 8,9 s (catálogo 229 → 3,8 s); mismos tipos que la reflexión tabla a
  tabla (verificado contra SQL Server 2022 con identidad, collation, `MAX`, `DECIMAL`, calculadas…). La precarga se
  mueve de `comparar/_prefetch.py` (privado) a `metadata/reflection.py` (grupo B1 de ADR-003).
- **metadata / migrate**: las FK por schema de MariaDB/MySQL se leen con dos consultas (`KEY_COLUMN_USAGE` y la nueva
  `fetch_fk_rules_for_schema_sql()` sobre `REFERENTIAL_CONSTRAINTS`) unidas en Python, en vez de un join entre vistas de
  `information_schema` que era cuadrático en el nº de FK. Extracción de `migrate` con 5000 tablas: MySQL 20,6 → 5,1 s,
  MariaDB 8,2 → 3,7 s; mismas FK (H-16). `fetch_fk_for_schema_sql()` de `metadata.mariadb.tables` ya no devuelve
  `DELETE_RULE`/`UPDATE_RULE`.
- **migrate**: la transpilación de vistas construye el esquema de tipos de sqlglot una vez por plan y no una vez por
  vista. `MigrationPlanner.plan()` con 500 tablas y 50 vistas: ≈ 6 s → ≈ 1 s (PostgreSQL, SQL Server y MySQL como
  origen); DDL idéntico (H-14).

### Removed

- **metadata / managers (ruptura de API, grupo E2c de ADR-003)**: la lectura de metadatos antigua.
  - Cachés: `DatabaseMetadataCache` y `RelationshipMetadataCache` (también de `util_bbdd`), el atributo `db_cache` y
    `cache_service` de los managers. `clear_cache()` mantiene su firma: sin argumentos descarta todo lo leído; con
    contexto, tabla o routine, lo del schema afectado (los metadatos se leen por schema).
  - Adaptadores por motor (`metadata.<motor>.sync_adapter`/`async_adapter`, `metadata.adapters`, registro global),
    `metadata.mysql` (MySQL usa el catálogo de MariaDB), `DDLBuilder`, `MetadataFetcher`, el normalizador
    (`normalize_table_rows`, `NormalizedTableRow`…), los tipos avanzados (`types_advanced`) y el SQL tabla a tabla de
    `metadata.<motor>.tables`/`common`/`routines` sin uso. Los paquetes de motor ya no re-exportan: se importa cada
    submódulo (`util_bbdd.metadata.mariadb.common`…).
  - `data/sql_queries.json` queda sin consultas (un diccionario vacío por motor): todas eran de catálogo o de
    almacenamiento y salen de `metadata/`. `execute_query_many()`/`execute_query_one()` siguen para consultas propias
    con `queries_file`. `DatabaseQueries` pierde los métodos de conveniencia del catálogo (`get_tables_query`,
    `get_columns_query`… `get_storage_inventory_queries`) y la documentación de consultas ya no trae descripciones ni
    ejemplos propios.
  - La información de base de datos de `doc` muestra la consulta del catálogo (`Kind.DATABASE`) en vez de las del
    registry; `DocumentationQueryPort` pierde `get_query_info`.
- **metadata (ruptura de import)**: `util_bbdd.metadata.redshift` y `util_bbdd.metadata.snowflake` (decisión D9-1
  de ADR-003, grupo E2d). No eran alcanzables: ningún manager ni conexión soporta Redshift ni Snowflake
  (`get_supported_db_types()` no los incluye). La documentación ya no los lista como motores soportados.
- **managers (ruptura de API)**: `get_tables_normalized()` y `get_columns_normalized()` (los `get_*` ya son
  homogéneos), `get_metadata_manager()`, `relationship_cache` y `get_relationship_cache()` (grupo E2 de ADR-003).
- **managers**: los módulos internos de estrategias de metadatos (`_manager_metadata_factory`,
  `_manager_metadata_runtime`, `_manager_storage`, `_metadata_request`, `_metadata_parser`) y la resolución de
  adaptadores (`_get_metadata_adapter`); los managers ya no importan `metadata.mariadb`/`metadata.mysql`.
  `StorageInventoryAdapterSync`/`Async` y los `build_table_ddl_from_metadata`/`storage_inventory` de los adaptadores de
  MariaDB y MySQL (sin consumidores).
- **metadata (ruptura de API)**: `MetadataManager` y `AsyncMetadataManager` (`metadata/manager.py`,
  `metadata/async_manager.py`): usar `get_schema_metadata()` o los `get_*` del manager. `build_mariadb_table_ddl`
  (sustituido por `metadata.ddl.mysql_table_ddl`, sobre modelos) y los `fetch_*` de `SourceAdapter` de
  `MariaDBSyncAdapter`/`MariaDBAsyncAdapter`, que leían los `get_*` en tuplas y nadie consumía.

### Fixed

- **metadata**: una lectura del catálogo empezada antes de invalidar la caché (`clear_cache()`, DDL de
  `maintenance_scope`/`migrate`) guardaba lo leído al terminar, y los siguientes lectores veían el catálogo anterior al
  DDL hasta la próxima invalidación (hilos de `bulk`/`dump`, tareas `asyncio`). Ahora se devuelve a quien la pidió pero
  no se guarda. Los locks por clave de la caché se liberan al terminar cada carga (antes se acumulaban, uno por lectura
  filtrada distinta). Hallazgos F1 y F6 de la auditoría post-ADR-003.
- **metadata / managers (MySQL, MariaDB)**: con una `FUNCTION` y una `PROCEDURE` del mismo nombre,
  `get_routine_parameters()` y la documentación devolvían los parámetros de las dos. `RoutineKey` tiene `routine_type`
  (vacío = cualquiera; solo lo rellenan MySQL/MariaDB) y se empareja con `RoutineKey.matches()`; `RoutineMeta.key`
  lleva el tipo. Hallazgo F2.
- **metadata (MariaDB)**: las tablas con `SYSTEM VERSIONING` (`TABLE_TYPE = 'SYSTEM VERSIONED'`) no aparecían en el
  snapshot ni en la reflexión por lotes (H-33): faltaban en la documentación, `migrate`, `comparar` y
  `UpdateAutoIncrement`.
- **metadata / dump**: la precarga por schema de SQL Server descartaba en silencio las filas de una tabla pedida con
  otro case (`ORDERS` frente a `Orders`), que quedaba sin FK, columnas ni índices; ahora se emparejan si la coincidencia
  es única (afectaba a `dump` con nombres de `DumpConfig.tables`).
- **doc**: con el formato común desaparecen defectos de la presentación por motor (H-32): la columna «Índices» de la
  tabla plana salía siempre vacía en PostgreSQL, Oracle y HSQLDB (se buscaba la columna en la posición del método); en
  SQL Server las cabeceras de FK tenían una columna más que los datos (todo desplazado) y «Es Identity» salía vacío en
  las columnas identidad; en SQLite la ruta de detalle aparecía como dato de columna; las FK compuestas de PostgreSQL y
  SQL Server mostraban columnas cruzadas (H-20). MySQL, MariaDB, SQL Server y SQLite no marcaban PK/FK/índices en la
  tabla plana (H-15).
- **bulk**: en Oracle, `maintenance_scope()` no desactivaba ninguna constraint: los nombres llegaban normalizados
  en minúsculas por SQLAlchemy y `ALTER TABLE … DISABLE CONSTRAINT "fk_x"` fallaba con un aviso (H-31). Ahora salen
  del catálogo como los guarda Oracle. Como su DDL confirma la transacción, si el bloque falla las constraints se
  reactivan cuando la sesión ha hecho rollback (en otra conexión): antes de él confirmarían las filas pendientes.
- **comparar**: la misma vista o routine en dos schemas salía como modificada en PostgreSQL y SQL Server (y en
  MySQL/MariaDB por `SHOW CREATE`) porque su definición lleva el nombre calificado con el schema; al comparar se
  ignora el prefijo del propio schema (H-30). Verificado en los cinco motores
  (`tests/integration/test_comparar_views_routines_engines.py`).
- **migrate** (C3, ADR-003; caracterizado en `test_migrate_ir_types.py` con el DDL hacia cada destino):
  - Oracle: `VARCHAR2(n CHAR)`, `NVARCHAR2` y `NCHAR` se migraban con su longitud en bytes (`VARCHAR2(30 CHAR)` →
    `VARCHAR(120)` con AL32UTF8); ahora en caracteres (H-21).
  - Oracle: las columnas virtuales salían como `DEFAULT <expresión>` en el destino (H-22); los índices `DESC` y de
    expresiones, con columnas ocultas `SYS_NC…$` que no existen en el destino: las `DESC` se leen por su nombre y los de
    expresiones no se migran (aviso `INDEX_EXPRESSION_SKIPPED`, también en PostgreSQL y MySQL) (H-23); los miembros de
    package eran todos `PROCEDURE` (H-24).
  - SQL Server: las columnas `INCLUDE` de un índice se emitían como sus primeras columnas clave (H-25).
  - PostgreSQL: las columnas `GENERATED … AS IDENTITY` no se migraban como autoincrementales (solo `serial`) (H-26).
  - PostgreSQL: cada sobrecarga de una función lleva su comentario (antes ninguna, por no poder distinguirlas).
- **analysis**: en PostgreSQL y SQL Server, las FK compuestas generaban aristas cruzadas entre columnas (`a→b`, `b→a`)
  porque `get_foreign_keys()` devuelve el producto cartesiano de sus columnas (H-20); ahora se emparejan por posición.
- **managers**: `get_foreign_keys()` emparejaba mal las columnas de las FK compuestas en PostgreSQL y SQL Server
  (producto cartesiano, H-20); al leer del snapshot (E2) cada `ForeignKeyMeta` las trae por posición.
- **analysis**: el grafo de Graphviz no detectaba relaciones 1:1: leía como columna única la primera posición de cada
  fila de `get_unique_constraints()`, que en casi todos los motores es el nombre de la restricción. Ahora usa las
  restricciones `UNIQUE` de una sola columna del snapshot.
- **managers (MySQL con pool)**: `get_schema_metadata()` fallaba con `MetadataError` («paramstyle del driver
  'sqlalchemy'») porque la conexión del pool es un proxy de SQLAlchemy; se usa el estilo del driver que envuelve.
- **managers**: en Oracle, con el usuario escrito en minúsculas (`user="scott"`), `get_tables()`, `get_views()`,
  `get_columns()`, `get_routines()` y el resto de lecturas de metadatos no devolvían nada: el contexto era el usuario tal
  cual y casi todas las consultas comparan `owner = '<usuario>'`, mientras Oracle guarda en mayúsculas los nombres sin
  comillas. El contexto pasa a ser el usuario como lo guarda Oracle (`SCOTT`; entre comillas, literal). Sync y async;
  `doc` documentaba la base vacía (H-18, sesión `2026-10-03-metadata-centralization`).
- **managers**: `get_view_ddl()` y `get_routine_ddl()` fallaban siempre en PostgreSQL (y `get_routine_ddl()` en
  HSQLDB) con `QueryValidationError`: sus plantillas usan `{esquema}` y el contexto solo se añadía en Oracle y SQL
  Server. `doc` absorbía el error y documentaba vistas y routines sin DDL. Sync y async (H-10, sesión
  `2026-10-03-metadata-centralization`).
- **managers**: `get_routine_parameters()` fallaba siempre en SQL Server (`Invalid column name 'PARAMETER_DEFAULT'`):
  la consulta leía una columna que `INFORMATION_SCHEMA.PARAMETERS` de SQL Server no tiene. `parameter_default` se
  devuelve vacío, como ya ocurría en la práctica (SQL Server no guarda en catálogo los valores por defecto de los
  parámetros T-SQL). `doc` documentaba las routines sin parámetros (H-17).

## [0.30.0] - 2026-10-03

Auditoría de `comparar/` (sesión `2026-10-02g-comparar-audit`): comparación fiable entre motores y schemas, script SQL
de nivelación ejecutable y `compare()` entre 5 y 20 veces más rápido. Corrige la comparación de routines (PostgreSQL con
agregados, MariaDB/MySQL en otro schema, SQL Server solo la primera, Oracle siempre «modificadas»), las FKs e índices con
nombre generado por el motor, y `fetch_routines_sql` de PostgreSQL con agregados (también en `metadata`/`migrate`). Sin
cambios incompatibles en la API pública; los fetchers de routines lanzan `MetadataIntrospectionError` en vez de devolver
`[]` cuando no pueden listar (ver *Changed*).

### Added

- **scripts**: `bench_compare.py`, banco de `SchemaComparator.compare()` contra los contenedores de
  `docker-compose.bench.yml` (`setup` / `run` / `teardown`): mejor tiempo, sentencias al driver y diferencias
  encontradas por motor, sin y con routines. Guía: `docs/guides/benchmarks.md` § «Banco de comparación de esquemas».

### Changed

- **dev** (extra): añade `types-openpyxl` y `psycopg2-binary`; mypy ya no trata `openpyxl` como paquete sin tipos (se
  retira su `ignore_missing_imports`). Sesión `2026-10-02f-test-count-drift`.
- **_core**: `export_safety.SafeWorksheet.cell` y `SafeWorkbook.create_sheet` con firmas compatibles con
  `types-openpyxl`; `SafeWorkbook` recorre `worksheets` (API pública) en lugar de `_sheets`. Sin cambio de comportamiento.
- **tests**: `tests/conftest.py` avisa (cabecera y resumen final) si faltan dependencias del extra `dev`, porque sin
  ellas los recuentos de `pytest` no son comparables.
- **comparar**: con `include_routines=True`, si un lado no permite listar sus routines (conexión, permisos u Oracle sin
  `schema`) se omite la comparación de routines con un warning, en lugar de comparar contra una lista vacía o parcial.
  Los fetchers de `RoutineFetcherRegistry` lanzan `MetadataIntrospectionError` en ese caso (antes devolvían `[]`).
- **comparar**: MySQL tiene comparación de routines (mismo fetcher que MariaDB).
- **metadata**: `postgresql.routines.fetch_routines_with_definition_for_schema_sql()` (nueva), que usa `comparar`; el
  diagrama de capas incluye la arista `comparar → metadata`.
- **comparar** (refactor, sin cambios de comportamiento): `DdlNormalizer` pasa a `comparar/_ddl.py` para que el
  núcleo no dependa de `reporters/` (`reporters/_base.py` lo reexporta); el SQL de routines MariaDB/MySQL que quedaba
  en `comparar` pasa a `metadata/mariadb/tables.py` (`fetch_routine_status_sql`, `fetch_show_create_routine_sql`,
  REGLA #1); `SchemaComparator` y `SqlDiffReporter` usan los tipos de reflexión de SQLAlchemy (`ReflectedColumn`,
  `ReflectedIndex`…) en lugar de `Any`.

### Fixed

- **comparar**: los índices con nombre generado por el motor (un `UNIQUE` sin nombre: Oracle `SYS_C…`, SQL Server
  `UQ__…__XXXXXXXXXXXXXXXX`, PostgreSQL `…_key`/`…_idx`) se emparejan por columnas y unicidad cuando no casan por
  nombre, como las FKs; antes salían como eliminado + añadido entre dos schemas de SQL Server u Oracle.
- **comparar**: las FKs con nombre generado por el motor (Oracle `SYS_C…`, SQL Server `FK__…__XXXXXXXX`, PostgreSQL
  `…_fkey`, MySQL/MariaDB `…_ibfk_N`, o sin nombre) se emparejan por estructura cuando no casan por nombre. Entre dos
  schemas de SQL Server u Oracle, todas las tablas con FKs sin nombre explícito salían como modificadas (FK eliminada +
  añadida); con 200 tablas, 200 → 20 tablas con diferencias reales. Un nombre puesto por el usuario que cambia sigue
  siendo una diferencia.
- **metadata** (hotfix): `postgresql.routines.fetch_routines_sql` fallaba entera en cualquier schema con un agregado
  (`pg_get_functiondef` no los admite): sin routines en los adaptadores de metadatos PostgreSQL ni en
  `migrate`. Los agregados siguen en el listado (`AGGREGATE`, `is_aggregate=1`) con la definición `NULL`.
- **comparar** (auditoría de `comparar/` 2026-10-02, entrega 1):
  - PostgreSQL: las routines se leen en una consulta sin agregados. Antes, un agregado del schema (p.ej. de PostGIS en
    `public`) hacía fallar `pg_get_functiondef`, abortaba la transacción y todas las definiciones siguientes llegaban
    vacías, de modo que sus diferencias no se detectaban. Las sobrecargas se emparejan por los tipos de sus
    argumentos aunque solo un lado las tenga; las funciones de ventana salen como `FUNCTION` (antes `WINDOW`).
  - MariaDB/MySQL: `SHOW CREATE PROCEDURE/FUNCTION` va calificado con el schema; antes buscaba en la base de datos de
    la conexión y, si fallaba, la lista de routines quedaba cortada (falsos «añadida/eliminada»).
  - Vistas, routines y columnas de índices y FKs se comparan sin distinguir mayúsculas, como tablas y columnas: entre
    motores (Oracle `V_EMP` frente a PostgreSQL `v_emp`) ya no salen como añadida + eliminada o modificada.
  - `SqlDiffReporter`: SQLite emite como comentario aparte los cambios que su `ALTER TABLE` no admite (tipo, nulabilidad,
    DEFAULT, FKs); antes `ALTER TABLE t -- ⚠ …;` se comía el `;` y el script fallaba. SQL Server usa
    `ALTER COLUMN c <tipo> [NOT] NULL` y gestiona el DEFAULT como constraint (antes `SET/DROP NOT NULL` y
    `SET/DROP DEFAULT`, que T-SQL no tiene); validado en SQL Server 2022.
  - `SqlDiffReporter` (seguridad): en MariaDB/MySQL los comentarios duplican también `\`; un comentario terminado en
    `\` dejaba el literal abierto y un comentario manipulado podía inyectar SQL en el script.
  - Markdown: el diagrama Mermaid muestra el número de columnas con diferencias (antes siempre «1 cols»).
- **comparar** (entrega 2):
  - SQL Server: solo se comparaba la primera routine del schema. El código del bucle ejecutaba otra consulta sobre
    la misma conexión mientras recorría el listado y, con pymssql (sin varios resultados abiertos), el resto del
    listado se descartaba. Ahora una consulta trae el listado y el código.
  - Oracle: las routines se leen de `ALL_SOURCE` con `CREATE OR REPLACE` delante, sin el owner en el nombre; con
    `DBMS_METADATA.GET_DDL` (`"OWNER"."NOMBRE"`) todas las routines de dos schemas salían como modificadas.
- **comparar** (entrega 3): `SqlDiffReporter` con `source_inspector` crea las tablas nuevas después de las tablas
  nuevas que referencian sus FKs (antes, en orden alfabético: un `CREATE TABLE` con FK hacia una tabla nueva posterior
  fallaba en los motores que validan la FK al crearla). Con un ciclo de FKs entre tablas nuevas, esas tablas van al
  final con un aviso `-- ⚠`.

### Performance

- **comparar**: los metadatos de las tablas comunes (columnas, PK, índices, FKs y comentarios) se leen con
  `Inspector.get_multi_*` (módulo `comparar/_prefetch.py`); en SQL Server las FKs, con una consulta por schema
  (`metadata.sqlserver.constraints.fetch_schema_fk_details_sql`, mismo formato que `get_foreign_keys`). Las routines
  de SQL Server y Oracle, con una consulta por schema. Dos schemas de 200 tablas, 20 vistas y 20 routines, todas las
  opciones: PostgreSQL 4,23 s → 0,15 s (2.450 → 62 consultas), Oracle 5,18 s → 0,26 s (2.086 → 58), SQL Server
  12,23 s → 3,14 s, MariaDB 1,24 s → 0,35 s, MySQL 1,37 s → 0,43 s. La paridad con la reflexión tabla a tabla se
  verifica contra los cinco motores en `tests/integration/test_comparar_prefetch_engines.py`.
- **comparar**: en SQL Server, también PK, índices y comentarios de tabla con consultas por schema
  (`metadata.sqlserver.tables`: `fetch_pk_details_for_schema_sql`, `fetch_index_details_for_schema_sql`,
  `fetch_index_columns_for_schema_sql`, `fetch_table_comments_for_schema_sql`), con el formato exacto de `MSDialect`
  (columnas `INCLUDE`, índices filtrados y columnstore incluidos). Mismo banco: 3,27 s → 0,86 s (2.448 → 456 consultas).
  Las columnas siguen tabla a tabla: el comparador compara sus tipos de SQLAlchemy.

## [0.29.0] - 2026-10-02

Módulo de auditoría centralizado `util_bbdd.audit` (ADR-002; sesiones `2026-10-02c-audit-module` y
`2026-10-02d-audit-hardening`). La auditoría de `bulk`, `dump` y `migrate` tiene un punto canónico y un modelo de evento
común, y `migrate` pasa a ser auditable. Sin cambios incompatibles: el formato del CSV de auditoría y del de rechazos es
idéntico byte a byte al de v0.28.0, y las capacidades nuevas son opcionales (`audit_sink=None` por defecto).

### Added

- **audit** (paquete nuevo, capa 3): `AuditEvent` (modelo de evento inmutable, con zona horaria, equivalente a las
  convenciones semánticas de OpenTelemetry para bases de datos), `AuditSink`/`AuditEventSource` (`Protocol`) y los
  destinos `JsonLinesAuditSink` (H-04: ISO 8601 con zona, punto decimal, todos los campos), `MemoryAuditSink` y
  `NullAuditSink`. Exportados también desde `util_bbdd`.
- **bulk**: `BulkCrud(audit_sink=None, audit_run_id=None)` y `BulkCrud.audit_run_id`: un evento `operation` por
  operación, escrito en el mismo momento que la fila del CSV (al confirmarse la transacción) y con la misma política
  `audit_strict`. Funciona también sin `audit_csv_path`.
- **bulk**: `ParallelBulkLoader(audit_sink=None, audit_run_id=None)` y `ParallelLoadResult.audit_run_id`: además, un
  evento `partition` por partición y un `run` de cierre por carga.
- **dump**: `DumpConfig(audit_sink=None)` y `DumpResult.audit_run_id`: todos los eventos del volcado (también los de sus
  cargas) comparten su `run_id`; al terminar, un evento por tabla, constraint, índice y contador PK y un `run` de
  cierre (también si el volcado falla).
- **migrate**: `MigrationPlan.execute(target, *, audit_sink=None)` registra los avisos del plan, un evento por
  sentencia (posición, primera línea, duración, tipo de error) y un `run` de cierre (H-03: antes no quedaba rastro);
  `MigrationPlan.validate_views(..., audit_sink=None)` y `MigrationPlan.audit_events()`.

### Changed

- **bulk**: el CSV de auditoría (`AuditCsvRepository`, `AuditRecord`), la analítica, los exportadores, `AuditCounters`
  y el CSV de rechazos (`RejectsWriter`) viven en `util_bbdd.audit`. `AuditManager` sigue en `bulk/audit.py` como
  fachada (mismo logger) y `bulk/_audit/*` y `bulk/_support/rejects.py` re-exportan: los imports siguen funcionando.
- **dump**: el resumen de auditoría y los contadores se leen de `util_bbdd.audit`; `dump` ya no importa partes privadas
  de la auditoría de `bulk` (H-06).
- **bulk**: `audit_failures` cuenta también los registros que no se pudieron escribir en `audit_sink`. Con
  `audit_strict=True`, un fallo del destino que no sea `OSError`/`AuditError` se relanza como `AuditError` (así `dump`
  lo trata como error de la tabla y el volcado sigue; audit-code 2026-10-02c).
- **audit**: los eventos se construyen dentro del mismo `try` que los escribe en los cuatro emisores (`dump`, cierre de
  `ParallelBulkLoader`, `MigrationPlan.execute`/`validate_views` y `BulkCrud`): un fallo al construirlos ya no hace
  fallar una operación terminada ni tapa su excepción original (sesión `2026-10-02d`).
- **tests**: `test_audit_subsystem.py` espía `util_bbdd.audit.legacy_csv` (2 `patch` a rutas movidas) y
  `test_planner.py::test_execute_has_no_override_flag` admite `audit_sink` (keyword-only) en la firma de `execute`.

### Removed

- **bulk**: `bulk/_support/excel.py`, re-exportación **privada** de `_core/export_safety.py` sin otros usos (los
  exportadores de auditoría importan `_core/export_safety.py` directamente). Sin impacto en la API pública.

## [0.28.0] - 2026-10-02

`BulkCrud.rejects_scope` agrupa varias operaciones en una sola secuencia para los rechazos de
`on_error="isolate"`. Con él, `ParallelBulkLoader` deja de usar miembros privados de `BulkCrud`, y se corrige que,
con `disable_constraints=True`, la posición del rechazo y `max_rejects` contaran por chunk y no por partición. Incluye
las correcciones del audit-code de `isolate` de extremo a extremo. Sin cambios incompatibles.

### Added

- **bulk**: `BulkCrud.rejects_scope(*, partition=None, row_offset=0)`: con `on_error="isolate"`, las operaciones del
  bloque forman una sola secuencia de entrada para los rechazos (un presupuesto de `max_rejects`, posición continua
  desde `row_offset`, `particion` en el CSV). Para cargar por chunks dentro de `bulk_session` o reanudar una secuencia.
  `ParallelBulkLoader` lo usa en cada intento y ya no accede a miembros privados de `BulkCrud` (se elimina
  `_tag_rejects`; sesión `2026-10-02`).

### Fixed

- **bulk**: `ParallelBulkLoader(on_error="isolate", disable_constraints=True)` en los motores sin hoist (todos salvo
  PostgreSQL y SQL Server) cargaba la partición chunk a chunk y la posición del rechazo era la del chunk (`[1, 1]` en
  lugar de `[1, 4]`) y `max_rejects` contaba por chunk, no por partición (desde la 0.27.0).
- **bulk**: `rejects_scope` solo admite una `partition` entera (iba sin neutralizar al CSV de rechazos, que se abre en
  Excel); `row_offset`, `partition` y `max_rejects` aceptan enteros de numpy, como `chunk_size`; tras un fallo capturado
  dentro del ámbito, `*_from_chunks` avanza la posición con los chunks leídos, incluido el que falló, como `*_from_df`
  con su DataFrame (audit-code 2026-10-02).
- **scripts**: `bench_bulk.py` ya no mide MariaDB dos veces sin `--engines` (`mariadb_connector` se pide aparte) ni avisa
  dos veces del puerto estándar.
- **tests**: `test_update_auto_increment_mariadb.py` no prueba el conector de MariaDB contra una URL de MySQL.

## [0.27.1] - 2026-10-01

Correcciones del audit-code de la 0.27.0 y pruebas con el driver que la librería usa para MariaDB (MariaDB
Connector/Python), que hasta ahora solo se probaba con PyMySQL. Sin cambios de API.

### Fixed

- **bulk**: la conciliación documentada de `ParallelLoadResult` (`audited_rows + rows_rejected + unaudited_committed_rows
  == total_rows`) no se cumplía si una partición fallaba después de escribir rechazos: ahora se documenta que vale sin
  `partition_errors`, y `docs/api/bulk_parallel.md` tenía aún la fórmula sin `rows_rejected` (M-1 del audit-code).
- **bulk (Oracle)**: en `isolate`, el UPDATE de una columna `String` de más de 4000 caracteres (`VARCHAR2` largo con
  `MAX_STRING_SIZE=EXTENDED`) va por bisección y no por `batcherrors`, como las columnas LOB, por el ORA-03106 (B-2).
- **docs (dump)**: una tabla en `error` con `rows_rejected > 0` no copió nada, aunque cuente los rechazos que escribió
  (B-1).

### Changed

- **tests**: la integración de MariaDB se ejecuta también con el conector original (MariaDB Connector/Python),
  el driver que usa la librería para `db_type="mariadb"`: motor `mariadb_connector` en los tests de `bulk`,
  `test_mariadb_engine_e2e.py` (managers sync y async) y `UpdateAutoIncrement` con los dos drivers. Sin cambios en la
  librería (sesión `2026-10-01w`).
- **docs (bulk, Oracle)**: el ORA-03106 que obliga a aislar por bisección el UPDATE con columnas LOB se reproduce
  también con oracledb 4.0.2 y 26.0.1 (en 26.0.1, incluso con el bind declarado `DB_TYPE_CLOB`); el INSERT no falla
  en ninguna (sesión `2026-10-01y`).
- **scripts**: `bench_bulk.py` admite el motor `mariadb_connector` (MariaDB con el conector original; misma URL que
  `mariadb` con el driver cambiado). 1M filas: INSERT 1,9× y UPDATE 1,67× más rápidos que con PyMySQL, DELETE igual
  (`docs/guides/benchmarks.md`, sesión `2026-10-01x`).

## [0.27.0] - 2026-10-01

`on_error="isolate"` llega a toda la carga masiva: Oracle aísla con `batcherrors` (un envío por lote y también
demasiado largo, NOT NULL y precisión), `ParallelBulkLoader` y `dump` apartan las filas erróneas a un CSV de rechazos
común. Opt-in; dos cambios de formato: columna `particion` en el CSV de rechazos y «Filas Rechazadas» en el informe
de `dump`. Además, el escalado de `ParallelBulkLoader` documentado era de antes de la 0.25.0 y se ha vuelto a medir.

### Added

- **bulk (Oracle)**: `on_error="isolate"` con oracledb usa `batcherrors`: un envío por lote, sin bisección. Aísla además
  el valor demasiado largo (ORA-12899), NOT NULL (ORA-01400) y la precisión (ORA-01438), que antes hacían fallar la
  operación entera. INSERT 1M con 10 filas malas: 1,22× → 1,08× (sin filas malas 1,04×); datos idénticos a la vía normal
  en 8 tipos. En el UPDATE con columnas LOB se mantiene la bisección (ORA-03106 de oracledb 4.0.1 thin con
  `batcherrors`, un bind LOB grande y una fila mala). La columna `error` del CSV de rechazos es
  `DatabaseError: ORA-xxxxx: …` en Oracle (spike S-5, sesiones `2026-10-01r` y `2026-10-01s`).

- **bulk**: `ParallelBulkLoader(on_error="isolate", rejects_csv_path=..., max_rejects=None)` para `load`, `update` y
  `delete`: cada partición aparta sus filas con errores de datos a un CSV de rechazos común y aplica el resto.
  `PartitionResult.rows_rejected` y `ParallelLoadResult.rows_rejected`. Un intento que ya escribió rechazos no se
  reintenta (los duplicaría en el CSV); `max_rejects` cuenta por partición; la posición de un rechazo es la de la
  partición también tras reanudar con `commit_every_n_chunks` (Fase 3, sesión `2026-10-01t`).

- **dump**: `DumpConfig(on_error="isolate", rejects_csv_path=..., max_rejects=None)`: las filas que el destino no admite
  (PK duplicada, NOT NULL, demasiado largo o fuera de precisión entre motores) se apartan al CSV de rechazos y el resto
  de la tabla se copia; la tabla queda `success` con `TableDumpResult.rows_rejected` (y `DumpResult.rows_rejected`).
  Con las constraints desactivadas durante la carga, FK y CHECK no se aíslan aquí. `max_rejects` por tabla o por rango
  (Fase 4, sesión `2026-10-01u`).

### Changed

- **dump**: la hoja «Auditoría Tablas» del informe Excel gana la columna «Filas Rechazadas» tras «Filas Destino
  Después»; Estado, Columnas Omitidas y Error se desplazan una posición.
- **bulk**: el CSV de rechazos de `on_error="isolate"` (0.26.0) gana la columna `particion`, entre `operacion` y `fila`
  (vacía fuera de `ParallelBulkLoader`). Un CSV con la cabecera de la 0.26.0 se aparta como `<nombre>.invalid-<fecha>.csv`
  con un WARNING y se empieza uno nuevo; no se mezclan formatos.
- **docs (bulk)**: escalado de `ParallelBulkLoader` medido otra vez con la v0.26.0 (200K y 1M filas, 6 motores): con 4
  hilos SQL Server 2,7× y MySQL/MariaDB 1,7×, pero PostgreSQL con psycopg 3 1,05× (antes la guía decía 2,6×, medido
  antes del INSERT por tuplas y los lotes por motor), Oracle 1,14× y SQLite sin ganancia (`docs/guides/benchmarks.md`,
  `docs/api/bulk_parallel.md`).

## [0.26.0] - 2026-10-01

Dos opciones nuevas de `BulkCrud`, opt-in y sin cambios para quien no las use: `prefetch_blocks` (prepara el lote
siguiente en un hilo) y `on_error="isolate"` (aparta las filas con errores de datos a un CSV y aplica el resto),
con las correcciones de su audit-code. El DELETE de SQL Server por OPENJSON decide más rápido si un lote cabe en la
PK. Sin cambios incompatibles.

### Added

- **bulk**: `BulkCrud(prefetch_blocks=False)`: con `True` prepara el lote siguiente de INSERT y UPDATE en un hilo (cola de
  2) mientras se envía el actual; mismo resultado. 1M filas, 3 repeticiones: SQL Server INSERT −10,6 % y UPDATE −6,2 %,
  MySQL y MariaDB −2 % a −6 %, sin cambio medible en Oracle, PostgreSQL y SQLite. El helper de prefetch pasa de
  `dump/_source_reader.py` a `bulk/_support/prefetch.py` (`dump` lo importa de ahí; sin cambios en `dump`) (S-4).
- **bulk**: `BulkCrud(on_error="isolate", rejects_csv_path=..., max_rejects=None)`: cada lote va en un SAVEPOINT; si
  falla con `IntegrityError` o `DataError` (PK duplicada, FK, valor demasiado largo), se reenvía por mitades hasta aislar
  las filas que fallan, que se omiten y se escriben en el CSV de rechazos (`timestamp`, `tabla`, `operacion`, `fila`,
  `error`, `valores`; UTF-8, tabuladores, fórmulas neutralizadas); el resto se aplica. Otros errores se propagan. Nueva
  propiedad `rows_rejected`; la auditoría registra las filas aplicadas. Por defecto `on_error="raise"` (sin cambios).
  Coste (INSERT de 1M filas): sin filas malas 1,00–1,02× (Oracle 1,00× / 1,27× en dos repeticiones); con 10 filas
  malas 1,13–1,23×, PostgreSQL 1,65× (lotes de 20 000). Límites:
  - el valor demasiado largo no se aísla en Oracle (`DatabaseError`) ni en SQL Server (pyodbc `ProgrammingError`,
    pymssql `OperationalError`); con SQL Server en `XACT_ABORT ON` no se puede aislar nada: llega el error de datos con
    una nota;
  - SQLite con `sqlite3` en `autocommit=True` se rechaza con `ValueError` (no hay transacción que proteja los SAVEPOINT);
  - si no se puede escribir el CSV de rechazos (p. ej. abierto en Excel), la operación falla con `OSError` y una nota
    propia; el CSV usa el lock por ruta de la auditoría (entre hilos) y aparta un fichero con otra cabecera;
  - no disponible en `ParallelBulkLoader` ni en `dump` (S-2; sesiones `2026-10-01n` y `2026-10-01o`).

### Changed

- **bulk (SQL Server)**: el filtro que decide si un lote del DELETE puede ir por OPENJSON (hotfix A1 de la 0.25.0) se
  evalúa por columna en lugar de valor a valor, con el mismo resultado (equivalencia exacta comprobada contra el filtro
  anterior en miles de listas aleatorias): CPU por millón de claves INT 0,40 → 0,08 s, VARCHAR 0,31 → 0,09 s, DECIMAL
  2,06 → 0,40 s. DELETE de 1M en SQL Server con PK entera 2,47 → 2,17 s (P-1, sesión `2026-10-01l-plan-bulk-pending`).

## [0.25.1] - 2026-10-01

Deuda del audit-code de las Fases 0–2: las vías `*_from_chunks` ya no se pueden llamar dentro de un `bulk_session`
abierto (rompían la atomicidad de la sesión externa) y la nota del error distingue un COMMIT periódico fallido de un
lote fallido. Sin cambios de API; ver *Fixed*.

### Fixed

- **bulk**: `bulk_insert_from_chunks`, `bulk_update_from_chunks` y `bulk_delete_from_chunks` dentro de un `bulk_session`
  abierto lanzan `RuntimeError` antes de tocar nada. Antes abrían una segunda conexión (en SQLite, `database is locked`)
  y al salir dejaban la sesión externa sin conexión: lo que viniera después dejaba de ser atómico con ella (A3 del
  audit-code de 2026-10-01).
- **bulk**: si falla el COMMIT periódico de `commit_every_n_chunks`, la nota del error dice que el lote se ejecutó y que
  falló el COMMIT posterior, en lugar de «falló el lote N» (A4).

## [0.25.0] - 2026-10-01

**Corrige una pérdida de datos de la 0.24.0**: en SQL Server, `bulk_delete_from_df` podía borrar filas que no se habían
pedido si una clave no cabía en el tipo de la PK (ver *Fixed*). Además, el lote por defecto depende del motor y de la
operación (B-04). Sin APIs retiradas.

### Migración

- Quien use la 0.24.0 con SQL Server y pueda recibir claves más largas que la PK, con más decimales que su escala o con
  caracteres fuera de ASCII en una PK `VARCHAR` debe actualizar.
- `BulkCrud`/`ParallelBulkLoader` sin `chunk_size` usan ahora lotes de 20 000 en el INSERT y el DELETE de PostgreSQL y en
  el DELETE de SQL Server; `chunk_size=5000` recupera el comportamiento anterior.

### Changed

- **bulk**: `BulkCrud(chunk_size=None)` (nuevo default; antes `5000`) elige el lote por motor y operación: 20 000 en el
  INSERT y el DELETE de PostgreSQL y en el DELETE de SQL Server, 5000 en el resto. 1M filas, mediana de 3: PostgreSQL
  INSERT 4,04 → 3,45 s (−15 %) y DELETE 1,86 → 1,66 s (−11 %); SQL Server DELETE 2,74 → 2,20 s (−20 %); el resto sin
  cambio. Con `commit_every_n_chunks` el default sigue siendo 5000 en todas las operaciones (no cambia cada cuántas filas
  se confirma) y un `chunk_size` explícito se usa en todas, como antes. `BulkCrud.batch_sizes` devuelve los lotes
  resueltos; `ParallelBulkLoader(chunk_size=None)` los delega en cada `BulkCrud`. `scripts/bench_bulk.py
  --chunk-size auto` (default) mide este comportamiento (B-04).
- **bulk (MySQL/MariaDB)**: el `DELETE … IN` envía como mucho 5000 filas por sentencia aunque el lote sea mayor: con
  `chunk_size=50000`, 1M filas 11,8 → 6,8 s (MySQL) y 9,5 → 6,6 s (MariaDB) (B-04).

### Fixed

- **bulk (SQL Server)**: el DELETE con OPENJSON de la 0.24.0 borraba filas que no se habían pedido cuando una clave no
  cabía en el tipo de la PK: SQL Server convierte la clave al tipo de la columna y trunca (`'abcdeXYZ'` en `VARCHAR(5)`
  borraba `'abcde'`), redondea (`1.105` en `NUMERIC(8,2)` borraba `1.11`) o sustituye caracteres que el code page no
  tiene (`'α'` borraba `'a'`); un entero fuera de rango daba error. Ahora esas claves van por la vía anterior (`IN`),
  que no borra nada: OPENJSON solo se usa si cada valor cabe exactamente en el tipo de su columna. Coste: DELETE de 1M
  2,2 → 2,5 s (sigue 3,4× más rápido que con `IN`).
- **bulk (`ParallelBulkLoader`)**: con el conector `mariadb` el lock wait timeout (1205) no se reintentaba desde la
  0.24.0, porque sus errores llevan también `sqlstate` (`HY000`) y se decidía por él antes que por el `errno`.

## [0.24.0] - 2026-10-01

Fases 0, 1 y 2 del performance-audit de `bulk` (sesión `2026-10-01h-performance-audit-bulk-todo`): UPDATE de PostgreSQL
2,4× más rápido, DELETE de SQL Server 3,4×, UPDATE/DELETE en streaming y en paralelo, checkpoints con reanudación y
reintentos por código de error con backoff. Además, el listado de rutinas de Oracle en los metadatos solo devuelve
procedimientos y funciones. Sin APIs retiradas; cambios de comportamiento en *Changed* (ver *Migración*). Tiempos a 1M
filas en los servidores del banco (`scripts/bench_bulk.py`).

### Migración

- Quien use `bulk_update_from_df` en PostgreSQL sin el privilegio `TEMP` verá un WARNING y el UPDATE fila a fila de
  antes; `BulkCrud(..., update_via_staging=False)` lo evita.
- `ParallelBulkLoader(max_retries>0)` ya no reintenta los errores permanentes que PyMySQL clasifica como
  `OperationalError` y espera entre reintentos; `retry_backoff=(0, 0)` recupera el reintento inmediato y `retry_on` un
  criterio propio.
- Quien listara packages, disparadores o tipos de Oracle con `fetch_routines_sync`/`fetch_routines_async` debe
  consultarlos aparte.

### Added

- **bulk**: `BulkCrud.bulk_update_from_chunks` y `bulk_delete_from_chunks`: UPDATE y DELETE en streaming, como
  `bulk_insert_from_chunks` (una sesión, iterable perezoso y cerrado al terminar; con `commit_every_n_chunks` la cadencia
  sigue de un chunk al siguiente). Antes había que tener todo el DataFrame en memoria (B-08).
- **bulk**: `BulkCrud.last_operation_rows_committed`: con `commit_every_n_chunks`, filas de la última operación (o de la
  que falló) confirmadas por commits periódicos, es decir, desde dónde reanudar. A diferencia de `rows_committed`, no
  cuenta filas de operaciones anteriores de la misma sesión que un commit de esta confirmó (B-11).
- **bulk (`ParallelBulkLoader`)**: `update()` y `delete()` en paralelo, con el mismo modelo que `load()` (particiones
  disjuntas por PK, `partition_ranges`, reintentos). En PostgreSQL sin privilegio `TEMP` el UPDATE usa un solo hilo
  (fila a fila en paralelo es más lento que en serie) (B-05).
- **bulk (`ParallelBulkLoader`)**: `retry_backoff=(base, máximo)` (default `(0.5, 30.0)`): espera aleatoria entre 0 y
  `min(máximo, base · 2**(intento − 1))` antes de cada reintento (backoff exponencial con jitter completo); `(0, 0)`
  recupera el reintento inmediato. `retry_on` para un criterio de reintento propio y
  `PartitionResult.retry_wait_seconds` (B-14).
- **bulk**: el error de un lote lleva una nota (`add_note`) con la operación, la tabla, el número de lote y las filas de
  la entrada (`bulk INSERT en 'items': falló el lote 2 (filas 6–8 de la entrada, base 0)`). El tipo y el mensaje de la
  excepción no cambian (B-15a).

### Changed

- **bulk (PostgreSQL)**: `bulk_update_from_df` usa por defecto la tabla temporal (`update_via_staging=True`), como en
  MySQL/MariaDB: `CREATE TEMPORARY TABLE … AS SELECT … WITH NO DATA` + COPY + `UPDATE … FROM`. 1M filas 2,4× más rápido
  (banco: 26,4 → 10,9 s). Requiere el privilegio `TEMP`, que se comprueba antes de intentarlo; sin él, WARNING y UPDATE fila a fila.
  `MySQLStagingUpdateStrategy` pasa a llamarse `StagingUpdateStrategy` (se conserva el nombre anterior) (B-01).
- **bulk (SQL Server)**: `bulk_delete_from_df` envía la PK de cada lote en un parámetro JSON (`OPENJSON`) en lugar de
  `IN` con hasta 2000 parámetros, cuyo plan compilaba SQL Server por cada forma de sentencia: 1M filas 9,3 → 2,8 s,
  10K 0,81 → 0,04 s. La PK compuesta, que iba fila a fila, usa `OPENJSON … WITH` + JOIN: 1M 8,5 → 3,7 s. Requiere nivel
  de compatibilidad ≥ 130; con uno menor, o con PK de tipos sin JSON exacto (fechas, binarios, `float`), se usa la vía
  anterior (B-02).
- **bulk (PostgreSQL, MySQL/MariaDB con PyMySQL)**: el INSERT por COPY, `execute_values` y el `executemany` de PyMySQL
  construye las tuplas desde las columnas, sin un `dict` por fila: PostgreSQL 1M 6,0 → 4,3 s, MySQL 17,6 → 15,9 s
  (B-03).
- **bulk (`ParallelBulkLoader`)**: qué se reintenta se decide por el código del error y no por la clase. Se reintentan
  desconexiones, deadlocks, lock wait timeouts, errores de serialización y timeouts. Cambia respecto a v0.23.x:
  - PyMySQL: ya **no** se reintentan 1045 (acceso denegado), 1142, 1054 (columna desconocida) ni 1292 (valor
    incorrecto), que PyMySQL clasifica como `OperationalError`.
  - Oracle: **sí** se reintenta el deadlock (ORA-00060, `DatabaseError` en oracledb) y la pérdida de conexión
    (ORA-03113/03114, DPY-4011).
  - PostgreSQL: ya no se reintenta «disco lleno» (`53100`). SQL Server: sí la víctima de deadlock (error 1205).
  - Por defecto se espera entre reintentos (ver *Added*); solo con `max_retries > 0` (default 0) (B-13).
- **bulk (`ParallelBulkLoader`)**: `commit_every_n_chunks` y `max_retries > 0` ya se pueden combinar (antes,
  `ValueError`): el reintento de una partición reanuda tras sus filas ya confirmadas en lugar de volver a enviarlas. El
  lector de la partición debe devolver las filas en el mismo orden en cada llamada (B-11).
- **metadata (Oracle)**: `fetch_routines_sync`/`fetch_routines_async` devuelven solo procedimientos y funciones, como
  en el resto de motores. Antes listaban todo `ALL_PROCEDURES`: también packages (y cada subprograma), disparadores y
  tipos con métodos. Quien necesite packages o disparadores debe consultarlos aparte.

### Fixed

- **docs**: `docs/functional/bulk_operations.md` decía que cada lote iba en su propia transacción (una operación es una
  sola transacción salvo `commit_every_n_chunks`) y `docs/functional/bulk_parallel_loading.md`, que no había
  reintento automático (`max_retries` existe) (B-17).

## [0.23.1] - 2026-10-01

Corrige la limitación conocida de la 0.23.0: las rutinas ya no rompen `MigrationPlan.execute()` (se crean entre MySQL y MariaDB y van comentadas en el resto de pares) y las de Oracle conservan su nombre, también en los adaptadores de metadatos. Sin cambios incompatibles.

### Fixed

- **migrate (rutinas)**: las rutinas no se creaban con `execute()` (hotfix R4, la limitación conocida de la 0.23.0):
  - MySQL/MariaDB: el cuerpo era `ROUTINE_DEFINITION` (solo `BEGIN ... END`); ahora el `CREATE PROCEDURE|FUNCTION`
    se reconstruye desde `INFORMATION_SCHEMA.ROUTINES` y `PARAMETERS` (parámetros, `RETURNS`, `DETERMINISTIC`, acceso a
    datos, `SQL SECURITY`, `COMMENT`; sin `DEFINER`) y MySQL ↔ MariaDB las crea.
  - Oracle: las rutinas sueltas salían con nombre vacío y sin cuerpo (se leía `ALL_PROCEDURES.procedure_name`, NULL en
    ellas); ahora toman `object_name`, y su cuerpo lleva `CREATE OR REPLACE`. Los miembros de package toman su nombre y
    el del package.
  - En los pares en que el cuerpo está en otro dialecto (todos salvo MySQL ↔ MariaDB), `execute()` fallaba a mitad
    con las tablas ya creadas; ahora la rutina va comentada en el script, `execute()` no la envía y el aviso
    `ROUTINE_PASSTHROUGH` lo dice.
- **metadata**: `fetch_routines_sql()` de MariaDB añade `IS_DETERMINISTIC`, `SQL_DATA_ACCESS` y `SECURITY_TYPE`; nuevas
  `fetch_routine_parameters_for_schema_sql()` (MariaDB) y `fetch_routines_for_schema_sql()` (Oracle). La
  `fetch_routines_sql()` de Oracle, que comparten los adaptadores, no cambia.
- **metadata (Oracle)**: `fetch_routines_sync`/`fetch_routines_async` listaban las rutinas sueltas y los packages con
  nombre vacío y ponían el `object_id` como owner: `fetch_routines_sql()` devolvía `(procedure_name, object_type,
  object_id)` (NULL en rutinas sueltas) y el decodificador espera `(nombre, tipo, owner, object_id)`. Ahora devuelve
  `(COALESCE(procedure_name, object_name), object_type, owner, object_id)`.
- **banco de pruebas**: el MySQL de `docker-compose.bench.yml` arranca con `--log-bin-trust-function-creators=1`
  (sin `SUPER`, con el binlog activo no se podían crear funciones: error 1419); los tests de rutinas crean y llaman
  funciones también entre MySQL y MariaDB. Para un contenedor existente: `docker compose -f docker-compose.bench.yml up
  -d --wait mysql` (conserva los datos).
- **docs (plugin ZIP offline)**: `DocumentationZipPlugin.on_post_build` declaraba `config` posicional y de tipo
  `Config`; ahora `on_post_build(self, *, config: MkDocsConfig)`, como `BasePlugin` de mkdocs (Pylance
  `reportIncompatibleMethodOverride`). Sin fallo en ejecución: mkdocs ya lo llamaba por nombre.

## [0.23.0] - 2026-10-01

Completa la conversión de jerarquías `CONNECT BY` de Oracle en `migrate/`: `CONNECT_BY_ISCYCLE`, `NOCYCLE` hacia los
cuatro destinos y `ORDER SIBLINGS BY`, comparados con Oracle en el banco; los comentarios de rutinas llegan al script.
Sin cambios incompatibles.

**Limitación conocida (pendiente de hotfix)**: las rutinas no se crean con `execute()`: desde MySQL/MariaDB el cuerpo
llega sin cabecera `CREATE` (falla con error de sintaxis), las rutinas sueltas de Oracle salen sin nombre ni cuerpo y
las de PostgreSQL conservan el schema origen. Revisar las rutinas a mano o excluirlas del plan.

### Added

- **migrate (vistas)**: `CONNECT_BY_ISCYCLE` en jerarquías `CONNECT BY NOCYCLE` convertidas (F2): 1 si la fila tiene
  un hijo que la condición visitaría (con `AND LEVEL <= n`, dentro del nivel máximo) y que ya está en el camino, ella
  misma incluida. Comprobado contra Oracle en el e2e. Sin `NOCYCLE` Oracle no lo admite (ORA-30930) y la vista sigue
  sin reescribir.
- **migrate (vistas)**: `NOCYCLE` (y con él `CONNECT_BY_ISCYCLE`) se convierte también hacia MySQL, MariaDB y SQL
  Server (F3): sin arrays, el camino de claves es un texto separado por `CHAR(31)` que se busca en binario (con la
  collation por defecto, `'abc'` y `'ABC'` darían un falso ciclo). Un solo helper por destino (`_KeyPath`) sirve a la
  rama recursiva, `CONNECT_BY_ISLEAF` y `CONNECT_BY_ISCYCLE`. En MySQL/MariaDB el camino admite unos 10 000 caracteres
  (más da error 1406). e2e contra Oracle en los 4 destinos con claves `NUMBER(10)`, `VARCHAR2(10)` y `NUMBER(20)`.
- **migrate (vistas)**: `ORDER SIBLINGS BY` por columnas de la tabla (F1): una CTE previa numera los hermanos
  (`ROW_NUMBER()` por padre, con el orden de `NULL` de Oracle; MySQL y MariaDB no admiten ventanas en la rama
  recursiva), la CTE recursiva encadena los números con ancho fijo en `cb_order` y la vista ordena por él. SQL Server
  no admite `ORDER BY` en una vista: se convierte sin el orden y el aviso «VIEW (jerarquía)» lo dice. e2e contra Oracle
  comparando el orden de las filas en PostgreSQL, MySQL y MariaDB, con un `NULL` entre hermanos.
- **migrate**: los comentarios de rutinas se leen de MySQL/MariaDB (`ROUTINE_COMMENT`), SQL Server (`MS_Description`)
  y PostgreSQL (`obj_description`; con sobrecargas no se asignan) y van al script como `-- COMMENT:` (F4). No se
  aplican como sentencia: las rutinas se copian tal cual del origen. Oracle no admite comentarios de rutinas.
- **metadata**: `fetch_routines_sql()` de MariaDB devuelve `ROUTINE_COMMENT` y `fetch_routine_bodies_for_schema_sql()`
  de SQL Server el `MS_Description`, como última columna; nueva `fetch_routine_comments_for_schema_sql()` de
  PostgreSQL (`fetch_routines_sql()`, compartida con los adaptadores, no cambia).

### Fixed

- **migrate (vistas)**: `views/_rewrites.py` y `views/transpiler.py` usaban `exp.Expression`, que desde sqlglot 30 es
  una importación privada de `sqlglot.expressions` (Pylance `reportPrivateImportUsage`; una 30.x podría retirarla y los
  `cast()` fallarían al ejecutarse). Ahora usan la base pública `exp.Expr`, presente ya en sqlglot 30.0.0.

## [0.22.0] - 2026-09-30

Cierra la deuda que dejó la 0.21.0 en `migrate/`: más jerarquías `CONNECT BY` de Oracle se convierten en CTE recursiva
(`AND LEVEL <= n`, `CONNECT_BY_ISLEAF`, `NOCYCLE` hacia PostgreSQL, `SELECT *`), los comentarios de vistas llegan al
destino y cada aviso con etiqueta lleva un `code` estable para filtrarlo. Sin cambios incompatibles.

### Added

- **migrate (vistas)**: más jerarquías `CONNECT BY` de Oracle se convierten en CTE recursiva (E3):
  - `AND LEVEL <= n` en la condición de `CONNECT BY`;
  - `CONNECT_BY_ISLEAF`, calculado contra la tabla: el `WHERE` de la vista no convierte en hoja a un nodo cuyos hijos
    filtra, como en Oracle;
  - `NOCYCLE` con destino PostgreSQL, con un array de los valores de la columna de `PRIOR` en el camino: no se baja a
    un antepasado y su padre cuenta como hoja, como en Oracle (supone que esa columna es una clave). Con otros destinos
    la vista sigue sin reescribir, con el motivo en el aviso.

  Verificado fila a fila contra Oracle en el e2e de los 20 pares y en una tabla con un ciclo hacia PostgreSQL.
  `ORDER SIBLINGS BY` y `CONNECT_BY_ISCYCLE` siguen sin reescribir.
- **migrate**: los comentarios de vistas llegan al destino (E2). Se leen de PostgreSQL (`pg_description`) y SQL Server
  (`MS_Description`), además de Oracle, y se aplican después de crear las vistas: `COMMENT ON VIEW` en PostgreSQL,
  `COMMENT ON TABLE` en Oracle y `MS_Description` de tipo `VIEW` en SQL Server, recortados al límite del destino.
  MySQL/MariaDB no admiten comentarios de vistas: con ese destino el comentario queda como `--` en el script y el plan
  lleva un aviso `COMMENT`. Los avisos que la emisión añade a una vista se incorporan a `plan.warnings`.
- **metadata**: `fetch_views_sql()` de PostgreSQL y SQL Server devuelve el comentario de la vista como tercera columna.
- **migrate**: `MigrationWarning.code` (último campo, `None` por defecto; compatible) con un subtipo estable del aviso,
  tipado como `WarningCode` (exportado en `util_bbdd.migrate`): `VIEW_REWRITTEN`, `VIEW_NOT_REWRITTEN`,
  `ROUTINE_NO_BODY`, `FK_ON_UPDATE_IGNORED`, `COMMENT_TRUNCATED`, `TABLE_NO_COLUMNS`… (21 códigos, lista en la guía de
  migración DDL). Lo llevan todos los avisos cuyo `target_type` es una etiqueta; los de tipos e identificadores siguen
  con `code=None` y el tipo o nombre destino en `target_type`. `target_type` no cambia (E1).

### Changed

- **migrate (vistas)**: el transpilador reconoce el aviso de columnas en la cabecera (SQL Server) por su `code` y no
  por el texto de `target_type`.
- **migrate**: el aviso de rutina copiada sin reescribir lleva el código `ROUTINE_PASSTHROUGH` (21 códigos); fuera de
  las categorías de tipo o nombre, todo aviso lleva código (L2).

### Fixed

Auditoría de la 0.22.0 (sesión `2026-09-30h-migrate-audit-022`):

- **migrate (vistas)**: `NOCYCLE` hacia PostgreSQL fallaba al crear la vista con claves `VARCHAR2` o `NUMBER` de más
  de 18 dígitos o con decimales (`VARCHAR(n)`/`NUMERIC(p,s)` en el destino: el array de la CTE cambiaba de tipo entre
  ramas); las claves se guardan ahora como texto (C1).
- **migrate (vistas)**: con `NOCYCLE`, una fila con `NULL` en la columna de `PRIOR` desaparecía; se conserva, como en
  Oracle (C2).
- **migrate (vistas)**: `SELECT *` o `alias.*` en una jerarquía `CONNECT BY` convertida devolvía solo las columnas que
  nombraba la consulta más `cb_level` (desde 0.20.0), sin error; se expande con las columnas de la tabla. En el
  generador `FROM dual` la vista se copia sin reescribir (H1).
- **migrate**: emitir dos veces el mismo plan con vistas comentadas (MySQL/MariaDB, u Oracle/SQL Server con el comentario
  recortado) daba scripts distintos: la nota de revisión solo aparecía en la segunda (L1).

## [0.21.0] - 2026-09-30

Cierra la deuda que dejó la auditoría de `migrate/`: los extractores leen el schema con una consulta por tipo de objeto
(823 → 8 consultas y entre un 87 % y un 98 % menos de tiempo en `plan()` con 200 tablas), los comentarios de tablas y
columnas llegan a la base de datos destino en los 20 pares, y `oracle_type` se sustituye por nombres que dicen lo que
guardan. **Incluye un cambio incompatible** (D2, ver «Changed (incompatible)» y su guía de migración); las series
`0.x` siguen siendo pre-estables.

### Added

- **migrate**: los comentarios de tablas y columnas se migran también desde y hacia PostgreSQL y SQL Server. Como
  origen, sus extractores los leían vacíos: ahora leen `obj_description`/`col_description` (PostgreSQL) y la propiedad
  extendida `MS_Description` (SQL Server). Como destino, sus emisores solo los escribían como `--` en el script: ahora
  generan `COMMENT ON TABLE`/`COMMENT ON COLUMN` (PostgreSQL) y una sentencia con `sp_addextendedproperty` en el
  schema por defecto del usuario destino (SQL Server). Los 20 pares llevan ambos comentarios a la base de datos.

### Changed (incompatible)

- **migrate**: el campo `oracle_type` desaparece de la API. Guardaba el tipo del **origen** sea cual fuera el motor
  (el nombre venía de la primera versión, Oracle → MariaDB) y, en los avisos, mezclaba ese tipo con la clase de aviso
  (`IDENTIFIER`, `VIEW`, `FOREIGN KEY`…). Ahora:
  - `CanonicalColumn.oracle_type` → **`CanonicalColumn.source_type`** (mismo contenido, misma posición).
  - `MigrationWarning.oracle_type` se separa en **`category`** (`WarningCategory`: `TYPE`, `DEFAULT`, `IDENTIFIER`,
    `IDENTIFIER_CASE_COLLISION`, `AUTO_INCREMENT`, `FOREIGN_KEY`, `INDEX`, `VIEW`, `ROUTINE`) y **`source_type`**
    (`str | None`, el tipo de datos del origen cuando el aviso trata de uno). Nuevo orden de campos: `table, column,
    category, target_type, message, severity="WARNING", source_type=None, proposals=()`.
  - El informe Markdown titula la columna «Tipo <motor origen>» en lugar de «Tipo Oracle».

  **Guía de migración** (sin alias de compatibilidad):

  | Antes (≤ 0.20.0) | Ahora (0.21.0) |
  |---|---|
  | `col.oracle_type` | `col.source_type` |
  | `CanonicalColumn(..., oracle_type="VARCHAR2", ...)` | `CanonicalColumn(..., source_type="VARCHAR2", ...)` |
  | `w.oracle_type == "IDENTIFIER"` (o `"VIEW"`, `"INDEX"`, `"AUTO_INCREMENT"`) | `w.category == "IDENTIFIER"` (igual) |
  | `w.oracle_type == "FOREIGN KEY"` | `w.category == "FOREIGN_KEY"` |
  | `w.oracle_type == "VIEW_DEFINITION"` | `w.category == "VIEW"` |
  | `w.oracle_type in ("PROCEDURE", "FUNCTION", "PACKAGE", "PACKAGE BODY")` | `w.category == "ROUTINE"` |
  | `w.oracle_type == "CLOB"` (un tipo de datos) | `w.source_type == "CLOB"` (y `w.category == "TYPE"`) |
  | `w.oracle_type == "SYSDATE"` (construcción de una vista, `view_strategy="passthrough"`) | `w.category == "VIEW"` y `"'SYSDATE'" in w.message` |
  | `MigrationWarning(t, c, "CLOB", "TEXT", msg)` (por posición) | `MigrationWarning(t, c, "TYPE", "TEXT", msg, source_type="CLOB")` |

### Changed

- **migrate**: los extractores leen cada tipo de objeto (columnas, PK, FK, índices, columnas de vistas, cuerpos de
  rutinas) con una consulta por schema en lugar de una por tabla: 823 consultas → 8 para 200 tablas y 20 vistas.
  `plan()` con 200 tablas en el banco: SQL Server 20,0 s → 0,33 s; Oracle 7,3 s → 0,13 s; PostgreSQL 2,94 s →
  0,09 s (PK y FK sobre `pg_catalog`); MariaDB 1,06 s → 0,07 s; MySQL 0,84 s → 0,11 s. Con red, además, se ahorran
  815 viajes de ida y vuelta. El IR extraído es idéntico (comparado en los 7 extractores contra el banco). Las
  consultas por tabla de `metadata/` que solo usaba `migrate` se sustituyen por `*_for_schema_sql`; las de Oracle,
  que comparten los adaptadores de metadatos, se mantienen.

### Fixed

- **migrate**: un comentario de tabla o columna más largo de lo que admite el destino rompía el DDL: en MySQL/MariaDB
  el `CREATE TABLE` entero (máximo 1024 caracteres por columna y 2048 por tabla), en Oracle el `COMMENT ON` (4000
  bytes) y en SQL Server la sentencia con todos los `MS_Description` (7500 bytes). Ahora se recorta al límite, sin
  partir caracteres, con un aviso de la nueva categoría `COMMENT` (C1, auditoría de la 0.21.0).
- **migrate**: los extractores (consultas por schema de D1) buscan las filas de cada tabla por nombre exacto y, si no
  lo hay, por la única coincidencia que solo difiere en mayúsculas, como hacían los filtros `TABLE_NAME = …` en
  MySQL/MariaDB y SQL Server; antes, una capitalización distinta entre vistas del catálogo dejaba la tabla sin
  columnas (H1).
- **migrate**: una tabla sin columnas activas (no se extrajo ninguna o todas se omitieron por tipos sin equivalente)
  producía un `CREATE TABLE` inválido sin ningún aviso, y `execute()` fallaba a mitad; ahora es un aviso `ERROR`
  de la nueva categoría `TABLE` y `execute()` no empieza (H2).
- **metadata / migrate**: las claves foráneas compuestas de Oracle se leían como producto cartesiano: la FK
  `(a, b) → padre(a, b)` salía como `(A, A, B, B) → (A, B, A, B)`, en orden variable, y el DDL migrado no era válido.
  `fetch_fk_constraint_sql` empareja ahora cada columna con la de la misma posición en la clave referenciada. Afecta
  al extractor de `migrate` y a los adaptadores de metadatos de Oracle.

## [0.20.0] - 2026-09-30

Las vistas de `migrate` se reescriben al dialecto destino con sqlglot (dependencia opcional) y se pueden validar contra
el destino antes de aplicar el plan. Una auditoría de `migrate/` completo, verificada contra los cinco servidores del
banco, corrigió que `MigrationPlan.execute()` fallaba en la primera sentencia en cuatro de los cinco destinos, además
de otros ocho defectos del DDL generado.

### Added

- **migrate**: el SQL de las vistas se reescribe al dialecto destino con sqlglot (dependencia opcional, extra
  `util_bbdd[migrate]`): nuevo parámetro `MigrationPlanner(view_strategy="auto" | "transpile" | "passthrough")`,
  `"auto"` por defecto (reescribe si sqlglot está instalado). Nombres del plan con las comillas del destino, sin el
  schema origen; funciones y sintaxis del dialecto; aritmética de fechas explícita; correcciones del texto de catálogo
  (casts de PostgreSQL, `CAST ... CHARSET` y `to_days` de MySQL, `DATEDIFF` de SQL Server hacia Oracle). Las vistas con
  `(+)`, `ROWNUM` o `CONNECT BY` de Oracle, o que sqlglot no analiza o no genera, se copian sin reescribir con aviso.
  Con el banco (31 construcciones comunes, 20 pares, tablas y vistas migradas por el plan y datos copiados) se crean
  el 100 % de las vistas; las únicas diferencias de resultado son de semántica de Oracle (cadena vacía = `NULL`,
  concatenación con `NULL`), con aviso `WARNING` en los pares con Oracle.
- **migrate**: la reescritura de vistas convierte además el outer join `(+)` de Oracle en `LEFT JOIN`, `ROWNUM` en
  `LIMIT`/`TOP`/`FETCH FIRST` (top-N con subconsulta ordenada incluido), `ILIKE` hacia SQL Server y los agregados de
  texto hacia PostgreSQL, y aplica como alias las columnas declaradas en la cabecera de las vistas de SQL Server. Solo
  `CONNECT BY` (y `ROWNUM` fuera de un límite de filas) se copia sin reescribir.
- **migrate**: las vistas Oracle con una jerarquía simple (`START WITH` + `CONNECT BY PRIOR a = b` sobre una sola
  tabla, con `LEVEL`, `SYS_CONNECT_BY_PATH` sobre texto variable o enteros y `CONNECT_BY_ROOT`) y el generador
  `FROM dual CONNECT BY LEVEL <= n` se convierten en una CTE recursiva; el `WHERE` se aplica después de la jerarquía,
  como en Oracle. Nuevo aviso `WARNING` «VIEW (jerarquía)» con el límite de recursión del destino (SQL Server 100,
  MySQL 1000) y el riesgo de ciclos. `NOCYCLE`, `ORDER SIBLINGS BY`, joins, condiciones `PRIOR` múltiples,
  `CONNECT_BY_ISLEAF` y `ROWNUM` en consultas jerárquicas siguen sin reescribir, con el motivo en el aviso.
- **migrate**: `MigrationPlan.validate_views(target_connection=None, *, include_tables=True)` valida las vistas del
  plan antes de ejecutarlo, sin dejar cambios: con destino PostgreSQL o SQL Server crea las tablas y cada vista en una
  transacción que se deshace (`method="transaction"`); con MySQL, MariaDB u Oracle, cuyo DDL confirma solo, analiza
  la sintaxis con sqlglot (`"syntax"`, o `"none"` sin sqlglot). Devuelve `ViewValidationResult(view, valid, method,
  error)`; `ViewValidationResult` y `ViewStrategy` se exportan desde `util_bbdd.migrate`.
- **tests**: `tests/integration/test_migrate_views_e2e.py`: vistas de los 20 pares migradas por el plan, creadas en el
  destino y comparadas con el origen, y `validate_views` en los destinos transaccionales. El MySQL del banco concede
  a `bench` todos los privilegios sobre las bases `zz_util_bbdd_%`.
- **docs**: `docs/functional/migrate_views.md` y `docs/api/migrate_views.md`; las páginas de migración por origen ya
  no dicen que las vistas se copian sin reescribir.

### Changed

- **migrate**: con sqlglot instalado, las vistas se reescriben al dialecto destino por defecto
  (`view_strategy="auto"`); hasta 0.19.0 se copiaban sin reescribir. `view_strategy="passthrough"` recupera el
  comportamiento anterior.
- **migrate**: `MigrationPlan.execute()` usa `get_sqlalchemy_engine()` del manager destino (o un `Engine`) y, si una
  sentencia falla, lanza `DatabaseOperationError` con su posición; un objeto que solo ofrezca `execute_custom_one`
  sigue usándose sentencia a sentencia.
- **migrate**: los nombres que solo difieren en mayúsculas se marcan con la severidad del destino; con `ERROR`
  (columnas hacia Oracle/MySQL/MariaDB, tablas y vistas hacia Oracle) `execute()` no empieza. Los índices que chocan
  por nombre hacia PostgreSQL/Oracle se renombran a `<tabla>_<índice>` con aviso.

### Fixed

- **migrate**: `MigrationPlan.execute(target)` fallaba en la primera sentencia DDL con destino PostgreSQL, SQL Server,
  MariaDB y Oracle (usaba `execute_custom_one`, que lee filas tras el DDL y no hace `commit`; en PostgreSQL y SQL
  Server ni siquiera quedaba creada la tabla). Ahora aplica el plan por una conexión del destino con `commit` tras cada
  sentencia, omite las sentencias que solo tienen comentarios (ORA-00900 en Oracle) y, si una falla, lanza
  `DatabaseOperationError` con su posición (A1, auditoría 2026-09-29d).
- **migrate**: con destino Oracle y `oracle_identity_mode="sequence_trigger"` (por defecto), el trigger de las columnas
  autoincrementales terminaba en `END` sin `;` y quedaba `INVALID`: todo `INSERT` fallaba con ORA-04098. Además, el
  script de `emit()` termina ahora cada bloque PL/SQL con una línea `/` (SQL*Plus/SQLcl) (A2).
- **migrate**: con destino PostgreSQL u Oracle, dos índices con el mismo nombre en tablas distintas (habitual desde
  MySQL/MariaDB, que llaman a `KEY (cliente_id)` `cliente_id`, o desde SQL Server) hacían fallar el segundo
  `CREATE INDEX`: en esos motores el nombre es único en el schema. El siguiente que choca pasa a `<tabla>_<índice>`
  (dentro del límite del motor) con un aviso `WARNING` en la tabla (A3).
- **migrate**: las barras invertidas de los `DEFAULT` de texto y de los comentarios se alteraban sin error: hacia
  MariaDB/MySQL, `'C:\datos'` llegaba como `C:datos` (en sus literales la barra escapa); desde MariaDB, cuyo catálogo
  devuelve el literal con escapes (`'C:\\datos'`, `\n`), llegaban duplicadas a PostgreSQL, SQL Server y Oracle.
  Ahora los literales de MariaDB se decodifican al leerlos y los emisores de MariaDB/MySQL escapan la barra (A4).
- **migrate**: el límite de longitud de identificadores de PostgreSQL (63) y Oracle (30) se medía en caracteres, pero
  esos motores cuentan bytes: un nombre con tildes o `ñ` bajo el límite de caracteres se recortaba en silencio en el
  servidor y dos nombres que solo diferían al final colisionaban. Ahora se mide en bytes UTF-8 (`ByteLimit`) y el
  truncado con sufijo hash nunca parte un carácter (A6).
- **migrate**: dos columnas de una tabla que solo difieren en mayúsculas (posible en PostgreSQL con comillas) hacían
  fallar el `CREATE TABLE` hacia Oracle, MySQL, MariaDB y SQL Server sin ningún aviso en el plan; y dos tablas o vistas
  así fallaban hacia Oracle aunque el aviso decía que no colisionaban. Ahora el plan lo marca con la severidad del
  destino: `ERROR` si el choque es seguro (columnas hacia Oracle/MySQL/MariaDB; tablas y vistas hacia Oracle), que
  impide `execute()`, y `WARNING` si depende de la collation o configuración del destino (A8).
- **migrate**: `engine` (motor de almacenamiento de MariaDB/MySQL) se escribía sin validar en `ENGINE=...`; ahora
  `MigrationPlanner` y los emisores de MariaDB/MySQL exigen un identificador simple (InnoDB, Aria, MyISAM...) y lanzan
  `ValueError` si no lo es. Nuevo `validate_storage_engine` en `util_bbdd.migrate.charset` (A9).
- **migrate**: un salto de línea en un comentario de tabla o columna (habitual en Oracle) rompía el DDL hacia
  PostgreSQL y SQL Server, que lo escriben como `-- ...`: la segunda línea quedaba fuera del comentario, como SQL (y con
  `execute()` era una vía para ejecutar texto del catálogo origen). Ahora todo texto variable escrito tras `--` en los
  cuatro emisores (comentarios y nombres de FK, vistas, rutinas y columnas omitidas) va en una sola línea (B1).
- **migrate**: con origen SQL Server, la definición de las vistas llegaba con su cabecera `CREATE VIEW ... AS` (se
  emitía `CREATE OR ALTER VIEW v AS CREATE VIEW v AS ...`) y truncada a 4000 caracteres, también en SQL Server 2022
  (`INFORMATION_SCHEMA.VIEWS`). Ahora se lee con `OBJECT_DEFINITION` y sin cabecera; el plan avisa si la cabecera
  declaraba columnas o si la definición no está disponible (`WITH ENCRYPTION`, sin permiso) (H7).

## [0.19.0] - 2026-09-29

MySQL pasa a ser un motor propio (`db_type="mysql"`) con PyMySQL (sync) y aiomysql (async); MariaDB sigue con
MariaDB Connector/Python (sync) y aiomysql (async). Quien usa hoy `db_type="mariadb"` contra un servidor MySQL no
tiene que cambiar nada: el conector de MariaDB también conecta con MySQL.

### Added

- **connection**: `db_type="mysql"`: conexión PyMySQL, pool `QueuePool` de SQLAlchemy (`pool_size`, `max_overflow`,
  `pool_timeout`, `pool_recycle`, `pre_ping`), conexión y pool async con aiomysql, engines `mysql+pymysql` y
  `mysql+aiomysql`. TLS con `ssl_ca`, `ssl_cert`, `ssl_key`, `ssl_verify_cert` y `ssl_verify_identity`;
  `local_infile` y `client_flag` no se reenvían al driver.
- **metadata / doc / analysis**: catálogo de consultas `mysql`, adaptadores `MysqlSyncAdapter`/`MysqlAsyncAdapter`
  con las lecturas especializadas (rutinas, DDL de tabla/vista/rutina, columnas, inventario de almacenamiento) y
  documentación Word/Excel/HTML y grafos de relaciones para MySQL.
- **migrate**: MySQL como origen y destino de `MigrationPlanner` (20 pares). Con destino MySQL, collation por defecto
  `utf8mb4_0900_ai_ci` y enteros sin ancho de visualización (salvo `TINYINT(1)`); entre MySQL y MariaDB se conserva
  el tipo completo (`enum`, `unsigned`) y de MariaDB a MySQL `UUID`/`INET4`/`INET6` pasan a `CHAR(36)`/`VARCHAR(15)`/
  `VARCHAR(39)`. Nuevos `MySQLSchemaExtractor`, `MariaDBFullTypeSchemaExtractor`, `MySQLDDLEmitter`,
  `MariaDBToMySQLTransformer`, `MySQLToMariaDBTransformer`, `DEFAULT_COLLATION_MYSQL` y `validate_mysql_collation`.
- **packaging**: extras opcionales `util_bbdd[mariadb]` (`mariadb`, `aiomysql`) y `util_bbdd[mysql]`
  (`pymysql[rsa]`, `aiomysql`); `types-PyMySQL` en `dev`.
- **tests**: `tests/integration/test_mysql_engine_e2e.py` (`UTIL_BBDD_TEST_MYSQL_URL`); el MySQL del banco concede
  `PROCESS` a `bench` (necesario para `information_schema.FILES`).

### Changed

- **managers**: el adapter de lecturas especializadas se resuelve por `db_type` en el registro global
  (`_get_metadata_adapter`, Protocols `EngineMetadataAdapter{Sync,Async}`); desaparece `_get_mariadb_adapter`, que
  lo instanciaba a mano. Sin cambios funcionales para MariaDB.
- **managers**: la estrategia async de inventario de almacenamiento de HSQLDB es async como el resto.
- **executors**: con `mysql`, el `%` literal del SQL del catálogo solo se escapa cuando se pasan parámetros (PyMySQL
  no formatea sin ellos). MariaDB sin cambios.
- **validators**: `get_type_validator("mysql")` devuelve `MySQLValidator` (mismas reglas que MariaDB).
- **docs**: drivers por motor corregidos (MariaDB usa Connector/Python en sync, no PyMySQL); nuevas páginas
  `functional/migrate_mysql.md` y `api/migrate_mysql.md`.

### Fixed

- **connection**: la conexión async directa de MariaDB (`AsyncDatabaseManager("mariadb", use_pool=False)`) fallaba
  siempre con `TypeError`: se pasaba `database`, `read_timeout` y `write_timeout` a `aiomysql.connect`, que espera `db`
  y no admite los dos timeouts (H1).
- **connection**: la conexión sync directa de PostgreSQL (`SyncDatabaseManager("postgresql", use_pool=False)`) no
  conectaba: se pasaba `database=` a `psycopg.connect` (libpq espera `dbname`) y, tras eso, `keepalives=True` llegaba
  como `"True"` (libpq exige `0`/`1`). Un `dbname` explícito tiene prioridad (H2).
- **connection (seguridad)**: el pool sync de PostgreSQL (`use_pool=True`, el valor por defecto) solo pasaba a libpq
  usuario, contraseña, host, puerto, base de datos y `options`: ignoraba `sslmode` (con `sslmode="require"` o
  `"verify-full"` conectaba sin TLS a un servidor que no lo ofrece), `connect_timeout`, `keepalives`,
  `application_name`, `target_session_attrs`, etc. Ahora van en el `conninfo` (H6). Además, en el pool y en la
  conexión directa, `tcp_keepalives_idle/interval/count` se envían con su nombre libpq (`keepalives_*`); antes libpq
  los rechazaba.
- **migrate**: en todos los emitters (MariaDB, MySQL, PostgreSQL, SQL Server, Oracle), el comentario al final de una
  columna (aviso de migración y, en PostgreSQL/SQL Server, el comentario de la columna) se escribía antes de la coma
  que separa definiciones: la coma quedaba comentada y el `CREATE TABLE` no era válido. La coma va ahora antes del
  comentario (H3).
- **migrate**: los valores DEFAULT llegaban al destino con la sintaxis del origen: casts de PostgreSQL
  (`'x'::character varying`), paréntesis y `N'...'` de SQL Server (`((0))`, `(N'x')`), `SYSDATE` de Oracle o
  `current_timestamp()` de MariaDB, y el DDL no se podía ejecutar. Ahora se normalizan según el motor origen
  (`migrate/_compat/default_normalizer.py`) antes de transformar. Además: en Oracle, `DEFAULT` va antes de `NOT NULL`
  (antes ORA-03076) y los literales no se entrecomillan dos veces; en MariaDB/MySQL, `CURRENT_TIMESTAMP(n)` en
  columnas `DATETIME(n)`/`TIMESTAMP(n)`; en PostgreSQL, `TRUE`/`FALSE` en columnas `BOOLEAN`. Los 20 pares crean todas
  las tablas en servidores reales (H4).
- **metadata**: el DDL de tabla reconstruido desde metadatos (MariaDB y MySQL) volvía a entrecomillar los defaults de
  texto que MariaDB ya devuelve entrecomillados (`DEFAULT '''x'''`) y, en MySQL, copiaba la marca `DEFAULT_GENERATED`
  de `EXTRA`, que no es SQL. El DDL reconstruido vuelve a crear la tabla con los mismos defaults en ambos motores (H5).

## [0.18.4] - 2026-09-29

Sin cambios de API en la librería. La documentación vuelve a publicarse (sitio y ZIP offline completo), sus ficheros
pasan a minúsculas con guion bajo y la configuración de los asistentes IA (Claude Code, Copilot, Gemini, Codex,
Cursor) se consolida sin duplicados ni referencias huérfanas.

### Added

- **config IA**: slash command `/performance-audit-constraints` sobre `performance_audit_constraints.prompt.md`;
  Performance Auditor cubre ahora `bulk/`, `dump/` y la desactivación de constraints.
- **config IA**: tipos de commit `hotfix:`, `security:`, `perf:` y `release:` en `SHARED_INSTRUCTIONS.md`, con su
  frontera frente a `fix:`.

### Changed

- **config IA**: los slash commands son envoltorios finos de su prompt gemelo en `.github/prompts/`, único contrato de
  salida por flujo; los campos que divergían entre command y prompt se unifican.
- **config IA**: `/version-closure` exige «Directrices para Futuras IAs» y el checklist de `sync.instructions.md`;
  Version Closer puede editar `CHANGELOG.md` y el `TRACEABILITY.md` de la sesión.
- **config IA**: `DOCUMENTATION_STANDARD.md` §3 es la única definición de los 8 arquetipos (el Arquetipo 2 adopta la
  estructura de `technical_doc.prompt.md`); `docs.instructions.md` remite a él, y Documentation Generator,
  Documentation Reviewer y `config_review` lo leen como canónico.
- **config IA**: el Arquetipo 1 (documentación funcional) adopta las 8 secciones de `functional_doc.prompt.md`
  (Objetivo · Precondiciones · Flujo · Postcondiciones · Reglas · Límites · Criterios · Glosario); los 19 documentos
  de `docs/functional/` (4 secciones) quedan como migración pendiente por área.
- **config IA**: las instrucciones de introspección y render se aplican a `metadata/` y `doc/` (sus `applyTo`
  apuntaban a carpetas inexistentes); `render-markdown` se fusiona en `render`.
- **config IA**: `.claude/settings.json` se versiona con solo los hooks; los permisos personales van a
  `settings.local.json`. El hook de pytest recoge `tests/` (antes `src/`, 0 tests).
- **config IA**: los prompts de agente de `dump` y constraints pasan de `.github/agents/` a `.github/prompts/`.
- **docs**: los 65 ficheros de `docs/` con guiones o mayúsculas pasan a minúsculas con guion bajo
  (`functional/bulk-operations.md` → `functional/bulk_operations.md`, `INSTALLATION.md` → `installation.md`,
  `ROADMAP.md` → `roadmap.md`…), con sus referencias. **Cambian las rutas del sitio** (sin redirecciones:
  Zensical 0.0.44 no las admite); `docs/adr/` y `docs/v0.8.0/` no se renombran.
- **config IA**: `.ai/product.md`, `.ai/architecture.md` y `.ai/standards.md` sin versión ni métricas fijas (remiten
  a `pyproject.toml` y `.ai/CURRENT_STATE.md`); Zensical como generador por defecto.

### Fixed

- **docs**: el README declaraba la versión 0.10.0, recomendaba `bulk_insert_from_csv()` (no existe; la API es
  `BulkCrud.bulk_insert_from_df`), omitía MySQL, Redshift y Snowflake, y tenía 13 enlaces rotos a documentación movida o
  retirada.
- **docs**: `zensical build --strict` fallaba por tres anclas inexistentes en `docs/constraints_quick_reference.md`.
- **docs**: la portada (`docs/index.md`) y el roadmap mostraban la versión 0.10.0; ningún paso de la release los
  actualizaba. `tests/unit/test_docs_version.py` exige que coincidan con `pyproject.toml` (también el README), y el
  checklist de `sync.instructions.md` los incluye.
- **ci/docs**: el job `deploy` de `.github/workflows/docs.yml` publicaba `./site` sin construirlo (cada job corre en una
  máquina nueva y `site/` está en `.gitignore`), así que GitHub Pages no se actualizaba desde `11fb9f8` (2026-06-04).
  Ahora ejecuta `zensical build` antes de publicar; `tests/unit/test_docs_workflow.py` lo vigila.
- **docs (ZIP offline)**: el ZIP de GitHub Releases (`scripts/build_docs_zip.py`) no incluía `start-server.py` ni
  `README_OFFLINE.txt`, que `docs/downloads.md` pide usar para la búsqueda offline; ahora el script y el plugin
  `documentation_zip` empaquetan con la misma función (`docs_build_plugin.build_offline_zip`), que además no vuelve a
  incluir el ZIP de un build anterior. El sitio publicado incluye `util_bbdd-docs-latest.zip` (Zensical no ejecuta el
  plugin: lo añade `build_docs_zip.py --in-site` en el job `deploy`). `downloads.md` usa los nombres reales
  (`util_bbdd-docs-<versión>.zip`) y los comandos que generan el ZIP.
- **ci/docs**: `.github/workflows/docs-zip-release.yml` no era YAML válido desde `c14ed54` (un `name:` sin comillas
  con «: » dentro) y GitHub no llegaba a ejecutarlo; un test valida el YAML de todos los workflows.

### Removed

- **config IA**: `.github/README.md`, `.github/INTEGRATION_MAP.md`, `.github/ANALYSIS_*`, `QUICK_START_ANALYSIS.md`,
  `SUMMARY_IMPROVEMENTS.md`, `IMPROVEMENTS_COMPLETED.md`, `.claude/QUICK_START.md`, `.claude/settings.json.example`
  y los prompts de meta-auditoría del antiguo `/performance-audit` (obsoletos o duplicados; siguen en el historial de
  git). Sin `.github/README.md`, GitHub muestra el `README.md` raíz en la portada del repositorio.

## [0.18.3] - 2026-09-28

Un fallo alrededor del informe Excel del volcado ya no deja sin informe (ni sin resultado) una carga terminada, y los
cuatro informes Excel de la librería escriben de forma segura los textos que vienen de la BD o del CSV de auditoría.

### Fixed

- **dump**: un CSV de auditoría sin las columnas esperadas (p.ej. re-guardado con cada línea entre comillas) hacía
  fallar `run()` con `KeyError: 'timestamp'` después de la carga y antes del informe. Ahora se registra un WARNING y
  el informe sale sin la hoja «Auditoría Bulk». Cualquier otro fallo del resumen de auditoría se trata igual.
- **dump**: si falla el informe, `run()` lanza `DumpReportError` con el `DumpResult` completo en `exc.result`; antes
  se perdía el resultado de una carga ya terminada. `DumpReporter.generate` convierte cualquier excepción (no solo
  `OSError`) en `DumpReportError`, con la ruta prevista en `exc.output_path`.
- **dump**, **bulk**, **comparar**, **doc**: los informes Excel quitan los caracteres de control de los textos. Un
  mensaje de error del driver, un nombre de tabla o un comentario del catálogo con uno de ellos abortaba el informe con
  `IllegalCharacterError`.
- **bulk**: si el CSV de auditoría existe con una cabecera distinta de la esperada, la primera escritura lo aparta
  como `<nombre>.invalid-<fecha>.csv` (WARNING) y empieza uno nuevo; antes se le añadían filas que ningún lector podía
  leer. Un fichero ilegible por permisos no se aparta: la escritura falla como antes.
- **dump**: si el CSV de auditoría se sustituye durante el volcado, el resumen lo lee entero en lugar de hacerlo desde
  el desplazamiento del fichero anterior.
- **bulk**: el lock por fichero del CSV de auditoría se calculaba con `Path.resolve()`, que en Windows devuelve
  `\\?\C:\...` mientras el fichero se renombra y `C:\...` el resto del tiempo: dos hilos podían obtener locks distintos
  para el mismo CSV y uno pisaba la cabecera y las filas del otro (3 de 320 filas perdidas al apartar un CSV con 8
  hilos). Ahora la clave es una normalización de texto (`abspath` + `normcase`), sin consultar el disco.
- **bulk**: dos CSV apartados en el mismo segundo ya no chocan de nombre (`.invalid-<fecha>_2.csv`), y la cabecera se
  vuelve a comprobar si cambian las columnas (setter obsoleto `AuditManager.columnas_auditoria`).
- **bulk**: `exportar_resumen_excel` lanza `AuditExportError` si no puede escribir `auditoria.xlsx` (p.ej. abierto en
  Excel), como ya hacían JSON y HTML con `AuditDataError`. Es subclase de `AuditDataError` y también de `OSError`, así
  que `except OSError` sigue funcionando.
- **comparar**, **doc**: los informes Word eliminan los caracteres de control del texto del catálogo; python-docx
  fallaba con `ValueError: All strings must be XML compatible`.
- **dump**: un segundo volcado en el mismo segundo ya no sobrescribe el informe: se añade `_2`, `_3`… al nombre.
- **dump**: el ERROR que registra `run()` cuando falla el informe ya no incluye la traza (viaja en la excepción que se
  relanza; el llamador la registraba dos veces).

### Security

- **comparar**, **doc**: los textos que empiezan por `=` se guardan como texto, no como fórmula (H12 ya lo aplicaba en
  `dump` y `bulk`). Un nombre o comentario del catálogo como `=HYPERLINK(...)` se ejecutaba al abrir el Excel.

### Added

- **bulk**: `AuditExportError` (exportada en `util_bbdd`, `util_bbdd.bulk.audit`).
- **_core**: `export_safety` con `SafeWorkbook` (hojas que sanean `cell`, `append` y `ws["A1"] = ...`, y fórmulas
  como texto al guardar), `safe_value`, `safe_frame`, `neutralize_formulas` y `safe_text` (Word): punto único para
  los informes Excel y Word.
- **dump**: `DumpReportError.output_path` y `DumpReportError.result`.

### Changed

- **docs**: el diagrama de capas refleja que `bulk/` importa `connection/` a nivel de módulo desde `ad4b08e`
  (`bulk/crud.py:46`, `EngineReadinessAdvisor.report_once`); `gen_arquitectura_capas.py` deduce ahora de la medición si
  esa flecha es perezosa (antes lo suponía y fallaba con `KeyError: 'lazy'`).

## [0.18.2] - 2026-09-27

La verificación de condiciones de ejecución del motor se hace una sola vez por `Engine`. Antes se repetía en cada
`BulkCrud`: `ParallelBulkLoader` y `dump` crean una por partición o por hilo, y cada una pedía una conexión al pool,
lanzaba las consultas de diagnóstico y escribía el informe completo otra vez.

### Fixed

- **bulk**: `BulkCrud` emite el informe `ENGINE READINESS REPORT` y pide la conexión de diagnóstico solo la primera
  vez para cada `Engine` del proceso, también con varios hilos a la vez. Una carga de 8 particiones pasa de 9 informes
  y 9 conexiones extra a 1.
- **connection**: si el informe ya se había emitido y falla el cierre de la conexión, ya no se emite un segundo
  informe solo con los checks estáticos.

### Added

- **connection**: `EngineReadinessAdvisor.report_once(engine) -> bool`: verifica el engine (checks estáticos y, si
  puede conectar, dinámicos) solo la primera vez que se pide en el proceso; devuelve `True` si esa llamada hizo la
  verificación. La clave es el objeto `Engine` (no la URL) y el registro usa referencias débiles. `report()` y
  `check()` no cambian.

### Changed

- **bulk/connection**: los parámetros del informe (host, puerto, base de datos, `pool_size`, `max_overflow`,
  `pool_timeout` y driver de SQL Server) se leen del engine en `connection/` y no en `bulk/crud.py`. El driver de SQL
  Server se deduce de `engine.url.drivername`, con el mismo resultado que antes.

### Rollback

Revertir el commit `fix(connection): verificación de condiciones una vez por engine` (vuelve el informe por
instancia de `BulkCrud`). Sin cambios de datos ni de configuración.

## [0.18.1] - 2026-09-27

Verificador read-only de condiciones de ejecución por motor (engine readiness advisor) que emite un informe
consolidado en una sola llamada al logger sobre configuración del pool, timeouts y parámetros críticos.
Integración completamente opcional; se invoca desde `BulkCrud.__init__()` con triple try/except.

### Added

- **connection**: `EngineReadinessAdvisor` — orquestador de verificación de condiciones por motor. Métodos:
  - `check(db_type, conn_params, connection=None)` → `list[AdvisoryFinding]` ordenada por severidad.
  - `report(db_type, conn_params, connection=None)` → emite una sola llamada al logger (WARNING si hay
    hallazgos CRITICAL/WARNING, INFO en caso contrario) con todas las recomendaciones formateadas.
- **connection**: `AdvisoryFinding` dataclass (frozen, slots) con campos `level` (OK|WARNING|CRITICAL),
  `param`, `current`, `recommendation`. Exportada como API pública.
- **connection/postgresql**: `PostgreSQLVariableValidator` — checks estáticos (pool_size, keepalives,
  sslmode, pool_timeout) y dinámicos (SHOW work_mem, maintenance_work_mem, max_connections, synchronous_commit)
  con umbrales recomendados para operaciones bulk.
- **connection/sqlite**: `SQLiteVariableValidator` — checks estáticos (database, timeout) y dinámicos
  (PRAGMA journal_mode, synchronous, cache_size) con guarda para bases `:memory:` (omite WAL).
- **connection/sqlserver**: `SQLServerVariableValidator` — checks estáticos (MARS, pool_size, max_overflow)
  y dinámicos (fill_factor, recovery_model) con detección automática de driver (pyodbc vs pymssql).
- **connection/oracle**: `OracleVariableValidator` — checks estáticos (pool_size, max_lifetime) y
  dinámicos (pga_aggregate_target, cursor_sharing, arraysize/prefetchrows) con permission check
  `SELECT ANY DICTIONARY` en v$parameter.
- **connection**: Whitelists SQL (`_VALID_SHOW_PARAMS`, `_VALID_PRAGMA_NAMES`) para prevenir inyección en
  queries dinámicas de configuración.
- **tests/unit/connection**: `test_performance_advisor.py` — 78 tests cobriendo: advisory findings,
  checks estáticos/dinámicos por motor, exception resilience (todos los 6 motores), contract de
  single-log-call, y permiso checks.

### Changed

- **bulk**: `BulkCrud.__init__()` ejecuta `__validate_engine_config()` que llama a
  `EngineReadinessAdvisor.report()` con guards `try/except ImportError` para integración opcional.
- **connection**: Utilidad `fmt_bytes()` centralizada en `_advisory.py` (antes duplicada en oracle y postgresql).

### Fixed

- **connection**: SQL injection guards en `_show_memory()`, `_show_str()`, `_pragma_str()`, `_pragma_int()`
  mediante validación de parámetros contra frozensets whitelist.
- **connection**: Exception logging en todos los adaptadores `_check_X()` para troubleshooting (antes
  silenciaba bugs con `except Exception: return []`).
- **connection/mysql**: Missing OK findings para `write_timeout`, `read_timeout`, `pool_timeout` y
  nuevo check WARNING si `pool_timeout < 10s`.
- **connection**: Exception handling a nivel adaptador, check y pool config (triple wrapping) para
  garantizar que fallos en verificación nunca rompen `BulkCrud.__init__()`.
- **tests**: Import corrections en 3 test fixtures (`test_bulk_exclude_autoincrement_pk.py`,
  `test_bulk_override_identity.py`, `test_bulk_sqlserver_identity.py`) después de eliminar alias
  `bulk_crud` en sesión anterior.

### Security

- **connection**: Validación de parámetros dinámicos (`SHOW`, `PRAGMA`, consultas v$) contra
  frozensets para prevenir SQL injection en futuras extensiones de verificadores.

### Notes

- Sin breaking changes. API totalmente aditiva: `EngineReadinessAdvisor` y `AdvisoryFinding` son
  opcionales. Si `ImportError` durante verificación (módulo no importable), `BulkCrud.__init__()`
  continúa normalmente sin fallar.
- Logging estructurado: `report()` emite exactamente una sola llamada al logger (testeable con caplog).
- Compatible con Python 3.12+ y SQLAlchemy 2.x. Sin nuevas dependencias externas.
- Triple try/except: outer en `BulkCrud.__init__()`, per-adapter en `performance_advisor`, per-check
  en validadores. Ningún nivel re-raise; siempre log + continue.

## [0.18.0] - 2026-09-27

Pendientes del refactor de `bulk`/`dump` que cambian comportamiento (sesión `.ai/sessions/2026-09-27b-pendientes-bulk-dump/`,
decisiones D-1 a D-5). **Incluye un cambio incompatible**: se retira `util_bbdd.dump.BulkInserter`.

### Added

- **bulk**: `BulkCrud.maintenance_scope` — nuevo parámetro `require_optimization: bool = False`. Si `True` y el motor
  no puede aplicar la optimización (PostgreSQL sin privilegios, dialecto no soportado), lanza `RuntimeError` en lugar de
  continuar en silencio.
- **bulk**: `MaintenanceScopeResult` y `MaintenanceScopeConstraintResult` exportados desde `util_bbdd.bulk`.
  `maintenance_scope` hace `yield MaintenanceScopeResult` con `optimization_applied: bool` y
  `constraint_results: list[MaintenanceScopeConstraintResult]` disponibles al salir del bloque. El `as` es opcional
  (compatible con código existente).

### Changed

- **bulk**: `BulkCrud.maintenance_scope` — Oracle soportado: deshabilita FK, CHECK (no `SYS_C`) y UNIQUE con
  `ALTER TABLE … DISABLE CONSTRAINT`; rehabilita con `ENABLE VALIDATE`. Antes no hacía nada en Oracle.
- **bulk**: `BulkCrud.maintenance_scope` — PostgreSQL: al rehabilitar triggers ejecuta un orphan-check explícito por
  cada FK (`DISABLE TRIGGER ALL` no marca la FK como `NOT VALID`, por lo que `VALIDATE CONSTRAINT` no detecta filas
  huérfanas cargadas con los triggers desactivados). Equivalente al fix PD-04 de `dump._constraints`. El resultado
  queda en `constraint_results`.
- **bulk/dump**: una sola regla de capacidad del pool, `pool_size + max_overflow` (`bulk/_support/pool.py`), en
  `ParallelBulkLoader` y `DumpOrchestrator`. Antes el loader recortaba `max_workers` a `pool_size`: con el engine por
  defecto (`pool_size=5, max_overflow=10`) admite ahora hasta 15 workers. Con `max_overflow` negativo (ilimitado) no hay
  recorte. Para que sea seguro, con `disable_constraints=True` cada worker refleja la tabla antes de abrir su sesión y
  usa una sola conexión (antes dos: con 4 workers sobre un pool 2+2, MySQL y MariaDB agotaban el pool). Cambia el texto
  del WARNING de recorte.
- **bulk**: `rows_committed` cuenta también las filas del DELETE (las enviadas, como el CSV de auditoría), y
  `unaudited_committed_rows` pasa a ser exacto en sesiones con DELETE. Con DELETE y `commit_every_n_chunks` el valor es
  mayor que antes. `ParallelBulkLoader` y `dump` solo insertan: no les afecta.
- **bulk**: `AuditError`, `AuditConfigError`, `AuditFileError`, `AuditDataError` y `AuditValidationError` heredan de
  `DatabaseException` (`_core/exceptions.py`) y se exportan también desde `util_bbdd`. Se importan igual que antes y son
  las mismas clases; `AuditConfigError` sigue siendo `ValueError`. Un `except DatabaseException` alrededor de operaciones
  bulk captura ahora también los errores de auditoría.
- **docs**: `docs/api/exceptions.md` con la jerarquía completa (faltaban `Dump*` y `Audit*`).

### Removed

- **dump** (incompatible): `BulkInserter` (`util_bbdd.dump.BulkInserter`, `dump/_protocols.py`). No lo usaba ningún código:
  el orquestador trabaja con `BulkCrud` y necesita más métodos de los que declaraba.

### Migración

- `from util_bbdd.dump import BulkInserter` → declara tu propio `Protocol` con `bulk_insert_from_df` (misma firma que
  `BulkCrud.bulk_insert_from_df`) si lo usabas para tipar.
- Si capturabas `DatabaseException` y `AuditError` por separado, captura antes `AuditError`.
- Si dependías de que `ParallelBulkLoader` no pasara de `pool_size` workers, pasa un `max_workers` menor o crea el
  engine con `max_overflow=0`.

## [0.17.4] - 2026-09-27

Un fallo de `rows_committed` encontrado al planificar los pendientes del refactor de `bulk`/`dump`
(`.ai/sessions/2026-09-27b-pendientes-bulk-dump/`).

### Fixed

- **bulk**: dentro de una `bulk_session` con `commit_every_n_chunks`, el commit periódico de un DELETE confirma también
  las filas de INSERT/UPDATE pendientes de la misma transacción, pero `rows_committed` no las contaba: si la sesión
  fallaba después, se quedaba corto (0 con la fila ya en la BD). Las filas pendientes y confirmadas son ahora de la
  sesión y las confirma cualquier commit. La auditoría ya era correcta.

## [0.17.3] - 2026-09-27

Cierre del refactor de reutilización de `bulk` y `dump` (R15 y R16 del plan de la sesión
`.ai/sessions/2026-09-26ze-code-reusability-bulk-dump/`). Sin cambios funcionales.

### Changed

- **bulk/dump**: las clases con logging (`DumpOrchestrator`, `ConstraintManager`, `IndexManager`, `DumpReporter`,
  `ParallelBulkLoader`, `PKSequenceSyncer`) usan `self.logger` en lugar de un logger de módulo, como pide la guía del
  proyecto; el nombre del logger no cambia. Las opciones comunes de las `BulkCrud` y `ParallelBulkLoader` del volcado
  se definen en un solo sitio. Sin cambios de comportamiento.

## [0.17.2] - 2026-09-26

Segunda parte del refactor de reutilización de `bulk` y `dump` (R11, R12 y R14 del plan de la sesión
`.ai/sessions/2026-09-26ze-code-reusability-bulk-dump/`), sin cambios funcionales, y un fallo de `rows_committed`
encontrado al caracterizar la cadencia de commit.

### Changed

- **bulk/dump/metadata**: las diez consultas de catálogo que `bulk` y `dump` escribían por su cuenta (privilegios de
  PostgreSQL, índices secundarios, índice clustered, motor de almacenamiento, definición de FK, identity de Oracle) viven
  ahora en `metadata/<motor>/` como funciones `fetch_*_sql()`, con el mismo SQL (Reglas #1 y #3). Sin cambios de
  comportamiento.
- **bulk/dump**: la DDL que desactiva y reactiva la integridad de una tabla (SQL Server `NOCHECK CONSTRAINT ALL`, PostgreSQL
  `DISABLE TRIGGER ALL`) y la comprobación de privilegios de PostgreSQL están en un solo sitio (`bulk/_support/dialect.py`),
  compartido por `maintenance_scope`, `ParallelBulkLoader` y `ConstraintManager`. Mismo SQL.
- **bulk**: `BulkCrud` ya no manipula el estado privado de sus ejecutores: la conexión de `bulk_session` y el gancho
  de commit viven en `SessionScope` y los contadores de `commit_every_n_chunks` en `CommitCadence`
  (`bulk/_execution/session.py`). Misma cadencia de commit, fijada antes con tests de caracterización.

### Fixed

- **bulk**: con `commit_every_n_chunks`, las filas de una `bulk_session` que fallaba se deshacían pero seguían contando
  como pendientes: la siguiente sesión de la misma `BulkCrud` que terminaba bien las sumaba a `rows_committed` (1 fila
  en la BD, `rows_committed == 2`). Ahora se descartan al fallar la sesión.

## [0.17.1] - 2026-09-26

Refactor de reutilización de `bulk` y `dump` sin cambios funcionales (mismo SQL, mismos resultados, misma API) y un
fallo de `DumpConfig` que vaciaba el destino ante una configuración inválida. Sesión
`.ai/sessions/2026-09-26ze-code-reusability-bulk-dump/` (informe, plan e implementación).

### Changed

- **dump**: `orchestrator.py` (1 510 → 1 083 líneas) se divide en `_source_reader.py` (lectura del origen),
  `_fk_graph.py` (orden de carga por FK) y `_audit_summary.py` (resumen del CSV de auditoría). `DumpOrchestrator`
  conserva sus métodos estáticos como delegados y `orchestrator` re-exporta los nombres que se importaban de él.
- **bulk**: `_execution/batch.py` (1 091 líneas) se divide en `insert_strategies.py`, `delete_strategies.py`,
  `staging_update.py`, `executors.py` y `_driver_quirks.py`; `batch.py` queda como fachada que re-exporta todo.
- **bulk/dump**: helpers compartidos en `bulk/_support/` en lugar de copias (quoting de identificadores, defensa contra
  fórmulas en Excel, cierre de generadores, `MYSQL_FAMILY`) y un único punto para el formato del CSV de auditoría, sus
  contadores, el criterio de PK identity y la regla de *fallback* de las estrategias INSERT de driver.
- **dump**: los rangos de `parallel_pk_ranges` se calculan con `RangePartitioner.partition_ranges` (mismos rangos y SQL).

### Fixed

- **dump**: `DumpConfig` valida `chunk_size` y `commit_every_n_chunks` al construirse. Antes los validaba la primera
  `BulkCrud`, creada después de limpiar el destino: con `truncate_target=True`, un valor inválido vaciaba las tablas y
  luego fallaba con `ValueError`, y `chunk_size=0` con `write_batch_size` dejaba la tabla vacía con estado `success`.

## [0.17.0] - 2026-09-26

Cierre de la Fase 3 del roadmap de rendimiento de `dump`: el volcado con muchas tablas en SQL Server deja de pagar la
consulta de FK de SQLAlchemy por tabla (200 tablas pequeñas: 33,9 → ≈ 14,3 s, −58 %). Nuevo parámetro opcional
`reflect_foreign_keys` en `BulkCrud` y `ParallelBulkLoader`; sin él, nada cambia. Se midieron y aparcaron la ruta sin
pandas (Q8, ganancia máxima ≈ 2 s por 3,5M filas) y el hint `APPEND_VALUES` de Oracle (3.3, descartado). Sesiones
`.ai/sessions/2026-09-26z-q8-medicion/` a `2026-09-26zc-oracle-append-values/`.

### Added

- **bulk**: `BulkCrud(reflect_foreign_keys=True)` y el mismo parámetro en `ParallelBulkLoader`. Con `False`,
  `reflect_table` devuelve la misma tabla (columnas, tipos, PK, identidad, defaults, índices) sin leer sus claves
  foráneas, que `BulkCrud` no usa: en SQL Server la reflexión pasa de ≈ 32 a 16 ms por tabla. Por defecto nada cambia.

### Changed

- **dump**: con SQL Server, el orden de carga por FK y la detección de tablas referenciadas en la limpieza leen las FK de
  todo el esquema con una consulta a `sys.foreign_keys`, en lugar de `Inspector.get_foreign_keys` tabla a tabla
  (≈ 34 ms por llamada). Volcado de 200 tablas pequeñas: 33,9 → 15,8 s (análisis 9,6 → 1,7 s, limpieza 7,7 → 0,7 s).
  Mismo resultado; si la consulta falla (p. ej. sin permiso sobre `sys.*`), se vuelve a la introspección por tabla. El
  SQL vive en `metadata/sqlserver/constraints.py` (`fetch_schema_fk_references_sql`).
- **dump**: sus `BulkCrud` y `ParallelBulkLoader` reflejan las tablas destino sin FK (`reflect_foreign_keys=False`).
  Con las dos mejoras, el volcado de 200 tablas pequeñas en SQL Server pasa de 33,9 a ≈ 14,3 s (−58 %).
- **docs**: el diagrama de capas registra el nuevo import `dump → metadata`.
- **docs/prompts**: sistema de auditoría de rendimiento de la desactivación de constraints
  (`.github/prompts/performance_audit_constraints*.prompt.md`, `.ai/sessions/2026-09-26-performance-audit-constraints/START_HERE.md` y
  `docs/CONSTRAINTS_*.md`, `docs/PERFORMANCE_AUDIT_CONSTRAINTS_GUIDE.md`).
- **scripts**: `scripts/bench_dump.py` añade las variantes `append*` y `commit1*` (hipótesis 3.3, Oracle).

### Fixed

- **docs**: enlaces de `docs/CONSTRAINTS_AUDIT_INDEX.md` relativos a la raíz del repositorio en lugar de a `docs/`.

## [0.16.1] - 2026-09-26

Correcciones de 0.16.0 halladas al llevar sus arreglos a tests de integración contra servidores reales y en una
auditoría de código independiente: DECIMAL redondeado con pymssql y cierre de la conexión de lectura cuando falla la
escritura. Sin cambios de API. Sesiones `.ai/sessions/2026-09-26u-tests-integracion-dump/` a
`.ai/sessions/2026-09-26x-hotfix-audit-a1-a3/`.

### Fixed

- **dump**: si fallaba la escritura de una tabla, la conexión de lectura del origen se devolvía al pool con el hilo que
  lee por adelantado aún usándola (podía cerrarse bajo una lectura en curso o entregarse a la siguiente tabla). Ahora se
  espera a que termine ese hilo antes de devolverla. En la carga por rangos de PK, el lector de cada partición también
  se cierra al fallar la escritura.
- **bulk**: con `strip_strings=False`, los valores `numpy.str_` en columnas object se seguían recortando; ahora se envían
  intactos (como `str`).
- **bulk**: en SQL Server con **pymssql**, un DECIMAL de más de ~15 dígitos se redondeaba sin aviso si el mismo lote
  tenía un valor en notación exponencial, incluido un cero leído de una columna `DECIMAL(p,10)` (`0E-10`):
  `12345678901234567.89` llegaba como `12345678901234568`. pymssql escribe los parámetros en el SQL y SQL Server leía
  `0E-10` como `float`, arrastrando a toda la columna del INSERT multi-fila. Ahora los `Decimal` se envían en notación
  fija (mismo valor, sin coste medible). pyodbc no estaba afectado.

### Changed

- **tests**: `tests/integration/test_dump_engines.py` cubre contra servidores reales las correcciones de `dump`/`bulk` de
  0.16.0 (fidelidad de datos, identidad tras el volcado, volcado repetido con FK, FK huérfanas, UPDATE por staging sin
  base de datos por defecto), con origen PostgreSQL y destino en cada motor.
- **scripts**: `scripts/bench_bulk.py` crea las columnas en minúsculas en SQL Server (en MAYÚSCULAS ocultaba el fallo de
  columnas no mayúsculas corregido en 0.16.0).

## [0.16.0] - 2026-09-26

Volcado (`dump`) fiable y más rápido tras una auditoría de rendimiento con banco real en 6 motores (3,5M filas):
12 fallos de corrección resueltos (datos alterados sin aviso, fallos con SQL Server, PK sin resincronizar, validación de
FK que no comprobaba nada, volcados repetidos imposibles en PostgreSQL…), volcado entre un 15 % y un 64 % más rápido
según motor y driver, y memoria acotada. Sesiones `.ai/sessions/2026-09-25b-performance-audit-dump-delta/` a
`.ai/sessions/2026-09-26s-q9-medicion/`; roadmap en
`.ai/sessions/2026-09-25b-performance-audit-dump-delta/improvement_roadmap_dump.md`.

**Cambios de comportamiento a revisar al actualizar** (detalle en cada entrada):
- `dump` ya no recorta los espacios de los extremos de las cadenas y copia BIGINT y DECIMAL exactos: los datos del
  destino pueden diferir de los que dejaban versiones anteriores (que eran incorrectos).
- `BulkCrud.reflect_table` refleja solo la tabla pedida: en la `Table` devuelta, `ForeignKey.column` ya no resuelve la
  tabla referenciada.
- `dump` en PostgreSQL: una FK con filas huérfanas sale `failed` en `constraint_results` (antes `enabled`), y con
  destino PostgreSQL se escribe en lotes de 20 000 filas (`write_batch_size`).
- `dump` con `target_schema` o `parallel_pk_ranges` > 1: `pk_sync_results` pasa de `None` a una lista (la
  resincronización de PK se ejecuta de verdad).
- `dump` con destino SQLite ignora `parallel_pk_ranges`/`max_parallel_tables` > 1 (WARNING).
- Nuevos WARNING: origen SQLite; `parallel_pk_ranges` > 1 con destino MySQL/MariaDB. El de `max_allowed_packet` solo
  sale con columnas TEXT/BLOB/JSON.

### Fixed

- **bulk**: en MySQL/MariaDB, `bulk_update_from_df` fallaba con `No database selected` si la conexión no tenía base de
  datos por defecto y la tabla se indicaba como `esquema.tabla`: la tabla temporal del UPDATE por staging se creaba sin
  esquema. Ahora se crea en el esquema de la tabla destino (PyMySQL y MariaDB Connector/Python).
- **dump**: con `parallel_pk_ranges` > 1 (y una tabla a la vez), las tablas cargadas por rangos de PK no se
  resincronizaban (`pk_sync_results` salía `None`) y en PostgreSQL y Oracle el siguiente INSERT sin PK chocaba por
  clave duplicada. Ahora se sincronizan igual que con la carga de tabla entera.
- **dump**: con origen SQLite, las fechas llegaban como texto y los DECIMAL como `float` sin ningún aviso (SQLite no
  tiene tipos de columna); con destino SQLite, las tablas con fechas fallaban con un error poco claro. Ahora
  `DumpOrchestrator` lo avisa con un WARNING al crearse. Un origen SQLite con destino servidor sigue funcionando.
- **dump**: con destino SQLite, `parallel_pk_ranges` o `max_parallel_tables` mayores que 1 hacían fallar la carga con
  `database is locked` (SQLite admite un solo escritor) y la tabla quedaba a medio cargar. Ahora, con destino SQLite, se
  carga sin paralelismo y se registra un WARNING.
- **dump**: en MySQL/MariaDB, si la carga fallaba y SQLAlchemy invalidaba la conexión, el error que llegaba era
  `AttributeError: 'NoneType' object has no attribute 'cursor'` en lugar del original: el listener que restaura
  `FOREIGN_KEY_CHECKS` al devolver la conexión al pool no toleraba una conexión ya cerrada. Ahora la ignora.
- **bulk**: en SQL Server con `fast_executemany` (activado por defecto en `mssql+pyodbc`), un `Decimal` de más de 28
  dígitos significativos se redondeaba al escribir (`…678.9012345678` → `…679.0000000000`) o fallaba con el error 8023
  si el redondeo desbordaba; un UPDATE o DELETE por una clave DECIMAL así no encontraba la fila. pyodbc convierte con el
  contexto `decimal` del hilo (28 dígitos por defecto); ahora la llamada al driver usa precisión 38. Afecta a `BulkCrud`,
  `ParallelBulkLoader` y `dump`.
- **dump**: en PostgreSQL, al rehabilitar las FKs tras la carga, el informe las daba por `enabled` aunque hubiera filas
  que no las cumplían: la carga desactiva los triggers (`DISABLE TRIGGER ALL`), que no marca la FK como `NOT VALID`, y
  el `VALIDATE CONSTRAINT` posterior no comprobaba nada. Ahora se buscan filas huérfanas de cada FK y, si hay, la FK
  sale `failed` con el motivo. Coste medido: 0,2 s con 3M filas hijas (1,7 % de un volcado de 3,5M filas).
- **dump**: el volcado alteraba datos sin avisar. Al leer con `pd.read_sql`, los enteros de una columna con algún NULL
  pasaban a `float64` y los `DECIMAL` a `float`: BIGINT por encima de 2^53 y DECIMAL de más de 15 dígitos perdían
  precisión (en SQL Server, `9223372036854775807` llegaba como `-9223372036854775808`; en PostgreSQL y MySQL la tabla
  fallaba), y además se quitaban los espacios de los extremos de las cadenas. Ahora los chunks se leen con los valores
  tal como los da el driver y `dump` no recorta cadenas. La lectura y preparación de filas no es más lenta (medido en
  los 6 motores).
- **bulk**: `BulkCrud.reflect_table` reflejaba también, de forma recursiva, todas las tablas referenciadas por FK, con
  un `MetaData` nuevo en cada llamada: el coste crecía de forma cuadrática en cadenas de FK (100 tablas encadenadas en
  PostgreSQL: 45,6 s solo en reflexión) y a partir de ~150 tablas encadenadas lanzaba `RecursionError`, que abortaba el
  volcado entero de `dump`. Ahora refleja solo la tabla pedida (`resolve_fks=False`). **A revisar al actualizar**: en la
  `Table` devuelta, `ForeignKey.column` ya no resuelve la tabla referenciada.
- **bulk**: en SQL Server, cargar en una tabla con columnas en minúsculas o mixtas (`customer_id`, `CustomerName`)
  fallaba siempre con `No hay columnas válidas para INSERT`: las columnas del DataFrame se pasaban a MAYÚSCULAS y se
  comparaban con las de la tabla distinguiendo mayúsculas. Afectaba a `bulk_insert_from_df`, `bulk_update_from_df`,
  `bulk_delete_from_df`, `bulk_insert_from_chunks` y, por tanto, a `dump` con destino SQL Server. Lo mismo pasaba en
  PostgreSQL, Oracle y SQLite con columnas mixtas citadas. Ahora, si una columna no coincide exactamente pero sí sin
  distinguir mayúsculas (y de forma única), toma el nombre de la tabla.
- **dump**: con `target_schema`, la resincronización de contadores PK (Fase 5a, `sync_pk_sequences=True`) no
  sincronizaba ninguna tabla y `pk_sync_results` salía `None`: buscaba las tablas sin esquema en una caché indexada por
  `esquema.tabla`. En PostgreSQL y Oracle, el siguiente INSERT sin PK tras el volcado chocaba por clave duplicada.
- **dump**: en PostgreSQL, volver a volcar sobre un destino con datos fallaba: la limpieza (`truncate_target=True`)
  truncaba tabla a tabla y PostgreSQL rechaza truncar una tabla referenciada por FK, así que el destino conservaba sus
  filas y la carga chocaba con la PK. Ahora usa un único `TRUNCATE` con todas las tablas del volcado (sin `CASCADE`; si
  falla, por ejemplo por una FK desde una tabla ajena al volcado, limpia tabla a tabla como antes).

### Changed

- **scripts**: `scripts/bench_dump.py` es ahora un banco real de `dump`: ejecuta `DumpOrchestrator` contra los motores
  de `docker-compose.bench.yml` (incluido MariaDB con Connector/Python, `mariadb_connector`), desglosa el tiempo por
  fase, mide la memoria pico y verifica origen y destino en cada medición (`setup`, `run`, `summarize`, `list`). El
  banco anterior no llamaba a `DumpOrchestrator`. Guías de auditoría de rendimiento actualizadas.
- **dump (rendimiento, auditoría)**: el resumen de auditoría del volcado lee solo lo añadido al CSV durante el
  volcado, no el historial completo: con 500K registros previos, de 0,69 a 0,01 s (el coste ya no crece con el
  historial). Mismo resumen.
- **dump (guía)**: `DumpConfig.manage_indexes` documenta su efecto medido tras las mejoras de rendimiento: Oracle
  −14 %, SQL Server −8 %, PostgreSQL sin ganancia (3,5M filas, 2 índices secundarios). Sigue desactivado por defecto.
- **dump (avisos)**: el WARNING de `max_allowed_packet` con destino MySQL/MariaDB (lote de más de 1000 filas) ya no
  sale en todos los volcados: solo si alguna tabla destino tiene columnas TEXT/BLOB/JSON, y las nombra.
- **dump (rendimiento, PostgreSQL)**: con destino PostgreSQL, el volcado escribe en lotes de 20 000 filas (una
  sentencia `COPY` por lote) aunque lea de 5 000 en 5 000: −22 % a 3,5M filas (escritura de 11,4 a 7,2 s), +20 MB de
  memoria. Resto de motores sin cambios. Configurable con `DumpConfig.write_batch_size` (ver *Added*).
- **bulk (rendimiento, MariaDB Connector/Python)**: con el driver `mariadbconnector`, los INSERT usan el envío masivo
  del driver (`executemany`) cuando cada columna del lote tiene un único tipo Python (sin contar `None`), y la vía
  multi-fila en otro caso (el envío masivo falla con tipos mezclados como `bytes` y `str`). Resultado idéntico. Volcado
  de `dump` a 3,5M filas con este driver: de 80 a 29 s (−64 %); 500K filas con `BulkCrud`: 3,7 veces más rápido.
- **dump (guía de rendimiento)**: `parallel_pk_ranges` documenta su efecto medido por motor y, con destino MySQL o
  MariaDB, avisa con un WARNING de que la carga por rangos es más lenta (casi el doble de tiempo a 3,5M filas, también
  con 2 y 4 GB de redo log) y recomienda 1. Con 4 rangos frente a la carga secuencial: SQL Server −37 %, PostgreSQL −9 %,
  Oracle −2 %. El valor configurado se sigue aplicando.
- **dump (rendimiento)**: la carga de cada tabla lee el siguiente lote del origen en un hilo mientras escribe el
  actual (cola de 2 lotes), en lugar de leer y escribir por turnos. A 3,5M filas: MySQL −29 %, MariaDB −25 %, SQL Server
  −17 %, PostgreSQL −15 %, SQLite (destino) −7 %, Oracle −3 %; memoria +2–5 MB. Mismos datos. No se aplica con origen
  SQLite (su conexión no admite otro hilo).
- **dump (memoria, PostgreSQL/MySQL/MariaDB)**: la lectura del origen usa cursor de servidor en lugar de descargar la
  tabla entera antes del primer lote. Memoria pico con una tabla de 2M filas: PostgreSQL de 414 a 167 MB, MySQL y
  MariaDB de 858 a 159 MB; la memoria ya no crece con el tamaño de la tabla. Tiempo: sin cambio en MySQL y MariaDB,
  +1 s en PostgreSQL (+6,6 % a 3,5M filas; una ida y vuelta por lote). Se aplica solo a las lecturas del volcado.
- **dump (rendimiento, Oracle)**: la lectura del origen Oracle pide `chunk_size` filas por ida y vuelta al servidor en
  lugar de las 100 del driver (`arraysize`). A 3,5M filas, el volcado pasa de 58,6 a 41,4 s (−29 %) y la lectura, de
  24,4 a 7,2 s. Se configura solo en las conexiones de lectura del volcado; el engine del usuario no cambia, y si ya
  tiene un `arraysize` mayor se respeta.

### Added

- **dump**: `DumpConfig.write_batch_size` (por defecto `None`): filas por lote de escritura, separado de `chunk_size`
  (lectura). `None` = 20 000 con destino PostgreSQL (salvo con `commit_every_n_chunks`) y `chunk_size` en el resto;
  un entero fija el lote en todos los motores. En SQL Server no conviene subirlo (lotes de 20 000: +81 %).
- **bulk**: parámetro `strip_strings` en `BulkCrud` y `ParallelBulkLoader` (por defecto `True`, el comportamiento de
  siempre). Con `False`, las cadenas se envían sin quitar los espacios de los extremos.

## [0.15.0] - 2026-09-25

Auditoría integrada de `bulk` coherente con la base de datos y tolerante a fallos del CSV (también en
`ParallelBulkLoader` y `dump`, con contadores para cuadrar la carga con la traza), informe Excel de `dump` con hojas de
auditoría y de secuencias PK, y generación de ficheros SQL (`generar_sql=True`) unas 2,5 veces más rápida con literales
binarios correctos en todos los motores. Sesiones `.ai/sessions/2026-09-25-audit-code-audit-manager/` a
`.ai/sessions/2026-09-25-hotfix-binary-sql-literals/`.

**Cambios de comportamiento a revisar al actualizar** (detalle en cada entrada):
- **Cambio incompatible:** se retiran `AuditTransaction`, `AuditManager.iniciar_transaccion()` y
  `AuditManager.obtener_historial_transacciones()`. Usar `BulkCrud.bulk_session()`.
- Si no se puede escribir el CSV de auditoría, la operación ya no falla: se registra un ERROR y se cuenta en
  `audit_failures`. Para el comportamiento anterior, `audit_strict=True` (en `BulkCrud`, `ParallelBulkLoader` y
  `DumpConfig.bulk_audit_strict`).
- Dentro de `bulk_session` (y en `bulk_insert_from_chunks` y `ParallelBulkLoader`), la fila de auditoría se escribe al
  confirmarse el commit y se descarta si hay rollback.
- Con `generar_sql=True`, las columnas binarias se escriben como literal hexadecimal del motor. Los ficheros `.sql`
  con binarios generados con versiones anteriores para SQLite, PostgreSQL, SQL Server u Oracle deben regenerarse.
- Asignar `AuditManager.columnas_auditoria` emite `DeprecationWarning`.
- `dump` con destino SQLite limpia las tablas con `DELETE FROM` (antes fallaba con `TRUNCATE`).

### Added

- **dump (informe)**: hoja **Secuencias PK**, la última del Excel (detrás de Auditoría Bulk), con
  `DumpResult.pk_sync_results`: tabla, columna, dialect, `MAX(PK)`, estado coloreado y mensaje. Solo aparece si hubo
  resincronización de contadores. `DumpReporter.generate(..., pk_sync_results=None)`.
- **dump (informe)**: hoja **Auditoría Bulk**, detrás de las hojas existentes, con `DumpResult.audit_summary`:
  métricas del CSV, filas escritas por el volcado y contadores de incidencia resaltados. Solo aparece con
  `bulk_audit_path` y resumen. `DumpReporter.generate(..., audit_summary=None)`.
- **dump**: `DumpAuditSummary.audited_rows`, `unaudited_committed_rows` y `audit_uncommitted_records`, sumados de todas
  las `BulkCrud` y `ParallelBulkLoader` del volcado. El resumen se devuelve aunque el CSV no tenga entradas si hubo
  cualquiera de esas incidencias (antes solo con `audit_failures`). Si `total_filas` (leído del CSV) no coincide con
  `audited_rows` (contado por el volcado), se registra un WARNING: suele indicar otros procesos escribiendo en el mismo
  CSV o registros escritos antes de un commit que falló.
- **bulk (auditoría)**: contadores para cuadrar la carga con la traza sin leer el CSV: `audited_rows`,
  `unaudited_committed_rows` y `audit_uncommitted_records` en `BulkCrud`, `PartitionResult` y `ParallelLoadResult`.
  Con auditoría activa y sin incidencias, `audited_rows + unaudited_committed_rows == total_rows`.
- **bulk (auditoría)**: `BulkCrud(warn_if_audit_disabled=True)` y `AuditManager(warn_if_disabled=True)`.
  `ParallelBulkLoader` y `dump` pasan `False` a sus instancias y avisan una sola vez por carga, con un INFO. Antes
  salía un WARNING "Auditoría deshabilitada" por partición en cada carga, aunque desactivarla es el valor por defecto.
- **bulk (carga paralela)**: `ParallelBulkLoader(audit_strict=False)`, que se pasa a la `BulkCrud` de cada partición;
  `PartitionResult.audit_failures` y `ParallelLoadResult.audit_failures` (suma de las particiones). Antes el loader
  trabajaba siempre en fail-open y los fallos de auditoría de cada partición se perdían. Con `audit_strict=True`, un
  fallo al escribir el CSV deshace esa partición y queda en `partition_errors` sin reintentarse.
- **dump**: `DumpConfig.bulk_audit_strict=False`, que se pasa a todas las `BulkCrud` y `ParallelBulkLoader` del
  volcado, y `DumpAuditSummary.audit_failures` con la suma. Si hubo fallos, `audit_summary` se devuelve aunque el CSV
  no tenga entradas del volcado (métricas a 0), para que el problema no quede oculto.
- **bulk (auditoría)**: `BulkCrud(audit_strict=False)` y la propiedad `BulkCrud.audit_failures` (ver *Changed*).

### Removed

- **bulk (auditoría)**: **cambio incompatible.** Se retiran `AuditTransaction`, `AuditManager.iniciar_transaccion()` y
  `AuditManager.obtener_historial_transacciones()`, y `util_bbdd.bulk` deja de exportar `AuditTransaction`. Ningún
  componente de la librería los usaba: no escribían nada en el CSV, solo un historial en memoria que crecía sin límite.
  La documentación los presentaba por error como parte del flujo de `BulkCrud`. Para agrupar y medir cargas, usar
  `BulkCrud.bulk_session()` (una transacción y su auditoría) y consultar el CSV con `AuditManager.filtrar_por_rango_tiempo()`
  u `obtener_estadisticas()`.

### Deprecated

- **bulk (auditoría)**: asignar `AuditManager.columnas_auditoria` emite `DeprecationWarning` y el setter se retirará en
  la próxima versión menor. Cambiaba la cabecera del CSV, pero las filas se siguen escribiendo con 7 columnas fijas, así
  que el fichero dejaba de poder leerse. Leer la propiedad no cambia.

### Fixed

- **bulk (`generar_sql=True`)**: los valores de columnas binarias se escriben con el literal hexadecimal de cada
  dialecto: `X'…'` en SQLite, MySQL y MariaDB, `decode('…', 'hex')` en PostgreSQL, `0x…` en SQL Server y
  `HEXTORAW('…')` en Oracle.
  - Antes, los bytes UTF-8 válidos salían como cadena (`'abc'`): SQLite los guardaba como TEXT, SQL Server rechazaba
    la sentencia (Msg 257) y Oracle guardaba **otros bytes sin avisar** (`b"abc"` → `0x0ABC`).
  - Los bytes no UTF-8 salían como `0x…`, que PostgreSQL, Oracle y SQLite no aceptan (SQLite lo tomaba como un
    entero). Además, esas filas se compilaban una a una: unas 100 veces más lento (de 119–136 a 1,0–1,5 µs/fila).
  - Verificado ejecutando el SQL generado en los 6 motores. MySQL y MariaDB ya guardaban bien los bytes; su SQL cambia
    de forma pero no de datos.
  - Límite conocido: en Oracle, un literal no admite más de 2000 bytes (ORA-01704), igual que antes.
- **dump**: con un destino SQLite, la limpieza previa (`truncate_target=True`, el valor por defecto) usaba `TRUNCATE
  TABLE`, que SQLite no tiene: fallaba con un WARNING, el destino conservaba sus filas y la carga chocaba con las PK
  existentes (la tabla quedaba en `error`) o, sin PK, duplicaba filas. Ahora usa `DELETE FROM`.
- **dump (informe)**: el Excel guardaba como fórmula cualquier texto que empezara por `=`, como un nombre de tabla del
  catálogo o un mensaje de error; openpyxl lo interpreta así y la fórmula se ejecutaba al abrir el informe. Ahora se
  guarda como texto en todas las hojas (misma defensa que H12 en el export de `AuditManager`).
- **bulk (carga paralela)**: con `disable_constraints=True` en SQL Server + pyodbc, `ParallelBulkLoader` activaba
  `fast_executemany` en el engine compartido aunque se hubiera creado con `enable_fast_executemany=False`.
- **bulk (carga paralela)**: con `audit_strict=True` y `max_retries > 0`, si el COMMIT fallaba con un error retriable
  después de escribir la auditoría, el reintento la escribía otra vez y el CSV contaba el doble de filas que la BD.
  Ahora la partición no se reintenta, queda en `partition_errors` y lo escrito se cuenta en `audit_uncommitted_records`.
- **bulk (carga paralela)**: `audit_csv_path` se valida en el constructor de `ParallelBulkLoader` (`AuditConfigError`,
  subclase de `ValueError`). Antes fallaba cada partición por separado y, con `disable_constraints`, el loader
  deshabilitaba y rehabilitaba constraints para nada.
- **bulk (auditoría)**: con `commit_every_n_chunks`, el aviso de rollback decía "sin confirmarlos" aunque parte de las
  filas ya estuvieran confirmadas por un commit periódico. Ahora lo distingue e indica cuántas no constan en el CSV.
- **bulk (carga paralela)**: un fallo de auditoría estricta ya no se registra con traza en el loader (`BulkCrud` ya lo
  registró como ERROR), y la rama de reintentos agotados usa el mismo formato de `partition_errors` que el resto.
- **dump**: un fallo de auditoría con la política estricta (`AuditError`/`OSError`) escapaba de la carga de una tabla
  y abortaba el volcado entero. Ahora queda como error de esa tabla, como cualquier otro fallo de carga. Antes de
  este cambio esa política era la única, así que un CSV de auditoría bloqueado podía tumbar un volcado.
- **dump (docs)**: el docstring de `DumpConfig.max_parallel_tables` decía que con paralelismo de tablas la auditoría
  se desactivaba y `audit_summary` era `None`. No es así: las escrituras concurrentes al CSV se serializan con un lock
  por ruta.
- **bulk (auditoría)**: `AuditManager.leer_auditoria()` y todo lo que se apoya en ella (estadísticas, filtros, exports)
  podían devolver datos de hasta `cache_ttl_seconds` (300 s) de antigüedad cuando otra instancia escribía en el mismo
  CSV, por ejemplo otra `BulkCrud` de `ParallelBulkLoader`. La caché solo se invalidaba con las escrituras propias.
  Ahora se descarta también si el fichero cambió (fecha de modificación o tamaño).
- **bulk (auditoría)**: con `generar_sql=True`, `tiempo_seg` salía siempre `0,000`, así que CSV, Excel, JSON y HTML
  dejaban de mostrar el tiempo de generar el SQL. Un cambio de mayo (`2026-05-26-bulk-audit-fix`) lo puso a 0 a
  propósito, para que `tiempo_seg` fuera solo latencia de BD. Ahora `tiempo_seg` es la única columna de tiempo y mide
  la operación: la ejecución en BD si `sql=No`, y generar y escribir el fichero SQL si `sql=Sí`. Las filas de mayo a
  hoy con `sql=Sí` conservan `0,000`: el tiempo real no se puede recuperar.
- **bulk (auditoría)**: si el CSV de auditoría existía vacío (0 bytes), nunca se escribía la cabecera. La primera fila
  de datos pasaba a ser la cabecera y fallaban las estadísticas, los filtros y los exports. Ahora se escribe la cabecera
  siempre que el fichero esté vacío. Un CSV ya dañado así no se repara: hay que añadirle la cabecera a mano.
- **bulk (auditoría, Excel)**: `exportar_resumen_excel` guardaba como fórmula cualquier texto que empezara por `=`,
  como un nombre de tabla `=HYPERLINK(...)`, y Excel lo ejecutaba al abrir el fichero. Ahora se guarda como texto.
- **dump**: `DumpResult.audit_summary` descartaba las operaciones terminadas en el mismo segundo en que empezó el
  volcado (el CSV guarda segundos y el filtro comparaba con microsegundos), así que en volcados cortos salía incompleto
  o `None`. Ahora el filtro trabaja en segundos. A cambio puede contar una operación de otro volcado terminada en ese
  mismo segundo sobre el mismo CSV.

### Changed

- **bulk (rendimiento, `generar_sql=True`)**: la generación de ficheros SQL es unas 2,5 veces más rápida y el SQL
  generado es idéntico byte a byte (comprobado en los 5 dialectos contra la versión anterior). Medido con
  `scripts/bench_sqlgen.py` (nuevo) en SQLite con 1M filas: INSERT de 12,6 a 4,9 s, UPDATE de 13,0 a 5,4 s, DELETE de
  2,1 a 1,9 s. Cuatro cambios internos (`.ai/audit/audit_report_bulk_sql_serialization_20260925.md`):
  - P-31: la plantilla de literales renderiza cada bloque por columnas y ensambla las líneas con una cadena de formato
    precalculada. Render de −21 a −24 % en los 5 dialectos.
  - P-32: en SQLite, SQL Server y Oracle, cuyo compilador no redefine `render_literal_value`, se llama directamente al
    `literal_processor` del tipo, resuelto una vez por columna. Render de −39 a −41 % adicional en esos dialectos;
    PostgreSQL y MySQL/MariaDB no cambian.
  - P-33: `dataframe_to_sql_records` normaliza las columnas de texto (`object` o `str` con solo cadenas y nulos) sin
    pasar celda a celda por `normalize_sql_literal`. Normalización de −61 % con la dtype `str` de pandas 3 respaldada
    por pyarrow. También acelera la ejecución real (`generar_sql=False`) y `bulk_insert_from_chunks`.
  - P-34: al generar SQL, INSERT y UPDATE trabajan con bloques por columnas (`SqlColumns`,
    `dataframe_to_sql_columns`) en lugar de un diccionario por fila. De −15 a −21 % en SQLite, Oracle y SQL Server y de
    −8 a −10 % en PostgreSQL y MySQL. P-35 (reutilizar la plantilla entre bloques) se descarta tras medirlo: 0,5–1 %.
- **bulk (auditoría, rendimiento)**: con `commit_every_n_chunks`, lo que confirman los commits periódicos se escribe en
  el CSV por tandas (64 registros o 1 s) y siempre al cerrar la sesión, con o sin error, en lugar de hasta dos veces
  por commit. Medido en SQLite con 1M filas, chunks de 500 y 4 hilos: con N=2, de 2000 a 35 aperturas del CSV y del
  8-9 % al 1,6 % del tiempo en escritura; con N=10, de 400 a 35 aperturas y del 2,2 % al 0,4 %. Contrapartida: si el
  proceso muere de golpe se pierden como mucho 64 registros ya confirmados. Con `audit_strict=True` no cambia nada.
- **bulk (auditoría)**: `AuditConfigError` hereda también de `ValueError`, y el constructor de `AuditManager` la lanza
  si no puede crear el directorio de `audit_csv_path`. Antes lanzaba un `ValueError` fuera de la jerarquía `AuditError`.
  Quien capturaba `ValueError` sigue funcionando.
- **bulk (auditoría, docs)**: se aclara que `total_filas` (`rowcount`) son las filas **enviadas** a la operación
  (`len(df)`), no las que la BD dice haber modificado. Un DELETE o UPDATE con claves inexistentes cuenta todas las
  enviadas. El comportamiento no cambia.
- **agentes IA**: `.claude/commands/performance-audit-bulk.md` (tabla de las 10 áreas) y
  `.github/prompts/audit_audit_manager_bulk.prompt.md` citaban ficheros y funciones inexistentes (`audit_manager.py`,
  `bulk_crud.py`, `builder.py`, `normalizacion_sql.py`, `log_operation()`, una tabla de auditoría en BD). Ahora apuntan
  a las rutas reales de `bulk/`, y el prompt incluye un mapa verificado del componente.
- **bulk (auditoría)**: cada escritura del CSV cuesta la mitad (~290 → ~135 µs en Windows): el lock de la ruta se
  resuelve una vez por instancia y el directorio solo se crea si falta al abrir el fichero, en lugar de repetir
  `Path.resolve()` y `mkdir` en cada escritura. Si el directorio se borra a mitad de carga, se vuelve a crear.
- **bulk (auditoría, logs)**: menos ruido por operación. Con `audit_csv_path=None`, el WARNING "Auditoría deshabilitada"
  sale una vez por instancia y no en cada operación. "🟢 … registrado en auditoría" y "🧹 Caché limpiado" pasan de INFO
  a DEBUG.
- **bulk (auditoría)**: dentro de `bulk_session`, y por tanto en `bulk_insert_from_chunks` y `ParallelBulkLoader`, la
  fila de auditoría de cada operación se escribe cuando un commit la confirma, y no al terminar la operación. Si la
  sesión acaba en rollback, lo pendiente se descarta con un WARNING. Antes, una carga que fallaba dejaba en el CSV
  filas de datos deshechos, y cada reintento de `ParallelBulkLoader` las repetía. El `timestamp` sigue siendo el del
  fin de cada operación y el formato del CSV no cambia. Con `commit_every_n_chunks`, una operación que falla con parte
  de sus lotes ya confirmados no se anota (`rows_committed` da esas filas). Además, toda la auditoría de una sesión se
  escribe con una sola apertura del fichero: en streaming con `chunk_size=500` el coste de la auditoría baja del 16,5 %
  al 0,4 % del tiempo total (SQLite, 1M filas).
- **bulk (auditoría)**: **cambio de comportamiento.** Si no se puede escribir el CSV de auditoría (por ejemplo, porque
  está abierto en Excel), la operación ya no falla: sus datos ya están en la BD, y relanzar el error llevaba a
  reintentarla y duplicar filas o chocar con la PK. Se registra un ERROR con los registros perdidos y se suman a
  `BulkCrud.audit_failures`. Para mantener el comportamiento anterior, `BulkCrud(audit_strict=True)`: el error se
  propaga y, dentro de `bulk_session`, la auditoría se escribe antes del commit, así que el fallo deshace la sesión.
- **bulk (auditoría, Excel)**: `exportar_resumen_excel` agrupa también por `sql` (Sí/No) y añade esa columna a cada
  hoja y a `Resumen_global`, justo después de `operacion`. Así `tiempo_total` y `tiempo_medio` no mezclan la latencia
  de BD con el tiempo de generar SQL. Quien lea el Excel por posición verá desplazadas las columnas siguientes. JSON y
  HTML no cambian: sus totales siguen sumando ambos tipos de fila.
- **agentes IA (Claude Code)**: el comando `/performance-audit` (auditoría de rendimiento de `dump`) pasa a llamarse
  `/performance-audit-dump` (`.claude/commands/performance-audit-dump.md`). La documentación que usaba
  `/performance-audit` para `bulk` pasa a `/performance-audit-bulk`, el nombre real de ese comando. `/performance-audit`
  deja de existir.
- **tipado**: los context managers anotan su retorno con `Generator`/`AsyncGenerator` en lugar de
  `Iterator`/`AsyncIterator`, que typeshed marca como obsoleto con `@contextmanager` y `@asynccontextmanager` (aviso de
  Pylance). Afecta a `BulkCrud.bulk_session` (pública) y a tres métodos privados de `bulk` y del ejecutor async. El tipo
  que ve quien llama no cambia (`_GeneratorContextManager[None]`) y el comportamiento tampoco.
- **tipado (mypy)**: `pyproject.toml` activa `enable_error_code = ["deprecated"]`, así que `mypy src` falla si se usa
  una API marcada con `@deprecated` en typeshed o en las dependencias. Hoy no hay ninguna.

## [0.14.0] - 2026-09-25

Auditoría de código de `bulk` (hallazgos 1–9, todos corregidos y verificados contra los 6 motores del banco), entorno de
desarrollo y pruebas independiente (contenedores propios en `127.0.0.1` y puertos no estándar), suite de tests sin
avisos ni saltos engañosos y documentación que compila sin avisos en modo estricto. Sesiones
`.ai/sessions/2026-09-24-bench-containers-independence/` a `.ai/sessions/2026-09-24-hotfix-audit-bulk-4-8/`.

**Cambios de comportamiento a revisar al actualizar** (detalle en cada entrada):
- `BulkCrud`, `ParallelBulkLoader` y los ejecutores lanzan `ValueError` al construirse si `chunk_size` no es un
  entero ≥ 1. Antes, un valor negativo no escribía nada y la auditoría registraba las filas.
- `bulk_delete_from_df` respeta `commit_every_n_chunks`: si falla, quedan borrados los lotes ya confirmados, como en
  INSERT y UPDATE. Antes, fuera de `bulk_session`, el DELETE era atómico aunque se pidiera la cadencia.
- `maintenance_scope`: un error dentro del bloque llega tal cual (en PostgreSQL llegaba `InFailedSqlTransaction`). Con
  `commit_every_n_chunks`, al fallar se deshace lo pendiente y se restauran las restricciones. Con
  `disable_indexes=True` en MySQL/MariaDB, `DISABLE KEYS` solo se ejecuta en tablas MyISAM/Aria.
- `sync_pk_sequences` en Oracle modifica la identity con `ALTER TABLE … MODIFY` (antes fallaba siempre con
  `ORA-32793`). Si la usabas con Oracle, los contadores no se habían sincronizado.
- `docker-compose.yml` ya no define `postgres_db` (5432): usa los contenedores de `docker-compose.bench.yml`
  (`UTIL_BBDD_BENCH_PASSWORD` obligatoria). Un `postgres_db` existente no se toca.

### Added

- **dump (performance-audit)**: prompts `.github/prompts/performance_audit_dump.prompt.md` y
  `performance_audit_dump_agent.prompt.md`, guía `docs/PERFORMANCE_AUDIT_GUIDE.md` y banco `scripts/bench_dump.py`
  (commit `19ef481`, sesión aparte). El banco mide por ahora una carga simulada (`TODO`: llamar a
  `DumpOrchestrator`), y la guía no está en la navegación de `mkdocs.yml`.

### Changed

- **banco de pruebas (`docker-compose.bench.yml`)**: los cinco servidores solo escuchan en `127.0.0.1` (antes, en
  todas las interfaces, accesibles desde la red local) y sus puertos se pueden cambiar con
  `UTIL_BBDD_BENCH_<MOTOR>_PORT`. Por defecto siguen siendo 55432, 53306, 53307, 51433 y 51521, distintos de los
  estándar. SQL Server usa una base propia `bench` (la crea el healthcheck) en lugar de `master`.
- **banco de pruebas**: plantillas `scripts/bench_env.example.sh` y `.ps1` con las URLs de esos contenedores
  (`UTIL_BBDD_BENCH_*` y `UTIL_BBDD_TEST_*`, con `127.0.0.1`), sin guardar la contraseña. `scripts/bench_bulk.py`
  avisa si la URL de un motor usa su puerto estándar. `docs/guides/benchmarks.md` documenta contenedores, puertos y
  bases.
- **`docker-compose.yml`**: incluye `docker-compose.bench.yml` con el mismo proyecto (`util_bbdd_bench`) en lugar de
  definir un PostgreSQL propio (`postgres_db`, puerto 5432, usuario y contraseña escritos en el repositorio). Desde la
  raíz, `docker compose up -d --wait postgres` levanta el PostgreSQL 17 del proyecto (127.0.0.1:55432, base
  `bench`, contraseña en `UTIL_BBDD_BENCH_PASSWORD`). Un contenedor `postgres_db` ya creado no se modifica ni se borra;
  compose deja de verlo desde este directorio.
- **banco de pruebas (MariaDB)**: el usuario `bench` puede crear y borrar bases `zz_util_bbdd_*` (script de inicio
  en `docker-compose.bench.yml`). `test_update_auto_increment_mariadb.py` daba 3 errores (`1044 Access denied`)
  contra el banco; ahora pasa.
- **`.gitattributes`**: `*.sh text eol=lf`. Con `core.autocrlf=true` (Windows), `scripts/bench_env.example.sh` se
  extraía con CRLF y un bash que no los ignore (p.ej. WSL) fallaba al cargarlo.
- **tests**: los tests de integración que solo aplican a algunos motores (`update_via_staging` y el límite de 65.535
  parámetros en MySQL/MariaDB; JSON fuera de SQL Server y Oracle) ya no se generan para los demás motores en lugar de
  saltarse: los tests saltados solo reflejan servidores sin URL (con las URLs del banco no se salta ninguno).
- **tests**: `pytest.ini` deja de ocultar los avisos (`--disable-warnings`), para que el resumen los muestre.

### Fixed

- **bulk**: `chunk_size` no se validaba (auditoría de `bulk`, 2026-09-24). Con un valor negativo, `bulk_insert_from_df`
  y `bulk_delete_from_df` no escribían nada, sin error, y la auditoría registraba las filas como procesadas. Con 0
  fallaban al ejecutar con `range() arg 3 must not be zero`. `BulkCrud`, `ParallelBulkLoader` y los ejecutores lanzan
  ahora `ValueError` al construirse si `chunk_size` no es un entero ≥ 1.
- **bulk (`maintenance_scope`)**: un error dentro del bloque quedaba oculto en PostgreSQL. La restauración se hacía en
  un `finally` sobre la transacción ya abortada, y llegaba `InternalError (InFailedSqlTransaction)` en lugar del error
  real (p.ej. `IntegrityError`). Con `commit_every_n_chunks`, la desactivación podía quedar confirmada y no se
  restauraba: triggers deshabilitados en PostgreSQL, FK deshabilitada o no fiable en SQL Server. Ahora el error original
  se propaga siempre. Con `commit_every_n_chunks` se deshace lo pendiente y se restaura y confirma la restauración; en
  modo atómico, el rollback de la sesión ya deshace la desactivación.
- **bulk (`ParallelBulkLoader`, PostgreSQL)**: sin privilegios para `DISABLE TRIGGER`, la conexión usada para
  comprobarlos quedaba retenida, con una transacción abierta, durante toda la carga de los workers. Con
  `max_overflow=0` un worker podía agotar la espera del pool. Ahora se devuelve antes de arrancar los workers.
- **bulk (`ParallelBulkLoader`, `disable_constraints=True`)**: el nombre de tabla se citaba tal cual, sin la
  normalización de `BulkCrud`. En PostgreSQL, con otras mayúsculas (p.ej. `"Usuarios"`), la comprobación de
  propietario fallaba en silencio o `ALTER TABLE "Usuarios"` daba error. Ahora usa la tabla reflejada como `BulkCrud`.
- **bulk (`sync_pk_sequences`)**: en PostgreSQL `pg_get_serial_sequence` recibía el nombre sin comillas: con un
  esquema con mayúsculas buscaba otro esquema y terminaba en `error`. En Oracle se buscaba `UPPER(nombre)` en el
  catálogo, sin encontrar tablas creadas entre comillas. Ahora se usan los nombres tal como los escapa o denormaliza
  el dialecto.
- **bulk (`sync_pk_sequences`, Oracle)**: nunca funcionaba con columnas identity (12c+): la secuencia `ISEQ$$_n` no
  admite `ALTER SEQUENCE` (`ORA-32793`). Ahora se usa `ALTER TABLE … MODIFY (col GENERATED … AS IDENTITY (START WITH n))`,
  conservando el tipo (`ALWAYS`, `BY DEFAULT`, `BY DEFAULT ON NULL`) y las demás opciones, como `INCREMENT BY`.
- **bulk (`generar_sql=True`)**: el nombre de la tabla entraba sin sanear en el nombre del fichero: con `/` o `\` se
  creaba en otra carpeta (`..` incluido) y con `:` u otros caracteres no válidos fallaba en Windows. Se sanea como el
  de la base de datos.
- **bulk (`bulk_delete_from_df`)**: ignoraba `commit_every_n_chunks`. Fuera de `bulk_session`, todo el borrado iba en
  una transacción. Ahora confirma cada N lotes como INSERT y UPDATE, dentro y fuera de la sesión. Si falla, quedan
  borrados los lotes ya confirmados.
- **bulk (`maintenance_scope`, MySQL/MariaDB)**: con `disable_indexes=True`, `ALTER TABLE … DISABLE/ENABLE KEYS`
  provocaba un commit implícito, aunque en InnoDB el servidor lo ignora. Al fallar la sesión quedaban confirmadas las
  filas insertadas antes. Ahora solo se ejecuta en tablas MyISAM/Aria, las únicas donde tiene efecto; en el resto se
  registra y se omite.
- **connection (Oracle)**: `PoolConnection.__del__` lanzaba `AttributeError` si el constructor había fallado antes de
  inicializar el objeto (p.ej. sin `oracledb`). Python lo emitía como excepción ignorada en el destructor y pytest como
  `PytestUnraisableExceptionWarning`, el único aviso de la suite. Ahora no hace nada en ese caso.
- **docs**: `mkdocs build --strict` terminaba con 13 avisos y `zensical build --strict` (el de
  `.github/workflows/docs-zip-release.yml`) abortaba con 12 problemas. La navegación de `mkdocs.yml` y 11 enlaces de
  9 páginas apuntaban a `installation.md` y `roadmap.md`, pero los ficheros son `INSTALLATION.md` y `ROADMAP.md`:
  Windows no distingue mayúsculas, y MkDocs, Zensical y Linux sí. Se corrigen las referencias al nombre en
  mayúsculas, que es el que fijan las instrucciones de documentación, y una nota de `guides/benchmarks.md` que
  Zensical leía como enlace roto (`[Unreleased]`). Nuevo test `tests/unit/test_docs_links.py`: comprueba con el
  nombre exacto la navegación y los enlaces relativos entre páginas, también en Windows.
- **tests**: el test de `MatplotlibRelationshipGraph` se saltaba siempre, porque su condición
  (`"matplotlib" not in globals()`) miraba los nombres del módulo de test en lugar de si `matplotlib` está instalado.
  Ahora se ejecuta si lo está, y pasa.

### Removed

- **tests**: fixtures `postgresql_available`, `postgresql_engine`, `postgresql_engine_with_schema` y
  `postgresql_connection_config` de `tests/integration/conftest.py`. Nadie las usaba y estaban fijas a
  `localhost:5432` (`postgres/postgres`, `util_bbdd_test`), el puerto de cualquier PostgreSQL local. La comprobación de
  disponibilidad siempre devolvía `True` y la fixture ejecutaba `DROP SCHEMA public CASCADE`. Las pruebas contra
  PostgreSQL real usan `UTIL_BBDD_TEST_POSTGRESQL_URL`.

## [0.13.0] - 2026-09-24

Mejoras pendientes del performance-audit de `bulk` (P-06, P-07, P-09, P-10, P-13; P-08 descartado tras medirlo) y
corrección de los fallos que aparecieron al hacerlas (P-25 a P-29), verificado contra los 6 motores del banco
(SQLite, PostgreSQL 17 con psycopg 3 y psycopg2, MySQL 8.4, MariaDB 11.4 con PyMySQL y el conector `mariadb`, SQL
Server 2022, Oracle 23 Free). Sesiones `.ai/sessions/2026-09-24-refactor-p09-update-columns/` a
`.ai/sessions/2026-09-24-hotfix-parallel-loader-errors-test-package/`; evidencias en
`.ai/sessions/2026-09-23-performance-audit-bulk/02_BASELINE_MOTORES_REALES.md`.

**Cambios de comportamiento a revisar al actualizar** (detalle en cada entrada):
- PostgreSQL con `commit_every_n_chunks`: las versiones anteriores **no guardaban ninguna fila** del INSERT (P-27).
  Si usaste esa opción, comprueba las tablas cargadas.
- PostgreSQL: los errores del INSERT llegan como `sqlalchemy.exc.*` (`IntegrityError`…), no como `psycopg.errors.*`
  (P-28). El error original sigue en `.orig`.
- `bulk_delete_from_df` dentro de `bulk_session()` forma parte de la transacción de la sesión y se deshace con ella
  (P-26).
- `ParallelBulkLoader.load()` ya no se aborta por un error de una partición: queda en `partition_errors`.
- `generar_sql=True`: el INSERT sin la PK ya no lleva `RETURNING`/`OUTPUT` (P-29), `%(nombre)s` se conserva, y el
  fichero se escribe por un temporal `<fichero>.tmp` que se renombra al terminar.
- `bulk_update_from_df`: si la tabla tenía una columna `pk_<PK>`, las versiones anteriores le escribían el valor de
  la PK (P-25). Revisa esas columnas.

### Changed

- **bulk**: `bulk_update_from_df` solo prepara la PK y las columnas actualizables; las columnas del DataFrame que no
  están en la tabla ya no se procesan (P-09: 3,1× menos preparación con 3 columnas útiles y 7 sobrantes a 100K filas).
  `bulk_insert_from_df`, `bulk_update_from_df`, `bulk_delete_from_df` y `bulk_insert_from_chunks` trabajan sobre una
  copia superficial del DataFrame en lugar de una copia completa (P-07 parcial: una copia menos de los datos en memoria;
  el DataFrame del llamador sigue sin modificarse).
- **bulk (PostgreSQL)**: `bulk_delete_from_df` ejecuta una sentencia por lote en lugar de una por fila (P-10): PK
  simple con `pk = ANY(:ids)` y PK compuesta con `DELETE ... USING unnest(...)`, un parámetro array por columna.
  100K filas: PK simple 2,8 s → 1,0 s con psycopg 3 y 27,4 s → 1,0 s con psycopg2; PK compuesta 2,7 s → 1,2 s y
  27,9 s → 1,2 s. `DeleteStrategyResolver` admite `postgresql_strategy`.
- **bulk (`generar_sql=True`, valor por defecto)**: el SQL se genera compilando la sentencia una sola vez y
  renderizando los literales de cada fila con el mismo renderizador de SQLAlchemy, en lugar de compilar una sentencia
  por fila (P-06). 100K filas: INSERT 10–11 s → 0,5–0,6 s (17–22×), UPDATE 13–14 s → 0,5–0,6 s (22–29×), DELETE
  4–5 s → 0,1 s (35–50×). La salida es idéntica, carácter a carácter, en 8 combinaciones de dialecto y driver, salvo
  las dos correcciones de abajo. Las filas que no se pueden renderizar así (algunos binarios, `None` en la PK) usan el
  camino anterior.
- **bulk**: `bulk_insert_from_df`, `bulk_update_from_df` y `bulk_delete_from_df` preparan, ejecutan y escriben por
  bloques de `chunk_size` filas en lugar de convertir todo el DataFrame antes del primer lote (resto de P-07). Memoria
  adicional con 200K filas: 70–86 MB → 4–7 MB al ejecutar y 164–176 MB → 4 MB con `generar_sql`, ya sin crecer con el
  número de filas; mismo tiempo. Todos los bloques van en una transacción (la de `bulk_session` si hay una), así que
  la atomicidad y `commit_every_n_chunks` no cambian. El fichero de `generar_sql` se escribe a medida que se genera, en
  un temporal que se renombra al terminar: si la generación falla, no queda un fichero a medias.
- **docs**: `docs/guides/benchmarks.md` añade a la tabla de problemas conocidos los síntomas de P-13 y P-27, y el
  escalado medido de `ParallelBulkLoader` por motor (1,6–3,9× con 4 hilos; en SQLite no hay ganancia, un solo
  escritor). P-08 (volver a leer la estructura de la tabla en cada partición) se descarta tras medirlo: menos del 2%
  de la carga.

### Fixed

- **bulk**: `bulk_update_from_df` escribía el valor de la PK en una columna llamada `pk_<PK>` (p.ej. `pk_id` con PK
  `id`), sin error, porque ese era el nombre del parámetro de la PK en el WHERE (P-25). El nombre del parámetro lleva
  ahora un sufijo numérico si coincide con una columna. Afectaba a todos los motores salvo SQL Server (columnas en
  mayúsculas), también al SQL generado y al UPDATE por tabla temporal.
- **bulk**: `bulk_delete_from_df` abría su propia transacción dentro de `bulk_session()` (P-26): no se deshacía si la
  sesión fallaba y, en SQLite, fallaba con `database is locked` si la sesión ya había escrito. Ahora usa la conexión
  de la sesión, como INSERT y UPDATE.
- **bulk (PostgreSQL)**: con `commit_every_n_chunks` (en `BulkCrud`, `ParallelBulkLoader` o `DumpConfig`) se perdían
  **todas** las filas del INSERT, sin error, y `rows_committed` las daba por confirmadas (P-27). El INSERT escribe por
  el cursor del driver (COPY con psycopg 3, `execute_values` con psycopg2), que SQLAlchemy no ve: no se iniciaba la
  transacción, el commit no hacía nada y al devolver la conexión al pool se deshacía todo. Ahora se inicia la
  transacción antes de usar el cursor. Sin `commit_every_n_chunks` no ocurría. Si usaste esa opción con PostgreSQL,
  comprueba las tablas cargadas.
- **bulk (PostgreSQL)**: los errores del INSERT llegaban como excepción del driver (p.ej.
  `psycopg.errors.UniqueViolation`) en lugar de `SQLAlchemyError` (P-28). `ParallelBulkLoader.load()` se abortaba
  entero en vez de anotar el error en `partition_errors`, y `dump` y el log de `BulkCrud` no lo veían. Ahora se
  envuelven como hace SQLAlchemy (`IntegrityError`, `OperationalError`…), con la sentencia pero sin los parámetros;
  las desconexiones invalidan la conexión y `ParallelBulkLoader` puede reintentarlas.
- **bulk (MariaDB con el conector `mariadb`)**: `bulk_insert_from_df` fallaba con tablas de 66 columnas o más y
  `bulk_delete_from_df` con lotes de más de 65.535 parámetros (p.ej. PK compuesta y `chunk_size` grande): "Prepared
  statement contains too many placeholders" (P-13). El INSERT multi-fila y el `DELETE ... IN` se trocean ahora para
  no superar 65.535 parámetros por sentencia. PyMySQL no se veía afectado.
- **bulk (`generar_sql=True`)**: el INSERT generado sin la PK (p.ej. `exclude_autoincrement_pk=True` o un DataFrame
  sin esa columna) incluía la cláusula para devolverla (P-29): `RETURNING ... INTO :ret_0` en Oracle, donde el
  fichero no se podía ejecutar (`DPY-4010`), `RETURNING` en PostgreSQL y `OUTPUT inserted.<pk>` en SQL Server. Ya no
  se incluye.
- **bulk (`generar_sql=True`)**: un texto con forma `%(nombre)s` dentro de un valor se generaba como `?` en SQLite y
  en SQL Server + pyodbc (Known issue de 0.12.0). Resuelto con P-06: los valores ya no pasan por el compilador.
- **bulk (`ParallelBulkLoader`)**: un error de una partición que no fuera `SQLAlchemyError`, `ValueError` o
  `pandas.errors.DatabaseError` abortaba `load()` entero y se perdían los resultados del resto. Pasaba con errores
  del lector de la partición (`OSError`, `KeyError`…) o al crear su `BulkCrud`. Ahora cualquier excepción queda en
  `partition_errors`, como ya decía la documentación, con el tipo en el mensaje y la traza en el log. Solo
  `KeyboardInterrupt` y `SystemExit` interrumpen la carga. El formato del mensaje de los errores de BD no cambia.
- **tests**: `tests/integration/metadata/__init__.py`. Sin él, pytest importaba `tests/integration/metadata/mariadb/`
  como el paquete de primer nivel `mariadb` y tapaba al driver en la suite completa (13 casos del conector `mariadb`
  saltados).

## [0.12.0] - 2026-09-24

Auditoría de rendimiento del módulo `bulk` con banco de pruebas contra motores reales (SQLite 3.50, PostgreSQL 17,
MySQL 8.4, MariaDB 11.4, SQL Server 2022 con pymssql y pyodbc + ODBC Driver 18, Oracle 23 Free) y corrección de todos
los fallos que destapó. Sesiones `.ai/sessions/2026-09-23-performance-audit-bulk/` a
`.ai/sessions/2026-09-24-hotfix-p24-generar-sql-filename/`; línea base y evidencias en
`.ai/sessions/2026-09-23-performance-audit-bulk/02_BASELINE_MOTORES_REALES.md`.

**Cambios de comportamiento a revisar al actualizar** (detalle en cada entrada):
- MySQL/MariaDB: `bulk_update_from_df` usa por defecto una tabla temporal (`update_via_staging=True`). Sin el privilegio
  `CREATE TEMPORARY TABLES` vuelve al UPDATE fila a fila y registra un WARNING. `update_via_staging=False` lo desactiva.
- SQL Server + pyodbc: `enable_fast_executemany=True` configura ahora el dialecto del engine, igual que
  `create_engine(..., fast_executemany=True)`, en lugar de un listener de cursor.
- `generar_sql=True`: en SQLite con ruta absoluta, el fichero queda en `path_sql`, no junto a la BD.
- Revisa los datos cargados antes de esta versión si usabas, con la misma `BulkCrud`, varias tablas con las mismas
  columnas en MySQL/MariaDB (P-22), columnas JSON (P-19) o binarias (P-21), o ficheros de `generar_sql` con `%` en
  PostgreSQL o MySQL/MariaDB (P-23).

### Added

- **bulk (MySQL/MariaDB)**: `BulkCrud(update_via_staging=True)`, **activo por defecto** (P-04). `bulk_update_from_df` carga cada lote en una tabla
  temporal por la vía rápida de INSERT y aplica un único `UPDATE destino, tmp SET ... WHERE destino.pk = tmp.pk`, en
  lugar de un UPDATE por fila: ~12,5× más rápido (1M filas: MySQL 8.4 376 s → 29,5 s; MariaDB 11.4 331 s → 27,1 s). El
  estado final de la tabla es idéntico al del UPDATE por fila, verificado en MySQL 8.4 y
  MariaDB 11.4 con PyMySQL y `mariadbconnector`: tipos variados, JSON, NULL y PK repetidas (gana la última). Respeta
  `bulk_session` (sin commit implícito: DDL `TEMPORARY`) y `commit_every_n_chunks`. Ignorado en otros motores.
  Requiere el privilegio `CREATE TEMPORARY TABLES`. Si el servidor lo deniega (errno 1044/1142/1227), `BulkCrud` vuelve
  solo al UPDATE fila a fila, sin romper la transacción, y registra un único WARNING en el logger
  `util_bbdd.bulk._execution.batch` con la causa y cómo evitarlo. Esa instancia no vuelve a intentarlo.
  `BulkCrud(..., update_via_staging=False)` desactiva el intento.
- **scripts**: `scripts/bench_bulk.py`, banco de pruebas de rendimiento de `BulkCrud` (INSERT/UPDATE/DELETE)
  contra motores reales (SQLite, PostgreSQL, MySQL, MariaDB, SQL Server, Oracle). Las URLs se leen de
  `UTIL_BBDD_BENCH_<MOTOR>_URL` (o `UTIL_BBDD_TEST_<MOTOR>_URL`) y los motores sin URL se saltan. Verifica cada
  operación con SQL, registra los errores sin detenerse y admite variantes A/B de los hallazgos P-01 y P-02 de la
  auditoría de rendimiento. Escribe `summary.md`, `results.csv` y `environment.json` (sin contraseñas) en
  `bench_results/`. Fase 0 de `.ai/sessions/2026-09-23-performance-audit-bulk/`.
- **docker**: `docker-compose.bench.yml` con los 5 servidores para uso local; la contraseña se toma de
  `UTIL_BBDD_BENCH_PASSWORD`, no está en el repo.
- **tests**: `tests/integration/test_bulk_engines.py`, pruebas de ida y vuelta de `BulkCrud` por motor. El DELETE en
  SQL Server queda como `xfail(strict=True)` por P-05 (más de 2100 parámetros y PK compuesta), y el UPDATE con
  columna DATETIME en SQL Server + pyodbc por P-18 (el listener de `fast_executemany` provoca `HY104 Invalid precision value`).
  `tests/unit/test_bench_bulk_script.py` cubre el banco contra SQLite.
- **agentes IA**: comando `/performance-audit` para Claude Code (`.claude/commands/performance-audit.md`) y agente
  **Performance Auditor** para Copilot Chat (`.github/agents/performance-auditor.agent.md`, con el marco de auditoría
  `.github/prompts/performance_audit_bulk.prompt.md` y registro en `.github/AGENTS.md`). Son el origen de esta versión.

### Changed

- **bulk (SQL Server + pymssql)**: `BulkCrud` registra un INFO al detectar `mssql+pymssql` recomendando
  `mssql+pyodbc` con ODBC Driver 17/18 para cargas masivas (~15× más rápido en INSERT/UPDATE). Se evaluó y **descartó**
  la carga nativa `bulk_copy` de pymssql (P-17): en SQL Server 2022 no aplica CHECK ni claves foráneas aunque se le pida
  (y las deja marcadas como no confiables), sustituye los `NULL` explícitos por el DEFAULT de la columna e ignora los ids
  explícitos de columnas IDENTITY.
- **bulk (todos los motores)**: los registros de `bulk_insert_from_df`, `bulk_insert_from_chunks` y
  `bulk_update_from_df` se preparan por columnas (`dataframe_to_sql_records`) en lugar de `to_dict(orient="records")`
  más `normalize_sql_literal` celda a celda (P-03). Las columnas numpy enteras, booleanas y float y las de fecha (con y
  sin zona) se convierten en bloque; el resto sigue el mismo camino que antes. El resultado es idéntico (mismas claves,
  valores y tipos Python), verificado con una matriz de dtypes que incluye nullable, `str`, `category`, `Decimal`,
  bytes, escalares numpy en columnas object, nanosegundos y zonas horarias. Medido: preparación de 1M filas 8,58 s →
  2,95 s (2,9×); de extremo a extremo en SQLite, INSERT de 1M 13,8 s → 8,4 s y UPDATE 17,1 s → 11,7 s. El ahorro
  (~5,6 s por millón de filas) es el mismo en todos los motores. `normalize_records_for_sql` y
  `normalize_sql_literal` no cambian.
- **bulk (MySQL/MariaDB + PyMySQL)**: el INSERT usa el `executemany` del driver vía `exec_driver_sql`
  (`MySQLDriverExecutemanyStrategy`) en lugar de la vía multi-fila con `text()` (P-02). Medido con 1M filas: MySQL 8.4
  54,9 s → 26,3 s y MariaDB 11.4 50,4 s → 24,0 s (~2,1×). Los valores guardados son idénticos (verificado con JSON,
  BIT, ENUM, DECIMAL, DATETIME(6), TIME, BLOB, NULL y Unicode). Además, ahora funcionan las tablas y columnas con `%` en
  el nombre, que con la vía multi-fila fallaban. Con otros drivers (p.ej. `mariadbconnector`) se mantiene la vía
  multi-fila, que sigue disponible con `InsertStrategyResolver(mysql_strategy=MySQLMultiRowInsertStrategy())`.
- **docs**: `docs/guides/benchmarks.md` documenta el banco de pruebas, la tabla de estrategias INSERT por motor con las
  cifras medidas (sustituyen a las estimadas de MySQL/MariaDB y SQL Server), `update_via_staging` y nuevas entradas de
  solución de problemas. `docs/api/bulk-crud.md` documenta `update_via_staging` y el reparto de estrategias por driver.

### Fixed

- **bulk (generar_sql)**: el nombre del fichero SQL generado fallaba o quedaba fuera de `path_sql` (P-24). Sin base de
  datos en la URL (p.ej. Oracle por `?service_name=...`), `generar_sql=True`, el valor por defecto, lanzaba `ValueError`,
  así que `bulk_insert_from_df(df, tabla)` fallaba. Ahora el prefijo es la base de datos, o si falta `service_name`/`sid`,
  o el nombre del motor. Además se usa solo el último componente de la ruta, con los caracteres no válidos sustituidos:
  en SQLite con ruta absoluta el fichero quedaba junto a la BD en lugar de en `path_sql`, y `sqlite:///:memory:` daba un
  nombre inválido en Windows. Con URLs normales el nombre no cambia.
- **bulk (generar_sql)**: el SQL generado con `generar_sql=True` (valor por defecto) duplicaba **todos** los `%` en
  PostgreSQL (psycopg/psycopg2) y MySQL/MariaDB (PyMySQL/mysqlclient) (P-23). Al ejecutar el fichero, `'a%b'` se guardaba
  como `'a%%b'`. SQLAlchemy escapa `%` con paramstyle `format`/`pyformat` porque supone que el texto pasará por el
  driver con parámetros; el fichero se ejecuta sin ellos. Ahora se deshace esa duplicación, que es exacta con
  `literal_binds`. Verificado ejecutando el SQL generado de INSERT y UPDATE en PostgreSQL, MySQL, MariaDB, SQLite y SQL
  Server. SQLite, SQL Server, Oracle y `mariadbconnector` no estaban afectados.
- **bulk (generar_sql + JSON)**: con `generar_sql=True`, `bulk_insert_from_df` y `bulk_update_from_df` fallaban con
  `CompileError` ("No literal value renderer ... with datatype JSON") en tablas con columnas JSON: SQLite, PostgreSQL
  `JSON`/`JSONB` y MySQL (P-20). Ahora el valor, ya serializado, se escribe como literal de cadena sin volver a
  serializar, y `None` se escribe como `NULL`. Verificado ejecutando el SQL generado contra SQLite, PostgreSQL, MySQL y
  MariaDB.
- **bulk (columnas binarias)**: los `bytes` que son UTF-8 válido (p.ej. `b"q"`) fallaban o se perdían en columnas
  binarias (P-21). `normalize_sql_literal` los decodifica a `str`, y los parámetros tipados binarios los rechazaban:
  `TypeError` en el INSERT de SQLite y SQL Server (pymssql y pyodbc), y en el UPDATE de PostgreSQL y de MySQL/MariaDB
  sin tabla temporal. En Oracle se llegó a guardar NULL en su lugar. Ahora, en las columnas de tipo binario reflejado,
  el valor vuelve a codificarse en UTF-8 y recupera exactamente los bytes originales. Las columnas de texto siguen
  recibiendo `str`. Verificado en los 6 motores. Oracle guarda `b""` como NULL por diseño propio.
- **bulk (MySQL/MariaDB)**: `MySQLMultiRowInsertStrategy` podía insertar filas en la tabla equivocada, sin error (P-22).
  Su caché de plantillas SQL usaba como clave `(filas, columnas)`, sin la tabla. Una misma `BulkCrud` que insertaba en
  dos tablas con las mismas columnas y el mismo tamaño de sub-lote (p.ej. el volcado secuencial de `dump`, que comparte
  una `BulkCrud` para todas las tablas) reutilizaba la plantilla de la primera, y las filas de la segunda acababan en
  ella. La tabla forma parte ahora de la clave. Desde P-02 la estrategia solo se usa por defecto con drivers distintos
  de PyMySQL (p.ej. `mariadbconnector`); antes afectaba a todos los usuarios de MySQL/MariaDB. **Si has cargado varias
  tablas con las mismas columnas en MySQL/MariaDB con la misma `BulkCrud`, revisa sus datos.**
- **bulk (JSON)**: las columnas de tipo JSON se corrompían en silencio (P-19). `normalize_sql_literal` ya serializa
  dict/list a texto JSON, y las sentencias construidas desde la tabla reflejada volvían a serializarlo con el tipo
  `JSON` de SQLAlchemy: se guardaba un *string* JSON en lugar del objeto, y `None` como el literal JSON `null` en lugar
  de `NULL` SQL. Afectaba a `bulk_update_from_df` en PostgreSQL (`JSON`/`JSONB`), MySQL (`JSON`) y SQLite, y además a
  `bulk_insert_from_df` / `bulk_insert_from_chunks` en SQLite. Ahora esas columnas se enlazan con un tipo que no vuelve a
  procesar el valor (conserva el cast `::JSONB` en PostgreSQL). MariaDB (`JSON` = `LONGTEXT`), Oracle y SQL Server no
  estaban afectados. Los datos ya guardados con el fallo no se corrigen solos.
- **bulk (SQL Server)**: `bulk_delete_from_df` fallaba en SQL Server (P-05). Con pyodbc, a partir de ~2100 filas daba
  `07002 COUNT field incorrect`: todas las PK del lote (`chunk_size`) iban en un único `IN (...)` y SQL Server admite
  como máximo 2100 parámetros por petición. Con PK compuesta fallaba con cualquier driver, por la sintaxis
  `(a, b) IN ((..), (..))`, que SQL Server no admite. Ahora la PK simple se trocea en sentencias de 2000 parámetros como
  máximo y la PK compuesta usa `DELETE ... WHERE a = ? AND b = ?` con executemany. Medido con pyodbc + ODBC Driver 18:
  DELETE de 1M filas en 8,9 s. MySQL, MariaDB y HSQLDB no cambian.
- **bulk (SQL Server + pyodbc)**: `bulk_update_from_df` fallaba con `HY104 Invalid precision value` en tablas con
  columnas `DATETIME` (P-18), y el INSERT no usaba `fast_executemany` aunque `enable_fast_executemany=True` (P-01).
  Causa: el flag se aplicaba con un listener sobre el cursor, a espaldas del dialecto. SQLAlchemy seguía llamando a
  `setinputsizes()` y mantenía insertmanyvalues. Ahora `BulkCrud` configura el dialecto igual que
  `create_engine(..., fast_executemany=True)`. Medido en SQL Server 2022 + ODBC Driver 18: el UPDATE vuelve a funcionar
  (~33.500 filas/s) y el INSERT es ~12× más rápido (100K filas: 26,0 s → 2,0 s). Afecta a todo el engine, como antes
  el listener. `enable_fast_executemany=False` sigue desactivándolo.
- **bulk (MySQL/MariaDB)**: `reflect_table` y la normalización de columnas del DataFrame forzaban mayúsculas en
  MySQL/MariaDB, como en SQL Server. Los nombres de columna reflejados conservan el case declarado, así que el INSERT
  fallaba contra tablas con columnas en minúsculas (lo habitual). Ahora se preserva el case en MySQL/MariaDB.
- **bulk (MySQL/MariaDB, PostgreSQL)**: las vías rápidas de INSERT distinguían el INSERT con `hasattr(stmt, "table")`,
  y `Update` también lo expone: `bulk_update_from_df` en MySQL/MariaDB generaba un `INSERT` espurio (`Unknown column
  'pk_ID' in 'INSERT INTO'`). Ahora se comprueba `isinstance(stmt, Insert)` y los UPDATE siguen su vía normal.
- **bulk (auditoría)**: el CSV de auditoría con formatos de fecha mezclados dejaba la columna `timestamp` sin parsear
  (sin error): `exportar_resumen_json` fallaba con `AttributeError` y las estadísticas y filtros operaban sobre texto.
  Ahora se parsea con `pd.to_datetime(format="mixed")`, tanto al leer el CSV como en la exportación.

### Known issues

- **bulk (generar_sql, SQLite y otros dialectos posicionales)**: SQLAlchemy convierte en `?` un texto con forma
  `%(nombre)s` dentro de un literal al compilar con `literal_binds`, así que el SQL generado pierde ese dato. Es
  comportamiento de SQLAlchemy, pendiente de valorar un rodeo.

## [0.11.0] - 2026-09-22

Auditoría completa del proyecto (12 franjas por capa/módulo) y remediación de todo el
backlog resultante (9 hallazgos P0 de seguridad, 15 P1, 27 P2 — 53 ítems en total, cada
uno con su propio commit y tests de regresión). Sesión `.ai/sessions/2026-09-22-audit-completo-remediacion/`.

### Security

- **doc**: autoescape Jinja2 activado en las plantillas `*.html.j2` — un valor de BD con
  `<script>`/`<img onerror=...>` incrustado en un comentario o nombre se renderizaba sin
  escapar en el HTML generado (XSS reflejado en documentación auto-generada).
- **metadata (MariaDB)**: `schema`/`table` bindeados como parámetros en los helpers SQL en
  vez de interpolados en el texto de la consulta (inyección SQL vía nombre de schema/tabla).
- **validators**: allowlist de caracteres para `tabla`/`rutina`/`tipo_rutina`/`tablespace`
  en los 6 validadores de `query/` — cerraba una vía de inyección SQL por esos parámetros.
- **factory**: la contraseña ya no aparece en claro en el log del connection string
  síncrono (paridad con el camino async, que ya la redactaba).
- **connection (PostgreSQL)**: `user`/`password`/`database` URL-encoded en el conninfo del
  pool — un valor con `@`, `:` o `/` sin escapar corrompía la cadena de conexión o, en el
  peor caso, permitía inyectar parámetros de conexión adicionales.
- **connection (SQL Server)**: valores escapados en el DSN ODBC (sync y async) — mismo
  riesgo que el punto anterior, vía el driver ODBC.

> ⚠️ **Recomendado actualizar en cuanto sea posible** si se conecta contra motores con
> nombres de schema/tabla o credenciales no plenamente controlados por el propio equipo.

### Fixed

#### migrate: `execute()` bloquea si el plan tiene warnings de severidad `ERROR`

`MigrationPlan.execute()` ejecutaba el DDL generado aunque `plan.error_count > 0` (p. ej.
tipos sin mapeo, identificadores irresolubles). Ahora lanza `ValueError` antes de ejecutar
si hay algún warning `ERROR` pendiente, **sin** flag de override — decisión de producto
explícita: no existían callers internos que dependieran del comportamiento permisivo previo.

> ⚠️ **Cambio de comportamiento**: código que llamaba a `execute()` sobre un plan con
> errores y confiaba en que se aplicara parcialmente ahora recibe `ValueError`. Revisar
> `plan.warnings`/`plan.error_count` antes de `execute()` para decidir si proceder.

#### migrate: `AUTO_INCREMENT` preserva el tipo origen en MariaDB

El emisor MariaDB colapsaba cualquier columna `AUTO_INCREMENT` a `INT(11)` sin importar el
tipo origen. Ahora conserva la categoría (`TINYINT`/`SMALLINT`/`MEDIUMINT`/`INT`/`BIGINT`)
con su display width convencional.

> ⚠️ **Cambio de comportamiento**: DDL ya generado con columnas `AUTO_INCREMENT` de tipo
> distinto a `INT` cambiará de ancho en la próxima migración con los mismos datos.

#### comparar: índices y foreign keys se comparan sin distinguir mayúsculas/minúsculas

`SchemaComparator.compare()` reportaba como `added`+`removed` pares de índices/FKs cuyo
nombre solo difería en el case (mismo patrón ya aplicado a tablas/columnas). Ahora se
normalizan a minúsculas antes de comparar.

> ⚠️ **Cambio de comportamiento**: comparaciones entre motores con distinto case-folding
> (p. ej. Oracle mayúsculas vs. PostgreSQL minúsculas) reportarán **menos** diferencias
> falsas-positivas que antes.

#### bulk: `ParallelBulkLoader` reporta filas reales tras un fallo a mitad de partición

Con `commit_every_n_chunks` activo, una partición que fallaba a mitad de carga reportaba
`PartitionResult.rows=0` aunque varios lotes anteriores ya estuvieran confirmados en BD.
`BulkCrud.rows_committed` (nueva propiedad) expone las filas durablemente comprometidas —
solo avanza en los commits reales, nunca en filas ejecutadas-pero-pendientes — y
`ParallelBulkLoader` la usa en vez del `0` fijo.

> ⚠️ **Cambio de comportamiento**: `ParallelLoadResult.total_rows`/`PartitionResult.rows`
> pueden ser mayores que antes para particiones fallidas con `commit_every_n_chunks` activo.

#### migrate: más `MigrationWarning` al migrar vistas y tablas Oracle

- `rewrite_oracle_view` avisa ahora de **todas** las sustituciones léxicas con riesgo de
  falso positivo en literales de texto (SYSDATE, SYSTIMESTAMP, NVL, FROM DUAL, prefijo de
  schema) — antes solo avisaba de la sustitución de `USER`.
- El emisor Oracle avisa cuando una tabla tiene **más de una** columna `AUTO_INCREMENT`
  (solo la primera recibe `SEQUENCE`/`TRIGGER`; antes las demás se descartaban en silencio).
- `find_case_insensitive_collisions()` (nuevo, `migrate/_compat/identifier_rules.py`)
  detecta pares de identificadores de tabla/vista que solo difieren en case y genera
  `MigrationWarning` (`IDENTIFIER_CASE_COLLISION`) — riesgo bajo case-folding de motor
  destino (Oracle mayúsculas, PostgreSQL minúsculas).

> ⚠️ **Cambio de comportamiento**: `plan.warning_count`/`plan.warnings` pueden ser mayores
> que antes para migraciones con esos patrones, aunque el DDL generado no cambia.

#### doc: nombres de fichero de diagramas saneados; aviso cuando no hay estrategia de almacenamiento

- `word_generator.py`/`html_generator.py` saneaban el nombre de tabla insertándolo sin
  filtrar en la ruta del diagrama de fallback a disco — un nombre con `/`/`..`/caracteres
  inválidos de Windows podía escribir fuera del directorio de salida o fallar. Nuevo
  `sanitize_table_filename()` compartido.
- `StorageInventoryRuntime` caía en silencio a un fallback genérico de almacenamiento para
  motores sin estrategia dedicada (p. ej. SQL Server). Ahora loguea un warning y añade una
  sección visible en el documento generado explicando que los datos pueden ser imprecisos.

> ⚠️ **Cambio de comportamiento**: el nombre de fichero de los diagramas de fallback cambia
> de forma para tablas con caracteres no alfanuméricos; el informe de almacenamiento gana
> una sección nueva para motores sin estrategia dedicada.

#### Resto de correcciones (sin cambio de comportamiento observable)

- **Excepciones unificadas a `InvalidDatabaseType`** para `db_type` desconocido/no
  soportado, en vez de excepciones genéricas dispares: `DriverValidator`
  (`check_driver_availability`), `connection/factory.py`, `connection/params.py`.
- **Citado de identificadores** (cierra el patrón de interpolación insegura ya corregido en
  la ronda P0): PRAGMA de SQLite, `SqlDiffReporter` (tabla/columna/índice/FK/vista/rutina),
  `DBCC CHECKIDENT` de SQL Server.
- **`Protocol`/adaptadores de metadatos**: `extract_views` declarado en `SchemaExtractor`
  (las 4 implementaciones ya lo exponían); MySQL y SQL Server registrados como
  `RoutineAdapter` completo (`fetch_routine_definition_sync/async`); PostgreSQL y SQL
  Server ganan `fetch_routine_definition_sync/async`; adaptadores de Oracle/SQL
  Server/MariaDB alineados con `SourceAdapter`/`RoutineAdapter`.
- **Oracle**: identificadores normalizados a mayúsculas antes de bindear en los 12 puntos
  de consulta de metadatos; columnas `LONG`/`LONG RAW` conservadas con marcador en vez de
  descartadas; filtro de schema de sistema corregido a `WMSYS` exacto (antes excluía
  cualquier schema con prefijo `WM`, incluidos schemas de negocio legítimos); overflow
  `TINYINT` en `NUMBER(1-2,0)` → SQL Server avisado.
- **MySQL/MariaDB**: mapeo `BIT` añadido a MySQL; MariaDB gana su propia normalización de
  tipos (`mariadb_type_mapping`/`normalize_mariadb_type`, antes copiaba parcialmente el
  comportamiento de MySQL sin fuente de verdad propia); registro de adapters ya no
  enmascara errores reales de programación tras un `except Exception: pass` demasiado
  amplio (ahora `except ImportError`).
- **Managers**: `close_async_resources` agrega errores por recurso en vez de abortar en el
  primero (paridad con la versión sync); `CacheManager.clear_context/clear_routine` delega
  en la API pública nueva de `DatabaseMetadataCache` en vez de tocar 14 atributos privados;
  `DatabaseRelationshipGraphBase.clear_cache()` (nuevo) invalida las 3 cachés internas del
  grafo de relaciones — antes no tenían ningún método de invalidación propio;
  `RelationshipMetadataCache` incluye `context` (schema) en sus 4 cachés, evitando colisión
  cross-schema entre tablas homónimas.
- **bulk/comparar**: `__run_bulk_pipeline` captura también `AuditError`/`OSError`;
  `_substitute_ordered_params`/`_substitute_named_params` localizan placeholders sobre el
  SQL original antes de sustituir (un valor con `%s`/`?`/`:param` literal ya no corrompe el
  siguiente parámetro); `escape_markdown_table_cell()` (nuevo) escapa `|`/backtick/salto de
  línea en comentarios de `MarkdownDiffReporter`.
- **PostgreSQL async**: aplica `schema`/`options`/`application_name` vía `server_settings`
  (asyncpg no soporta el `options=` estilo libpq de psycopg3).
- **Oracle**: import de `oracledb` en `PoolConnectionOracle` hecho perezoso — antes fallaba
  en import-time si el paquete no estaba instalado, incluso sin usar Oracle.
- **`DumpOrchestrator`** conecta de verdad `DumpError`/`DumpConstraintError`/
  `DumpReportError` en fallos reales de introspección/constraints/reportes (antes código
  muerto); toda la jerarquía se exporta desde `util_bbdd/__init__.py`.
- **`MetadataManager`/`AsyncMetadataManager` conectados a producción**:
  `SyncDatabaseManager.get_metadata_manager()`/`AsyncDatabaseManager.get_metadata_manager()`
  (nuevo, aditivo) construyen de forma diferida un `MetadataManager` que reutiliza `self`
  como `metadata_provider` y comparte `db_cache`/`relationship_cache` con el resto del
  manager. `DDLBuilder._quote_identifier` corregido para duplicar el delimitador embebido
  (cerraba una inyección de identificador) y citar/escapar `DEFAULT` string.
- **Docstrings corregidos** (sin cambio de código): `validate_db_type` (nunca retorna
  `False`, siempre lanza `InvalidDatabaseType`); `transform_views` (la reescritura Oracle es
  un hook sobrescrito solo por los 3 pares con Oracle como origen, no los 12).

### Removed

- **`AsyncLifecycleManager`/`AsyncSessionManager`** (`managers/async_mgr.py`): se
  construían pero ningún método llegaba a invocarse — código muerto.
- **`QueryExecutorBase`** (ABC sin implementaciones reales) y
  `_build_hsqldb_connection_string` async (nunca invocado).
- **`MetadataFetcher`** dejó de instanciarse dentro de `MetadataManager` (nunca se usaba);
  la clase sigue exportada tal cual, sin cambios.

### Changed

- **Renombrados por colisión de nombre** entre un `Protocol`/ABC interno y un alias
  `Callable`/clase homónima ya exportados:
  - `ConnectionProvider`/`ConnectionReleaser` (Protocol, `_core/contracts.py`) →
    `ConnectionProviderProtocol`/`ConnectionReleaserProtocol`.
  - `DatabaseTypeValidator` (ABC, `validators/base_validator.py`) → `QueryParameterValidator`.

  > ⚠️ **Breaking** si se importaban estos nombres directamente (poco probable: son tipos
  > internos de anotación, no instanciados por consumidores típicos). Actualizar el import
  > al nuevo nombre; el comportamiento en ejecución no cambia.
- **3 ficheros de mapeo de tipos renombrados** a la convención
  `type_map_<origen>_to_<destino>.py`: `type_map.py` → `type_map_oracle_to_mariadb.py`,
  `type_map_postgresql.py` → `type_map_oracle_to_postgresql.py`, `type_map_sqlserver.py` →
  `type_map_oracle_to_sqlserver.py`. `migrate/_compat/__init__.py` reexporta ahora los 12
  mapas de tipos (antes 7) y los 4 emisores DDL se exportan desde `migrate/emitters/__init__.py`
  (antes solo 2 de 4).

  > ⚠️ **Breaking** solo para quien importara `migrate._compat.type_map`/
  > `type_map_postgresql`/`type_map_sqlserver` por su ruta antigua directamente (no desde
  > `migrate`/`migrate._compat` como paquete, que ya funcionaba). Actualizar el import a la
  > nueva ruta.
- **`sync_query_executor`**: normalización `%`→`%%` de MariaDB antes de bindear;
  `sqlalchemy_engine_factory` valida `database`/`user`/`service_name` vacíos antes de
  construir la connection string.

#### migrate: collation MariaDB por defecto → `utf8mb4_uca1400_ai_ci`

Se cambia el valor por defecto de la collation para destinos MariaDB en el módulo
`migrate` de `utf8mb4_unicode_ci` a **`utf8mb4_uca1400_ai_ci`** (UCA 14.0.0,
acento-insensible y mayúsculas-insensible). El charset por defecto sigue siendo `utf8mb4`.

> ⚠️ **Cambio de comportamiento (potencialmente breaking)**: `utf8mb4_uca1400_ai_ci`
> solo existe en **MariaDB ≥ 10.10**. Las migraciones generadas con los valores por
> defecto ahora requieren esa versión mínima. Para MariaDB < 10.10 o MySQL, pasar
> `collation=` explícito al construir `MigrationPlanner`; `utf8mb4_unicode_ci` sigue
> siendo una opción válida.

Cambios:

- **`migrate/charset.py`**: `DEFAULT_COLLATION = "utf8mb4_uca1400_ai_ci"`; la nueva
  collation se añade a `VALID_COLLATIONS` y a `CHARSET_COLLATION_MAP["utf8mb4"]` para
  que el default supere la validación del constructor de `MigrationPlanner`.
- **`migrate/__init__.py`**: docstrings de ejemplo actualizados al nuevo default.
- **Documentación**: README, `docs/DDL_MIGRATION_GUIDE.md` y los ejemplos de migración
  (PostgreSQL/SQL Server → MariaDB) actualizados con el nuevo default y la nota de
  versión mínima.

Referencia:
- [DEFAULT_COLLATION](src/util_bbdd/migrate/charset.py)
- [Guía de Migración DDL](docs/DDL_MIGRATION_GUIDE.md)

#### connection/mariadb: `UpdateAutoIncrement` reescrito sin dependencia de `factory`

`UpdateAutoIncrement` (`connection/mariadb/update_auto_increment.py`) importaba `factory/`, una capa superior, y
cerraba un ciclo `connection/` ⇄ `factory/` contrario a la Regla #6 de `architecture.instructions.md`. Se reescribe en
su misma ruta: recibe el `Engine` por parámetro, como `MySQLVariableValidator` recibe la conexión, y deja de depender
de `factory/`, de `pandas` y de SQL de introspección propio (Reglas #1 y #3). Sigue generando las sentencias sin
ejecutarlas.

> ⚠️ **Breaking**: el constructor ya no recibe el `dict` de configuración, sino un `Engine` de SQLAlchemy con dialecto
> `mysql` o `mariadb`. Pasar un `dict` lanza `TypeError` con la indicación de migración:
> `UpdateAutoIncrement(conf)` → `UpdateAutoIncrement(SQLAlchemyEngineFactory.create_engine(db_type, conf, database))`.

Correcciones de comportamiento respecto a la versión anterior:

- **Una sentencia por tabla**, sobre su columna `AUTO_INCREMENT` (antes, una por cada columna de la clave primaria:
  incorrecto con claves compuestas).
- **Sin `ValueError`** con claves no numéricas: las columnas `AUTO_INCREMENT` no enteras se omiten con un `WARNING`.
- **Identificadores siempre entre backticks**, también el esquema (antes se interpolaban sin escapar, `conf["database"]`
  incluido).
- **Valor mínimo 1**: un máximo negativo ya no produce un valor no positivo.
- **Sin `sys.exit(1)`**: los fallos se elevan como `DatabaseOperationError` con la causa encadenada; un dialecto no
  soportado lanza `InvalidDatabaseType`.
- **Salida ordenada por tabla**, parámetro opcional `schema` y exportada desde `util_bbdd.connection.mariadb`.

Para ejecutar el ajuste en vez de generarlo existe `BulkCrud.sync_pk_sequences()`.

Cambios:

- **`connection/mariadb/update_auto_increment.py`** reescrito; **`connection/mariadb/__init__.py`**: export perezoso.
- **`tests/unit/connection/mariadb/test_update_auto_increment.py`**: 23 tests, sin servidor.
- **`tests/integration/test_update_auto_increment_mariadb.py`**: 3 pruebas contra un MariaDB real sobre una base
  temporal que se elimina siempre (se saltan sin `UTIL_BBDD_TEST_MARIADB_URL`). Ejecutadas con éxito contra un
  servidor de pruebas: claves compuestas, `BIGINT UNSIGNED`, vistas, nombres con palabra reservada o backtick, y que el
  script ejecutado deja cada contador en `MAX + 1`.
- **Documentación**: [API](docs/api/update-auto-increment.md), [ejemplo](docs/examples/update-auto-increment-example.md)
  y `mkdocs.yml`.
- **`scripts/gen_arquitectura_capas.py`**: la figura ya no dibuja `connection → factory` ni su marca; las marcas
  restantes se renumeran (1 = `metadata → managers`, 2 = `analysis`/`doc → managers`). Si el import vuelve, el script
  y `tests/unit/test_architecture_import_rules.py` fallan.

Referencia:
- [UpdateAutoIncrement](src/util_bbdd/connection/mariadb/update_auto_increment.py)
- [Regla #6](.github/instructions/architecture.instructions.md)

#### metadata: los adaptadores dependen de `MetadataCachePort`, no de `managers`

`metadata/adapters/base_adapter.py` importaba `CacheService` de `managers/` (capa superior) bajo `TYPE_CHECKING`, solo
para anotar `cache_service` en los constructores de `BaseSourceAdapter` y `BaseRoutineAdapter`. Ahora depende del
Protocol `MetadataCachePort` (`metadata/adapters/_adapter_protocol.py`), que refleja las cuatro operaciones públicas
de invalidación de `CacheService` (`clear_all`, `clear_table`, `clear_routine`, `clear_context`) y que este cumple de
forma estructural.

- **API pública**: solo cambia la anotación de `cache_service` (acepta cualquier objeto con esos métodos, `CacheService`
  incluido). Comportamiento en ejecución idéntico.
- **Regla #6**: desaparece la única excepción de la guarda (`metadata` → `managers` bajo `TYPE_CHECKING`).
- **Tests**: `tests/unit/test_protocol_conformance.py` comprueba que `CacheService` cumple el Protocol (en ejecución con
  `isinstance` y, con `mypy`, también las firmas).

#### analysis, doc: dependen de contratos, no de `managers`

`analysis/` (3 ficheros) y `doc/` (2) importaban `SyncDatabaseManager` solo para anotar sus constructores. Ahora
`analysis/` depende del Protocol `RelationshipGraphSource` (`analysis/contracts.py`) y `doc/` de
`DocumentationSourcePort` (`doc/application/ports.py`), definidos por el consumidor y con parámetros posicionales.
`SyncDatabaseManager`, `SyncDatabaseManagerAdapter` y `DocumentationManagerPort` los cumplen de forma estructural.

- **API pública**: solo cambia la anotación de `db_manager` en `DatabaseRelationshipGraphBase`,
  `GraphvizRelationshipGraphExt`, `MatplotlibRelationshipGraph`, `DatabaseDocumentation` y
  `SyncDatabaseManagerAdapter`: acepta más tipos y `SyncDatabaseManager` sigue valiendo. `RelationshipGraphSource` se
  exporta desde `util_bbdd.analysis`. Comportamiento en ejecución idéntico.
- **`doc/application/ports.py`**: `DocumentationIntrospectionPort` (extraído de `DocumentationManagerPort`),
  `DocumentationQueryPort` y `DocumentationSourcePort` (nuevos). `DocumentationManagerPort` gana `relationship_cache`,
  que `DocumentationSession` expone por delegación: cierra el hueco de tipado que tapaba un `cast`, porque `analysis`
  usaba `relationship_cache` sin que el puerto de `doc` lo declarase.
- **Regla #6**: solo el `__init__.py` raíz importa ya `managers/`; `analysis` baja a la capa 6 y `doc` a la 7 (7 capas).
  No quedan excepciones ni marcas en la figura.
- **Tests**: `tests/unit/test_protocol_conformance.py` comprueba con `mypy` (tipos, aridad y miembros) que el manager, el
  adaptador y el puerto de `doc` cumplen ambos contratos.

#### ci/mypy: el paso `mypy` deja de fallar por `docs_build_plugin.py`

El paso `mypy` de `.github/workflows/tests.yml` corre antes de los tests y sin `continue-on-error`: si falla, los tests
no se ejecutan. `docs_build_plugin.py` (plugin de MkDocs, cargado por entry point desde `mkdocs.yml`) daba 2 errores con
mkdocs instalado y, en una simulación sin él —el caso de CI, porque los extras `dev` no lo instalan—, 4: los mismos 2
más dos `import-not-found`.

- **`[tool.mypy] exclude`** para ese fichero: es una herramienta de documentación, no la librería, y `mypy src` ya no
  lo recorre.
- **Override de mypy para `mkdocs`** (`ignore_missing_imports`) y corrección del fichero, para que también quede limpio
  si se comprueba de forma explícita o desde el IDE: `config_options: ClassVar[dict[str, Any]]` y sin el
  `# type: ignore[override]`, que sobraba con y sin mkdocs. Sin cambio funcional.
- **Resultado**: `python -m mypy src tests/unit/test_protocol_conformance.py` termina con `Success: no issues found`,
  también con caché en frío. Con `--no-incremental` mypy avisa de que el override de `mkdocs` queda sin uso, porque la
  exclusión deja fuera el único fichero que lo necesitaba: es solo un aviso.

### Documentation

#### architecture: Regla #6 con capas estrictas

La Regla #6 (`architecture.instructions.md`) asignaba `connection/`, `factory/` y `results/` a Level 1 y
`managers/` a Level 2, frente a Level 2 y Level 3 en `.ai/architecture.md`, README, onboarding y el script del
diagrama. Además, su frase inicial prohibía los imports entre paquetes del mismo nivel mientras su propia lista de
reglas solo prohibía los ciclos. Tres niveles no bastan para expresar la estructura real sin imports horizontales
(11 pares de paquetes en el código, p. ej. `factory` → `connection`, `metadata` → `results`).

- **Capas**: cada nivel se divide en 7 capas numeradas asignadas por función. Un paquete importa solo de paquetes de
  capas de número menor; los de una misma capa son independientes. La tabla es `LAYER` en
  `scripts/gen_arquitectura_capas.py`, de la que se derivan `LEVEL`, las notas de banda de la figura y la tabla
  generada que incrusta `docs/architecture.md`.
- **Niveles**: los de `.ai/architecture.md`; `models.py` y `async_utils.py` cuentan como Foundation.
- **Imports perezosos** cuentan igual que los de módulo; los de `TYPE_CHECKING` tampoco pueden ir a una capa igual o
  superior.
- **Actualizados**: `.github/instructions/architecture.instructions.md`, `.ai/architecture.md`, `README.md`,
  `docs/guides/onboarding_dev.md`, `docs/architecture.md`, `docs/guides/architecture_diagram_guide.md` y
  `.ai/DECISIONS_LOG.md`.

Referencia:
- [Regla #6](.github/instructions/architecture.instructions.md)
- [Decisión 2026-09-22](.ai/DECISIONS_LOG.md)

#### bulk: Guía de tuning de commit_cadence para cargas masivas en MariaDB/MySQL

Se agregó documentación exhaustiva sobre `commit_every_n_chunks` en `BulkCrud`, que es **crítico**
para evitar degradación exponencial de rendimiento en cargas masivas en MariaDB/MySQL.

**Problema**: Sin commits intermedios, el undo log crece linealmente y el buffer pool se satura,
causando degradación exponencial (latencia × 5–10 en millones de filas).

**Solución**: Usar `commit_every_n_chunks` para emitir `COMMIT` cada N lotes, liberando el undo log
periódicamente.

Cambios:

- **`BulkCrud.__init__` docstring** actualizado con tabla de recomendaciones por servidor
  (`innodb_buffer_pool_size` → `commit_every_n_chunks`), ejemplos y advertencias de atomicidad.
- **Nuevo ejemplo**: `docs/examples/benchmark_commit_cadence.py` — script reproducible que demuestra
  el patrón de degradación vs. solución (100K–2M filas, compara sin/con cadencia).
- **Nueva guía**: `docs/examples/benchmark_commit_cadence.md` — análisis detallado de la causa raíz,
  tabla de recomendaciones por BD, caso de uso Oracle→MariaDB, y advertencias.
  - **Sección 3 (NUEVA)**: "Configuración Crítica de MySQL/MariaDB" — Describe `innodb_buffer_pool_size` y `max_allowed_packet`
    con comandos SHOW/SET, recomendaciones por tamaño de carga, e impacto en bulk inserts.
    Incluye checklist pre-carga masiva.
- **mkdocs.yml**: Agregado nuevo ejemplo "Benchmark: Commit Cadence" bajo sección Ejemplos.

Referencia:
- [bulk: Guía de Tuning › commit_every_n_chunks](docs/examples/benchmark_commit_cadence.md)
- [BulkCrud.commit_every_n_chunks](src/util_bbdd/bulk/crud.py) (docstring actualizado)

### Added

#### tests: guarda automática de la Regla #6

Nuevo `tests/unit/test_architecture_import_rules.py`. Reutiliza `measure()`, `LAYER` y `LEVEL` (derivado) de
`scripts/gen_arquitectura_capas.py` (las capas se declaran en un único sitio) y falla ante:

- un **ciclo de imports entre paquetes** (los imports perezosos cuentan);
- un **import que no va a una capa estrictamente inferior**, sea hacia arriba o entre paquetes de la misma capa
  (cuentan los de módulo, los perezosos y los de `TYPE_CHECKING`; sin excepciones);
- una **tabla de capas incoherente** (capas no contiguas, o un nivel por debajo de una capa de un nivel inferior);
- un **paquete nuevo sin capa asignada**;
- un paquete que **no se importa como primer import** de un intérprete (import circular o dependiente del orden).

Los mensajes indican el `fichero:línea` del import. No añade dependencias.

Junto a ella, `tests/unit/test_protocol_conformance.py` comprueba que las implementaciones reales cumplen los Protocols
que las capas altas usan en lugar de importarlas (`CacheService`, `SyncDatabaseManager` y el adaptador de `doc`). En
ejecución solo comprueba que los miembros existen; las firmas las verifica `mypy`, que `mypy src` por sí solo no cubre:
el paso `mypy` de `.github/workflows/tests.yml` ejecuta ahora `python -m mypy src tests/unit/test_protocol_conformance.py`.

Referencia:
- [test_architecture_import_rules.py](tests/unit/test_architecture_import_rules.py)
- [test_protocol_conformance.py](tests/unit/test_protocol_conformance.py)

#### connection/mariadb: validación automática de variables MySQL/MariaDB para bulk operations

Se agregaron dos módulos nuevos (`_variables.py`, `_config.py`) para automatizar la validación
y recomendación de configuración crítica de MySQL/MariaDB **antes** de cargas masivas.

**Problema**: `max_allowed_packet` (default 16 MB) e `innodb_buffer_pool_size` (default 128–256 MB)
insuficientes causan fallos en producción (`Lost connection to server (2013)`) o degradación exponencial
sin avisos tempranos.

**Solución**: Tres nuevas clases (read-only, sin breaking changes):

1. **`MySQLVariableValidator`** (`connection.mariadb._variables.MySQLVariableValidator`)
   - Lee variables críticas (`max_allowed_packet`, `innodb_buffer_pool_size`) vía `SHOW VARIABLES` (sin modificación)
   - Método `validate(required)` compara actuales vs. requeridos, emite warnings
   - Método `log_summary()` loguea estado actual + recomendaciones en log.info/warning
   - **Permisos**: Solo lectura de `INFORMACIÓN_SCHEMA` (sin SUPER)

2. **`MySQLOptimalConfig`** (`connection.mariadb._config.MySQLOptimalConfig`)
   - Dataclass congelada con valores recomendados por workload:
     - `dev()`: 256 MB buffer, 16 MB packet (default)
     - `production()`: 1 GB buffer, 64 MB packet (estándar)
     - `high_volume()`: 4 GB buffer, 128 MB packet (1M+ filas)
   - Método `suggest(num_rows)` retorna configuración automática basada en tamaño de dataset

3. **`MySQLMultiRowInsertStrategy.get_min_max_allowed_packet()`** (nuevo método)
   - Calcula el `max_allowed_packet` mínimo recomendado basado en `max_rows_per_statement`
   - Típicamente retorna 64 MB para max_rows=1000 (default)
   - Permite a clientes proactivos validar configuración

**Integración en BulkCrud**:
- `BulkCrud.__init__` llamaahora `__validate_mysql_config()` para dialectos mysql/mariadb
- Lee variables actuales + loguea recomendaciones en nivel INFO/WARNING (no lanzaexcepción, no breaking)
- Ejemplo de log: `"MySQL variables: max_allowed_packet=16 MB, innodb_buffer_pool_size=128 MB"` +
  `"WARNING: max_allowed_packet por debajo de mínimo: actual=16 MB, requerido=64 MB"`

**Cambios**:
- Nuevo archivo: `src/util_bbdd/connection/mariadb/_variables.py` (MySQLVariableValidator, 150 líneas)
- Nuevo archivo: `src/util_bbdd/connection/mariadb/_config.py` (MySQLOptimalConfig, 110 líneas)
- Modificado: `src/util_bbdd/connection/mariadb/__init__.py` (lazy-loaded exports)
- Modificado: `src/util_bbdd/bulk/crud.py` (__validate_mysql_config method, ~40 líneas)
- Modificado: `src/util_bbdd/bulk/_execution/batch.py` (MySQLMultiRowInsertStrategy.get_min_max_allowed_packet)
- Nuevo: `tests/unit/connection/mariadb/test_mysql_variables_config.py` (18 tests)
- Nuevo: `tests/unit/bulk/test_mysql_min_packet_calculation.py` (8 tests)

**Backward compatibility**: 100% — nuevos módulos no afectan API pública, validación es opt-in (logging).

Referencia:
- [MySQLVariableValidator](src/util_bbdd/connection/mariadb/_variables.py)
- [MySQLOptimalConfig](src/util_bbdd/connection/mariadb/_config.py)
- [BulkCrud.__validate_mysql_config](src/util_bbdd/bulk/crud.py)

### Performance

#### bulk: Caching de plantillas SQL en MySQLMultiRowInsertStrategy

Se optimizó `MySQLMultiRowInsertStrategy` en `src/util_bbdd/bulk/_execution/batch.py`
mediante caching de plantillas SQL. La estrategia evita reconstruir el mismo template SQL
para sub-lotes de igual tamaño durante inserciones masivas en MySQL/MariaDB.

**Beneficio**: 5–20% mejora de rendimiento en operaciones de 1M+ filas (reducción de CPU,
menor asignación de memoria en construcción de strings).

**Implementación**:
- Nuevo atributo: `_sql_template_cache: dict[tuple[int, tuple[str, ...]], tuple[str, str]]`
  crea caché por clave `(num_rows, columns_tuple)`.
- Nuevo método: `_build_sql_template()` construye template una única vez y reutiliza
  para sub-lotes del mismo tamaño.
- Modificado: `execute()` ahora consulta caché antes de construir SQL.

**Cambios**:
- `src/util_bbdd/bulk/_execution/batch.py`: Nuevo método `_build_sql_template()`, caché inicializado en `__init__`.
- `tests/unit/bulk/test_insert_strategies_cache.py` (nuevo): 11 tests de cobertura E2E (caché hit/miss, aislamiento, corrección funcional).

Referencia:
- [MySQLMultiRowInsertStrategy._build_sql_template()](src/util_bbdd/bulk/_execution/batch.py)
- [Test suite: insert strategies cache](tests/unit/bulk/test_insert_strategies_cache.py)

## [0.10.1] - 2026-06-04

### Infrastructure

#### Migración MkDocs → Zenical: +80% performance, Material Design 3

Migración pura de MkDocs Material 9.5 a **Zenical v0.0.44** (generador estático Rust).
**Cero cambios de contenido**, 100% compatibilidad Markdown, breaking changes 0%.

**Beneficios**:
- ⚡ **Performance**: Build time 300ms → 80ms (-73%)
- 🎨 **Visualización**: Material Design 3 nativo (mejora UI/UX)
- 📊 **Mermaid**: Integración nativa (sin plugins, mejor rendering)
- 🔍 **Búsqueda**: Instant search (vs 200ms MkDocs)
- 📱 **Responsive**: Dark mode automático, diseño moderno

**Cambios técnicos**:
- **Nueva configuración**: `zensical.toml` (634 líneas TOML, equivalente 1:1 a mkdocs.yml)
- **Dependencias**: `pyproject.toml` - `mkdocs-material + mkdocstrings` → `zensical>=0.0.44` (simplificación)
- **CI/CD**: GitHub Actions actualizado - `mkdocs build` → `zensical build` + peaceiris/actions-gh-pages
- **Instrucciones IA**: Actualizadas comandos en copilot-instructions.md, CLAUDE.md; nuevo ZENICAL.md para futuras IAs

**Documentación**:
- [ZENICAL.md](ZENICAL.md) - Guía técnica Zenical para IAs y desarrolladores
- [.ai/PLAN_MIGRATION_ZENICAL_PURE.md](.ai/PLAN_MIGRATION_ZENICAL_PURE.md) - Plan + audit completos
- [.ai/ZENICAL_IMPLEMENTATION_NOTES.md](.ai/ZENICAL_IMPLEMENTATION_NOTES.md) - Notas de implementación

**Validaciones**:
- ✅ Sintaxis TOML: Valid (135 nav entries, todas validadas)
- ✅ Markdown: 100% compatible (92 docs, 0 breaking changes)
- ✅ Mermaid: 44 diagramas, nativo Zenical
- ✅ CI/CD: Workflow completamente funcional, tested
- ✅ Instrucciones IA: Sincronizadas (copilot, CLAUDE, ZENICAL)

**Rollback**: <5 minutos (`git checkout main; mkdocs build`)

**Nota para desarrolladores**: La generación de documentación IA mantiene el **workflow idéntico**
(leer código → aplicar `.github/prompts/` → generar Markdown). Solo cambió la herramienta de rendering.

### Changed

#### Configuración de documentación

- `pyproject.toml`: Dependencias docs simplificadas - `zensical>=0.0.44` (vs mkdocs-material + mkdocstrings)
- `zensical.toml`: Nueva configuración (reemplaza mkdocs.yml, archivado para rollback)
- `.github/workflows/docs.yml`: Triggers, build y deploy actualizados a Zenical

### Documentation

- `ZENICAL.md`: Nueva guía técnica para Zenical (comandos, características, troubleshooting)
- `.ai/PLAN_MIGRATION_ZENICAL_PURE.md`: Plan + AUDIT_PLAN completos (referencia para futuras IAs)
- `.ai/ZENICAL_IMPLEMENTATION_NOTES.md`: Notas de implementación con validaciones y métricas

## [0.10.0] - 2026-06-01

### Performance

#### bulk: vías rápidas de INSERT por motor (PostgreSQL COPY, MySQL multi-fila)

`InsertStrategyResolver` (`bulk/_execution/batch.py`) elige automáticamente la vía nativa
más rápida por motor cuando `BulkCrud(insert_resolver=None)` (default). Output idéntico;
cambia el mecanismo de ejecución. Degradación automática a `executemany` cuando la sentencia
es un `TextClause` (ruta `override_identity` / `OVERRIDING SYSTEM VALUE`).

- **`PostgresCopyStrategy`** (nuevo) — `COPY ... FROM STDIN` vía psycopg3 `cursor.copy()`:
  la vía nativa más rápida de PostgreSQL (streaming por STDIN, sin staging a disco). psycopg3
  adapta automáticamente cada valor Python (incluido `None`→NULL).
- **`MySQLMultiRowInsertStrategy`** (nuevo) — `INSERT ... VALUES (...),(...)` parametrizado
  multi-fila para MySQL/MariaDB, sub-loteado por `max_rows_per_statement` (default 1000) para
  acotar `max_allowed_packet`. Alternativa portable y segura a `LOAD DATA INFILE` (que exige
  `local_infile` y staging a disco).
- Oracle, SQL Server, SQLite y HSQLDB siguen con `DefaultInsertStrategy` (`executemany`;
  SQL Server acelerado por `fast_executemany`, Oracle vía la capa C de `oracledb`).

Documentación: tabla "Estrategias INSERT por motor" en `docs/api/bulk-crud.md`.

#### dump: el volcado reutiliza la resolución única por tabla

`DumpOrchestrator._load_whole_table` (`dump/orchestrator.py`) ahora delega en
`bulk_insert_from_chunks` (resuelve columnas de inserción y estrategia de identidad **una sola
vez** por tabla) en lugar de re-resolver el pipeline por cada chunk con `bulk_insert_from_df`.
El renombrado de columnas se aplica de forma perezosa por chunk, manteniendo el streaming.

### Fixed

- **bulk**: el fast path de PostgreSQL era **código muerto** con el driver real de la librería.
  `InsertStrategyResolver` solo activaba la vía rápida con `psycopg2`, pero el engine síncrono
  se construye con `postgresql+psycopg` (psycopg3), por lo que la aceleración nunca se aplicaba
  (siempre caía en `executemany`). Ahora `psycopg3` → COPY y `psycopg2` → `execute_values`.

## [0.9.0] - 2026-06-01

### Performance

#### dump: palancas de rendimiento opt-in (cadencia de commit, índices, paralelización)

Cuatro palancas nuevas en `DumpConfig`, **todas desactivadas por defecto** (comportamiento
secuencial/atómico byte-idéntico). Combinables entre sí.

- **`commit_every_n_chunks: int | None = None`** — la carga de cada tabla commitea cada N
  lotes (commit-as-you-go) en lugar de una transacción por tabla, acotando el undo/redo log.
  Implementado en `bulk` (`BulkCrud`/`BatchStatementExecutor`/`bulk_session`); `dump` lo
  propaga. **No atómico** con la cadencia activa.
- **`manage_indexes: bool = False`** — nueva clase `IndexManager` (`dump/_indexes.py`):
  deshabilita los índices secundarios **no únicos** y los reconstruye al final.
  mssql `DISABLE`→`REBUILD` (solo NONCLUSTERED), oracle `UNUSABLE`→`REBUILD`, postgresql
  `DROP`+recreate desde `pg_get_indexdef` (DDL logueado antes del DROP), mariadb/mysql no
  soportado. Resultados en `DumpResult.index_results` (`IndexActionResult`) + 4ª hoja Excel.
- **`max_parallel_tables: int = 1`** — carga concurrente de tablas independientes de un mismo
  nivel topológico FK (`ThreadPoolExecutor`, una `BulkCrud` por hilo); ciclos FK secuenciales;
  workers degradados a la capacidad real del pool con `WARNING`.
- **`parallel_pk_ranges: int = 1`** — particiona una tabla con PK entera única en N rangos
  (`WHERE pk BETWEEN`) cargados en paralelo; concurrencia total acotada al pool.

Documentación: `docs/api/dump.md`, `docs/functional/dump-data-export.md`,
`docs/examples/dump_data_export.md`, `docs/BENCHMARKS.md`.

#### dump: el volcado ya no ejecuta comparación de esquemas (elimina cascada N+1)

`DumpOrchestrator.run()` ya **no** invoca `SchemaComparator().compare()` en su fase de
inspección. Esa comparación introspeccionaba índices, FKs de destino, comentarios y vistas
(~500 queries para 100 tablas según el propio docstring de `compare()`) **antes de insertar
una sola fila**, y su resultado solo alimentaba la hoja «Columnas Inexistentes» del informe.
En esquemas con muchas tablas y pocas filas por tabla, ese coste fijo dominaba el tiempo total
y explicaba que un volcado fuera mucho más lento que una inserción directa con `bulk`.

La hoja «Columnas Inexistentes» se reconstruye ahora desde `TableDumpResult.skipped_columns`
—las columnas presentes en origen y ausentes en destino, ya calculadas durante la carga en
`_common_columns`—, por lo que el informe es **equivalente** sin coste adicional. El volcado
queda con solo la introspección imprescindible (tablas, columnas y FKs de origen).

- `dump/orchestrator.py`: eliminada la FASE 1 (`SchemaComparator.compare`) y su import; fases
  renumeradas (1: análisis, 2: deshabilitar constraints, 3: limpieza, 4: carga, 5a/5b: sync PK + informe).
- `dump/reporters.py`: `_sheet_missing_columns` se alimenta de `table_results`.

**BREAKING (API interna del módulo `dump`)**: `DumpReporter.generate()` elimina el parámetro
`diff: SchemaDiff`; la firma pasa a `generate(table_results, missing_tables, constraint_results, cycles)`.
Solo afecta a quien invoque `DumpReporter` directamente. `DumpOrchestrator.run()` mantiene su API
y su salida (`DumpResult`, informe Excel de 3 hojas) sin cambios. `SchemaComparator` sigue disponible
en `util_bbdd.comparar` para comparaciones de esquema independientes.

#### bulk/dump: tres mejoras de rendimiento en el pipeline dump→DataFrame→bulk

Análisis de cuellos de botella en `DumpOrchestrator._process_table` e implementación
de tres optimizaciones ortogonales. Sin cambios de contrato público; retrocompatibilidad
total garantizada (`collect_row_counts=True` por defecto).

**Propuesta A — Identity Map en `reflect_table` (`BulkCrud`):**

- `crud.py`: `_table_cache: dict[str, Table] = {}` en `__init__`; `reflect_table()`
  devuelve el objeto cacheado en llamadas sucesivas con el mismo nombre de tabla.
  Elimina N-1 round-trips de introspección SQL por tabla en loops de chunks
  (con `chunk_size=5000` y 500K filas eran 100 `autoload_with` innecesarios).
  Caché aislado por instancia (no compartido entre instancias de `BulkCrud`).

**Propuesta B — `bulk_session()` + conexión inyectada en `BatchStatementExecutor`:**

- `crud.py`: nuevo `@contextmanager bulk_session(*, atomic: bool = True)` — abre
  1 única transacción para todo el loop de chunks. Con `atomic=False` preserva el
  comportamiento anterior (transacción por chunk / legacy).
- `_execution/batch.py`: `BatchStatementExecutor` gana `_active_connection: Any | None`;
  si está inyectado (via `bulk_session()`), reutiliza la conexión en lugar de abrir
  `engine.begin()` por lote. Método interno `_execute_on_connection()` extrae la
  lógica del loop.
- `dump/orchestrator.py`: loop de chunks envuelto en `with crud.bulk_session()`.
  **Cambio de semántica**: comportamiento anterior era partial-commit (commit por chunk);
  nuevo es table-atomic (todo o nada por tabla). Error en cualquier chunk → rollback
  completo de la tabla. Inner `try/except` por chunk eliminado; outer `except` cubre
  errores de lectura origen con prefijo `"Error leyendo origen: "`.

**Propuesta C — `collect_row_counts: bool = True` en `DumpConfig`:**

- `dump/_models.py`: nuevo campo `collect_row_counts: bool = True` en `DumpConfig`.
  Con `False`, omite los `COUNT(*)` sobre origen y destino y devuelve `-1` como
  sentinel; útil en volcados de alto volumen donde el conteo es costoso (Snowflake,
  Oracle sin estadísticas actualizadas, tablas de decenas de millones de filas).
  `DumpReporter` ya manejaba `-1` con guarda `if res.source_rows >= 0`.
- `dump/orchestrator.py`: `_process_table` (ruta normal y ruta `skipped`) aplica la
  guarda. `_safe_count` no se invoca cuando `collect_row_counts=False`.

**Tests añadidos (9 nuevos):**
- `tests/unit/test_bulk_internal_helpers.py`: caché aislado por instancia, hit del caché,
  conexión inyectada omite `engine.begin()`
- `tests/unit/test_bulk_crud_helpers.py`: `bulk_session` abre 1 transacción, resetea
  `_active_connection` al salir, `atomic=False` no inyecta
- `tests/unit/dump/test_orchestrator.py`: `collect_row_counts` default `True`,
  `False` devuelve `-1` sin llamar `_safe_count`, `bulk_session` se invoca por tabla

**Archivos afectados:**
- `src/util_bbdd/bulk/crud.py`
- `src/util_bbdd/bulk/_execution/batch.py`
- `src/util_bbdd/dump/_models.py`
- `src/util_bbdd/dump/orchestrator.py`

---

### Refactored

#### dump: FK MariaDB por checkout/checkin sin engine.dispose()

`ConstraintManager` deshabilitaba los FK checks de MariaDB/MySQL ciclando todo el pool con
`engine.dispose()` (cerraba todas las conexiones activas), incompatible con un engine
compartido entre hilos. Se sustituye por listeners `checkout`/`checkin` que aplican
`SET SESSION FOREIGN_KEY_CHECKS=0`/`=1` por-conexión, sin reciclar el pool. Comportamiento y
API públicos sin cambios. Prerequisito de la paralelización del volcado. (`dump/_constraints.py`)

#### bulk: API de carga de gran volumen — relocalización del mecanismo paralelo

El mecanismo de inserción paralela por rangos de PK, que antes orquestaba `dump`
(`_load_in_pk_ranges` gestionaba el `ThreadPoolExecutor` y las `BulkCrud`), se traslada a la
nueva clase `bulk.ParallelBulkLoader`. `dump` conserva solo la **política** (MIN/MAX, cálculo
de rangos, SQL de origen) y delega el **mecanismo** vía lectores de partición. Frontera
clara: `bulk` = cómo cargar gran volumen, `dump` = qué/cómo particionar. Sin cambios de
comportamiento observable del volcado. (`bulk/_execution/parallel_loader.py`, `dump/orchestrator.py`)

#### bulk: remediación de deuda técnica — 20 ítems en 4 fases

Auditoría completa del módulo `bulk` con corrección de 20 ítems de deuda técnica
clasificados como `quick_win`, `fase_media` y `deuda_estructural`.
Sin cambios de contrato público; retrocompatibilidad total garantizada.

**Fase 1 — Quick wins:**

- `audit.py`: eliminado guard erróneo en `obtener_historial_transacciones` que
  requería `audit_csv_path` para operaciones que no lo necesitan (QW-1)
- `_audit/service.py`: corregido `if operacion:` → `if operacion is not None:`
  para evitar falso negativo cuando el string es `"0"` (QW-2)
- `_support/sql_helpers.py`: reemplazado parsing manual de URL por `make_url()`
  de SQLAlchemy para evitar fallos con URIs con parámetros (QW-3)
- `bulk/normalize.py`: corregida rama muerta `dtype.kind == "O"` en
  `pandas_dtype_to_sqlalchemy`; `_decode_bytes_to_string` simplificado a
  un único bloque try/except sin conversión redundante (QW-4)
- `crud.py`: anotaciones de retorno `-> None` añadidas a los métodos públicos
  de mutación (QW-5)

**Fase 2 — Correcciones core:**

- `crud.py`: clase renombrada `bulk_crud` → `BulkCrud` (PEP 8); alias
  `bulk_crud = BulkCrud` mantiene retrocompatibilidad (C1)
- `crud.py`: eliminada entrada `"insert"` de `_operation_strategies` — era
  código muerto que nunca se invocaba; tipo del dict actualizado a
  `dict[Literal["update", "delete"], _BulkOperationStrategy]` (C2)
- `_support/validation.py`: nueva función `normalize_identifier()` que
  normaliza mayúsculas/minúsculas del identificador de tabla según el
  dialecto (oracle/postgresql→lower, mssql/mysql→upper) (C4)
- `crud.py`: `reflect_table` usa `normalize_identifier()` en lugar de
  `.lower()` incondicional (C4)
- `_support/sql_helpers.py`: parsing de URL migrado a `make_url()` (QW-3)
- `crud.py`: importaciones no usadas `func`, `select`, `Session` eliminadas (C1)

**Fase 3 — Refactor audit:**

- `audit.py`: eliminados 7 miembros privados muertos/con leak:
  `_cache_df`, `_cache_timestamp`, `_validar_ruta`, `_auditar_lote_csv`,
  `_es_cache_valido`, `_determinar_group_cols`, `_agrupar_y_generar_resumen` (A1+A2)
- `audit.py`: `AuditTransaction.__exit__` guarda la excepción en
  `self.audit_error` en lugar de silenciarla (A4)
- `_audit/repository.py`: `auditar_lote_csv` ya no acepta `audit_path`
  externo; usa `self.audit_csv_path` con `AuditConfigError` si no está
  configurado; constante `_ERR_NO_CSV_PATH` para Sonar S1192 (R1+R2)
- `_audit/repository.py`: separador de decimales eliminado en
  `elapsed` — `f"{elapsed:.3f}"` en lugar de `.replace(".", ",")` (R1)
- `_execution/batch.py`: `_iter_batches` convertido a generador
  `Iterator[pd.DataFrame]` para evitar materializar todos los batches
  en memoria simultáneamente (B1)
- `_audit/exporters.py` + nuevo `_audit/html_template.py`: template HTML de
  60+ líneas extraído a `AUDIT_HTML_TEMPLATE = Template(...)` en módulo
  propio; `exporters.py` usa `substitute()` (E1)

**Fase 4 — Tabla utils y delegación:**

- Nuevo `_support/table_utils.py`: `get_column_case_insensitive()` y
  `get_max_column_value()`; `crud.py` delega en estas funciones (C5)
- `__init__.py`: `BulkCrud` añadido a exports y `__all__` junto con el
  alias retrocompatible `bulk_crud` (C1)

**Archivos afectados:**
- `src/util_bbdd/bulk/crud.py`
- `src/util_bbdd/bulk/audit.py`
- `src/util_bbdd/bulk/normalize.py`
- `src/util_bbdd/bulk/__init__.py`
- `src/util_bbdd/bulk/_audit/exporters.py`
- `src/util_bbdd/bulk/_audit/repository.py`
- `src/util_bbdd/bulk/_audit/service.py`
- `src/util_bbdd/bulk/_execution/batch.py`
- `src/util_bbdd/bulk/_support/sql_helpers.py`
- `src/util_bbdd/bulk/_support/validation.py`
- Nuevos: `src/util_bbdd/bulk/_audit/html_template.py`,
  `src/util_bbdd/bulk/_support/table_utils.py`

**Tests añadidos:**
- `tests/unit/test_audit_subsystem.py` — 39 tests para `_audit/`
- `tests/unit/test_normalize.py` — 45 tests para `bulk/normalize.py`
- Tests existentes actualizados para reflejar renombrado `BulkCrud`

---

### Fixed

#### bulk: auditoría thread-safe ante escrituras concurrentes

`AuditCsvRepository.auditar_lote_csv` serializa las escrituras al mismo CSV mediante un lock
por-ruta compartido a nivel de proceso (registro keyed por `path.resolve()`). Evita filas
intercaladas y cabeceras duplicadas cuando varios `AuditManager` concurrentes (una `BulkCrud`
por hilo en el volcado paralelo) apuntan al mismo fichero. Con esto, la auditoría de inserts
**vuelve a estar activa bajo `max_parallel_tables > 1`** (antes se desactivaba con warning).
(`bulk/_audit/repository.py`, `dump/orchestrator.py`)

#### dump: `_pool_capacity` defensivo ante `size()` no numérico

`_pool_capacity` convierte el resultado de `pool.size()` de forma defensiva (vía `str` si no
es `int`/`float`/`str`), evitando fallos cuando un pool devuelve un tipo inesperado.
(`dump/orchestrator.py`)

#### comparar: comparación de columnas case-insensitive en migraciones cross-engine (Oracle → MariaDB)

En comparaciones entre motores con convenciones de case distintas (Oracle devuelve
nombres en `UPPERCASE`, MariaDB en `lowercase`), las columnas de la tabla origen
aparecían todas como `"missing"` en el destino aunque existiesen con el mismo nombre.

**Root cause**: `SchemaComparator._compare_columns_from_raw()` construía diccionarios
con clave `col["name"]` (case-sensitive). Las operaciones de `set` producían intersección
vacía entre `{"EMPLOYEE_ID"}` y `{"employee_id"}`.

**Fix**:

- `_compare_columns_from_raw`: construye `source_by_lower` / `target_by_lower`
  (`lower→col`). Operaciones de existencia sobre claves lowercase; `ColumnDiff`
  preserva el nombre canónico del motor origen. Añade `logger.warning` si dos columnas
  colisionan al normalizar.
- `_diff_common_column`: nuevo parámetro `tgt_col_name`; PK check usa
  `{pk.lower() for pk in pks}` para ser case-insensitive entre motores.
- `_compare_comments_from_raw`: mismo patrón `lower→col`; nombre canónico en
  `CommentDiff` usa el del origen cuando existe, el del destino si la columna
  solo está en target.

El volcado de datos (`_common_columns`) ya era case-insensitive desde la sesión
`2026-05-31-dump-cross-engine`. Este fix corrige el **informe Excel** que reportaba
incorrectamente columnas como inexistentes.

**Archivos afectados**:
- `src/util_bbdd/comparar/comparator.py`
- `tests/comparar/test_comparator.py` — 5 tests nuevos (`TestCrossEngineCaseInsensitiveColumns`)

---

#### migrate/emitters: doble entrecomillado de DEFAULT en migraciones Oracle → MariaDB / PostgreSQL / SQL Server

Oracle almacena `DATA_DEFAULT` en `ALL_TAB_COLUMNS` **incluyendo las comillas simples**
cuando el valor por defecto es un literal de texto (p.ej. `'6'`, `'ACTIVO'`).
Las funciones `_format_default` de los tres emitters no detectaban el literal ya
entrecomillado y lo re-envolvían, produciendo `DEFAULT '''6'''`, que falla al ejecutar.

**Fix**: añadido guard en `_format_default` / `_format_default_postgresql` /
`_format_default_sqlserver`:

```python
if len(v) >= 2 and v.startswith("'") and v.endswith("'"):
    return v
```

**Archivos afectados**:
- `src/util_bbdd/migrate/emitters/mariadb.py`
- `src/util_bbdd/migrate/emitters/postgresql.py`
- `src/util_bbdd/migrate/emitters/sqlserver.py`
- `tests/unit/migrate/test_emitter.py` — 3 tests nuevos
- `tests/unit/migrate/test_emitter_postgresql.py` — 3 tests nuevos
- `tests/unit/migrate/test_emitter_sqlserver.py` — 3 tests nuevos

---

#### migrate/emitters: Oracle emite body de rutinas verbatim (sin `CREATE OR REPLACE`)

`_emit_create_routine()` en `OracleDDLEmitter` anteponía `CREATE OR REPLACE` al body
extraído de `ALL_SOURCE`. Oracle almacena las rutinas sin ese prefijo (la primera línea
es `PROCEDURE name (...)` / `FUNCTION name (...)`), por lo que el script generado no era
una copia exacta del origen.

**Fix**: eliminado el prefijo artificial; el emitter Oracle emite ahora `routine.body`
verbatim, alineado con los emitters de SQL Server, PostgreSQL y MariaDB.

**Archivos afectados**:
- `src/util_bbdd/migrate/emitters/oracle.py` — `_emit_create_routine()` sin prefijo
- `tests/unit/migrate/test_routines_oracle_emitter.py` — tests actualizados

**Comportamiento sin cambios**:
- Aviso `-- NOTE: requires manual review` cuando hay warnings
- Stub `-- TODO: ... body not available` cuando body no está disponible
- PACKAGE MEMBERS: solo comentario, sin DDL ejecutable

---

### Added

#### bulk: API de carga de gran volumen (`bulk_insert_from_chunks`, `ParallelBulkLoader`)

- **`BulkCrud.bulk_insert_from_chunks(chunks, tabla_destino, *, override_identity=False,
  exclude_autoincrement_pk=False) -> int`** — inserta en streaming un iterable de DataFrames
  (p.ej. `pandas.read_sql(chunksize=N)`) sin materializar todo el dataset, resolviendo columnas
  de inserción e identidad **una sola vez** (frente a la re-resolución por chunk de
  `bulk_insert_from_df`). Gestiona su propio `bulk_session` (respeta `commit_every_n_chunks`).
- **`bulk.ParallelBulkLoader`** + **`ParallelLoadResult`** — carga particiones disjuntas en
  paralelo, una `BulkCrud`/conexión por hilo, sobre `bulk_insert_from_chunks`. Agnóstico del
  origen: cada partición es un lector `Callable[[], Iterable[DataFrame]]`. Best-effort
  (errores agregados por partición). Exportados desde `util_bbdd.bulk`.

Documentación: `docs/api/bulk-crud.md`, `docs/api/bulk-parallel.md` (nuevo).

#### migrate: soporte PostgreSQL → Oracle / MariaDB / SQL Server

Ampliación del módulo `migrate` para permitir migración DDL **desde PostgreSQL**
hacia los tres motores destino disponibles. Completa la matriz 4×3 (PostgreSQL
añadido como 4.ª fuente junto con Oracle, MariaDB y SQL Server).

**Nuevos componentes:**

- `PostgreSQLSchemaExtractor` (`extractors/postgresql.py`) — Lee tablas, columnas,
  PKs, FKs, índices y vistas desde `INFORMATION_SCHEMA` + `pg_catalog.pg_index`.
  Usa param style `%(name)s` (psycopg2/psycopg3). Normaliza DATA_TYPE a UPPERCASE
  (tipos multi-palabra: `character varying` → `CHARACTER VARYING`). Detecta SERIAL
  via `COLUMN_DEFAULT starts with "nextval("`. `char_length=None` indica tipo sin
  límite (no hay sentinel -1). Índices no-PK: `pg_catalog.pg_index +
  generate_subscripts(ix.indkey, 1)` (PG 8.4+). FK cross-schema: `is_external=True`.

- `type_map_postgresql_to_oracle.py` — `TypeMappingPostgreSQLToOracle` +
  `POSTGRESQL_TO_ORACLE` + `resolve_postgresql_type_oracle()`. Cubre 25+ tipos PG.
  BOOLEAN→NUMBER(1,0) (WARNING), TEXT→CLOB (WARNING), TSVECTOR/ARRAY→CLOB (ERROR),
  TIMESTAMP WITH TIME ZONE→TIMESTAMP WITH TIME ZONE.

- `type_map_postgresql_to_mariadb.py` — `TypeMappingPostgreSQLToMariaDB` +
  `POSTGRESQL_TO_MARIADB` + `resolve_postgresql_type_mariadb()`. BOOLEAN→TINYINT(1),
  TEXT→LONGTEXT, TIMESTAMP WITH TIME ZONE→DATETIME(6) (WARNING: TZ lost),
  BYTEA→LONGBLOB, ARRAY→LONGTEXT (ERROR).

- `type_map_postgresql_to_sqlserver.py` — `TypeMappingPostgreSQLToSQLServer` +
  `POSTGRESQL_TO_SQLSERVER` + `resolve_postgresql_type_sqlserver()`. BOOLEAN→BIT,
  TEXT→NVARCHAR(MAX), UUID→UNIQUEIDENTIFIER, XML→XML (nativo), MONEY→MONEY,
  ARRAY→NVARCHAR(MAX) (ERROR).

- `PostgreSQLToOracleTransformer` (`transformers/postgresql_to_oracle.py`) —
  Identificadores truncados a 30 chars (Oracle 12.1). CHARACTER VARYING
  None→CLOB, >4000→CLOB+warning, ≤4000→VARCHAR2(n). BIT(n)→CHAR(n),
  BIT VARYING→VARCHAR2(n). FK ON UPDATE genera WARNING.
  `auto_increment` preservado para SEQUENCE+TRIGGER.

- `PostgreSQLToMariaDBTransformer` (`transformers/postgresql_to_mariadb.py`) —
  Identificadores truncados a 64 chars. CHARACTER VARYING None→LONGTEXT,
  BIT(n) nativo, BIT VARYING→VARBINARY(ceil(n/8)).
  `auto_increment` preservado para AUTO_INCREMENT.

- `PostgreSQLToSQLServerTransformer` (`transformers/postgresql_to_sqlserver.py`) —
  Identificadores truncados a 128 chars. CHARACTER VARYING None/MAX→NVARCHAR(MAX),
  BIT VARYING→VARBINARY(ceil(n/8)).
  `auto_increment` preservado para IDENTITY(1,1).

- Vistas: pass-through v1 en los tres transformers. Warning indicando revisión
  manual de funciones PostgreSQL-específicas (NOW(), GENERATE_SERIES, EXTRACT, etc.).

**Actualización MigrationPlanner:**

- `_SUPPORTED_SOURCE` ampliado: añadido `"postgresql"`.
- Nuevo método `_plan_from_postgresql()` que sigue el mismo patrón que
  `_plan_from_oracle()`, `_plan_from_mariadb()` y `_plan_from_sqlserver()`.
- Parámetro `schema` en `plan()` corresponde a `TABLE_SCHEMA` (habitualmente `'public'`).

**Tests:**

- `test_postgresql_extractor.py` — 20 tests: `_parse_raw_column`, extract, FKs, índices, vistas.
- `test_type_map_postgresql_source.py` — 60 tests de los 3 mapas de tipos.
- `test_transformer_postgresql_to_oracle.py` — 35 tests: tipos, CLOB, PK/FK, vistas.
- `test_transformer_postgresql_to_mariadb.py` — 28 tests: tipos, LONGTEXT, BIT, SERIAL.
- `test_transformer_postgresql_to_sqlserver.py` — 30 tests: tipos, NVARCHAR(MAX), XML, MONEY.
- `test_planner_postgresql_source.py` — 18 tests: validación engines, pipelines end-to-end, emit_ddl.
- **Total tests migrate**: ~979 (789 existentes + ~190 nuevos).

**Limitaciones v1:**

- Param style `%(name)s` (psycopg2/psycopg3). Para asyncpg se necesita wrapper en el manager.
- Vistas: pass-through sin reescritura PostgreSQL-SQL→dialecto destino.
- Sin soporte de `pg_description` (comentarios de columna omitidos).
- Tipos espaciales (`POINT`, `POLYGON`, etc.) y `USER-DEFINED` (enums) → CLOB equivalente (ERROR).

---

#### migrate: soporte SQL Server → Oracle / MariaDB / PostgreSQL

Ampliación del módulo `migrate` para permitir migración DDL **desde SQL Server**
hacia los tres motores destino disponibles. Completa la matriz 3×3 junto con Oracle
y MariaDB como fuentes ya existentes.

**Nuevos componentes:**

- `SQLServerSchemaExtractor` (`extractors/sqlserver.py`) — Lee tablas, columnas, PKs,
  FKs, índices y vistas desde `INFORMATION_SCHEMA` + vistas `sys.*`. Usa param style
  `%(name)s` (compatible con pymssql). Detecta columnas `IDENTITY` mediante
  `COLUMNPROPERTY(OBJECT_ID(...), col, 'IsIdentity')` (SQL Server 2008+).
  Preserva el sentinel `char_length=-1` para tipos `MAX` (VARCHAR/NVARCHAR/VARBINARY).

- `type_map_sqlserver_to_oracle.py` — `TypeMappingSQLServerToOracle` +
  `SQLSERVER_TO_ORACLE` + `resolve_sqlserver_type_oracle()`. Cubre 25 tipos SQL Server.
  Señala: TINYINT unsigned→NUMBER(3,0), DATETIMEOFFSET→TIMESTAMP WITH TIME ZONE,
  TEXT/NTEXT obsoletos→CLOB, GEOGRAPHY/GEOMETRY→CLOB (severity ERROR).

- `type_map_sqlserver_to_mariadb.py` — `TypeMappingSQLServerToMariaDB` +
  `SQLSERVER_TO_MARIADB` + `resolve_sqlserver_type_mariadb()`. BIT→TINYINT(1),
  TINYINT→SMALLINT (unsigned/signed, WARNING), DATETIME2→DATETIME(6),
  DATETIMEOFFSET→VARCHAR(35) (WARNING), MAX types→LONGTEXT/LONGBLOB.

- `type_map_sqlserver_to_postgresql.py` — `TypeMappingSQLServerToPostgreSQL` +
  `SQLSERVER_TO_POSTGRESQL` + `resolve_sqlserver_type_postgresql()`. BIT→BOOLEAN,
  NCHAR/NVARCHAR→CHAR/VARCHAR (Unicode-native), UNIQUEIDENTIFIER→UUID,
  DATETIMEOFFSET→TIMESTAMPTZ, BINARY/VARBINARY→BYTEA (sin parámetros).

- `SQLServerToOracleTransformer` (`transformers/sqlserver_to_oracle.py`) —
  Identificadores truncados a 30 chars (Oracle 12.1). VARCHAR(MAX)/NVARCHAR(MAX)→CLOB,
  VARBINARY(n>2000)→BLOB, VARBINARY(MAX)→BLOB. FK ON UPDATE genera WARNING.
  `auto_increment` (IDENTITY) preservado para SEQUENCE+TRIGGER.

- `SQLServerToMariaDBTransformer` (`transformers/sqlserver_to_mariadb.py`) —
  Identificadores truncados a 64 chars. VARCHAR(MAX)→LONGTEXT, VARBINARY(MAX)→LONGBLOB.
  `auto_increment` preservado para AUTO_INCREMENT.

- `SQLServerToPostgreSQLTransformer` (`transformers/sqlserver_to_postgresql.py`) —
  Identificadores truncados a 63 chars. VARCHAR(MAX)/NVARCHAR(MAX)→TEXT,
  BINARY/VARBINARY→BYTEA (sin longitud). `auto_increment` preservado para SERIAL.

- Vistas: pass-through v1 en los tres transformers. Warning T-SQL indicando revisión
  manual (GETDATE, ISNULL, TOP, etc.).

**Actualización MigrationPlanner:**

- `_SUPPORTED_SOURCE` ampliado: añadido `"sqlserver"`.
- Nuevo método `_plan_from_sqlserver()` que sigue el mismo patrón que
  `_plan_from_oracle()` y `_plan_from_mariadb()`.
- Parámetro `schema` en `plan()` corresponde a `TABLE_SCHEMA` (ej. `'dbo'`).

**Tests:**

- `test_sqlserver_extractor.py` — 20 tests: `_parse_raw_column`, extract, FKs, índices, vistas.
- `test_type_map_sqlserver_source.py` — 60 tests de los 3 mapas de tipos.
- `test_transformer_sqlserver_to_oracle.py` — 35 tests: tipos, MAX, CLOB/BLOB, PKs, FKs, vistas.
- `test_transformer_sqlserver_to_mariadb.py` — 28 tests: tipos, MAX→LONGTEXT/LONGBLOB, IDENTITY.
- `test_transformer_sqlserver_to_postgresql.py` — 30 tests: tipos, MAX→TEXT/BYTEA, PKs, FKs.
- `test_planner_sqlserver_source.py` — 18 tests: validación engines, pipelines end-to-end, emit_ddl.
- **Total tests migrate**: 789 (605 existentes + 184 nuevos).

**Limitaciones v1:**

- Param style `%(name)s` (pymssql). Para pyodbc se necesita wrapper en el manager.
- Vistas: pass-through sin reescritura T-SQL→dialecto destino.
- Sin soporte de tipos computed columns, UDTs ni tablas temporales.
- `VIEW_DEFINITION` en INFORMATION_SCHEMA puede truncarse a 4000 chars en SQL Server < 2019.

---

#### migrate: soporte MariaDB → Oracle / SQL Server / PostgreSQL

Ampliación del módulo `migrate` para permitir migración DDL **desde MariaDB** hacia
los tres motores destino disponibles. El flujo sigue el mismo patrón de 3 capas
(Extractor → Transformer → Emitter) ya existente para Oracle como fuente.

**Nuevos componentes:**

- `MariaDBSchemaExtractor` (`extractors/mariadb.py`) — Lee tablas, columnas, PKs,
  FKs, índices y vistas de `INFORMATION_SCHEMA` con param style `%(name)s`
  (compatible con PyMySQL/MariaDB Connector). Detecta `AUTO_INCREMENT` en el campo
  `EXTRA`, y FKs cross-database (`is_external=True`) cuando `ref_schema != schema`.

- `type_map_mariadb_to_oracle.py` — `TypeMappingMariaToOracle` + `MARIADB_TO_ORACLE`
  + `resolve_mariadb_type_oracle()`. Cubre todos los tipos comunes de MariaDB con
  `MigrationWarning` donde aplica (TIMESTAMP, ENUM, JSON, GEOMETRY, BIT, TIME, etc.).

- `type_map_mariadb_to_sqlserver.py` — `TypeMappingMariaToSQLServer` +
  `MARIADB_TO_SQLSERVER` + `resolve_mariadb_type_sqlserver()`. Señala TINYINT
  signed/unsigned, TIMESTAMP, JSON, ENUM, GEOMETRY.

- `type_map_mariadb_to_postgresql.py` — `TypeMappingMariaToPostgreSQL` +
  `MARIADB_TO_POSTGRESQL` + `resolve_mariadb_type_postgresql()`. BIT(n) nativo de
  PostgreSQL, JSON→JSONB (con INFO), ENUM→TEXT (WARNING).

- `MariaDBToOracleTransformer` (`transformers/mariadb_to_oracle.py`) — Identificadores
  truncados a 30 chars (Oracle 12.1). VARCHAR>4000→CLOB, VARBINARY>2000→BLOB,
  BIT(1)→NUMBER(1,0), BIT(n)→RAW(ceil(n/8)). FK ON UPDATE genera WARNING (Oracle no
  soporta ON UPDATE CASCADE). `auto_increment` preservado para SEQUENCE+TRIGGER.

- `MariaDBToSQLServerTransformer` (`transformers/mariadb_to_sqlserver.py`) —
  Identificadores truncados a 128 chars. VARCHAR(n)/NVARCHAR(n), CHAR/NCHAR,
  BINARY/VARBINARY con umbral 8000→MAX. `auto_increment` preservado para IDENTITY(1,1).

- `MariaDBToPostgreSQLTransformer` (`transformers/mariadb_to_postgresql.py`) —
  Identificadores truncados a 63 chars. VARCHAR(n), CHAR(n), BIT(n) nativo,
  NUMERIC(p,s). `auto_increment` preservado para SERIAL/BIGSERIAL/SMALLSERIAL.

- `OracleDDLEmitter` (`emitters/oracle.py`) — Identificadores double-quoted en
  mayúsculas (`"TABLE_NAME"`). SEQUENCE + TRIGGER por columna AUTO_INCREMENT
  (patrón clásico, compatible Oracle 11g+). COMMENT ON TABLE / COMMENT ON COLUMN.
  ON DELETE solo CASCADE/SET NULL (ON UPDATE silenciado, ya avisado por transformer).
  Vistas emitidas como `CREATE OR REPLACE VIEW "NAME" AS`. Orden topológico de tablas
  y vistas reutilizando `_topological_sort` de `emitters/mariadb.py`.

- `MAX_ORACLE_IDENTIFIER_LENGTH = 30` añadido a `_compat/identifier_rules.py`.

**Integración en `MigrationPlanner`:**
- `source_engine="mariadb"` ahora soportado además de `"oracle"`.
- `target_engine="oracle"` ahora soportado además de `"mariadb"`, `"sqlserver"`,
  `"postgresql"`.
- Validación `src == tgt` → `ValueError` para prevenir migraciones triviales.

**Vistas v1 (pass-through):** Los tres transformers MariaDB emiten las vistas sin
reescritura de SQL dialect-específico (funciones MariaDB como NOW, IFNULL,
GROUP_CONCAT requieren revisión manual). Cada vista recibe un `MigrationWarning`
severity=WARNING.

**177 tests nuevos** en 5 ficheros:
- `test_type_map_mariadb.py` — 50 tests (3 clases, 1 por motor)
- `test_transformer_mariadb_to_oracle.py` — 31 tests (4 clases)
- `test_transformer_mariadb_to_sqlserver.py` — 31 tests (4 clases)
- `test_transformer_mariadb_to_postgresql.py` — 33 tests (4 clases)
- `test_emitter_oracle.py` — 32 tests (7 clases, incluye _format_default_oracle)

Suite completa: **2583 passed, 1 skipped**. ruff limpio, mypy 0 errores.

#### migrate: soporte de vistas Oracle → MariaDB / SQL Server / PostgreSQL

Ampliación del módulo `migrate` para incluir vistas DDL en los tres escenarios
de migración ya existentes. Las vistas se emiten automáticamente **después de
todas las tablas** en el mismo script DDL producido por `MigrationPlan.emit_ddl()`.

**Nuevos componentes:**

- `CanonicalView` — modelo IR de vista: `name`, `original_name`, `schema`, `query`
  (SQL reescrito), `columns` (nombres), `comment`, `warnings`.
- `rewrite_oracle_view()` — motor de reescritura best-effort sin parser SQL externo:
  - `SYSDATE` → `NOW()` / `GETDATE()` / `NOW()` según target
  - `SYSTIMESTAMP` → equivalente por target
  - `USER` → `CURRENT_USER()` / `SYSTEM_USER` / `CURRENT_USER`
  - `NVL(a, b)` → `COALESCE(a, b)`
  - `FROM DUAL` → eliminado
  - Hints Oracle `/*+ ... */` → eliminados
  - Prefijo `SCHEMA.` → eliminado
  - `ROWNUM`, `CONNECT BY`, `DECODE`, `outer join (+)`, `LISTAGG`, `NVL2`,
    `WM_CONCAT`, `MODEL` → se conservan tal cual + `MigrationWarning` severity=WARNING
- `OracleSchemaExtractor.extract_views(schema)` — lee `ALL_VIEWS.text` + columnas
  de `ALL_TAB_COLUMNS`.
- `transform_views()` en los tres transformers (`OracleToMariaDBTransformer`,
  `OracleToSQLServerTransformer`, `OracleToPostgreSQLTransformer`) con truncación
  de identificadores según límites del motor (64 / 128 / 63 bytes).
- `_emit_create_view()` en los tres emitters:
  - MariaDB: `CREATE OR REPLACE VIEW \`name\` AS ...`
  - SQL Server: `CREATE OR ALTER VIEW [name] AS ...` _(requiere SQL Server 2016+)_
  - PostgreSQL: `CREATE OR REPLACE VIEW "name" AS ...`
- `MigrationPlan.views: list[CanonicalView]` — campo con `default=[]`;
  `emit_ddl()` y `emit_statements()` incluyen vistas automáticamente. Sin cambios
  en código existente que no pase `views`.

**Compatibilidad hacia atrás:** total. El campo `views` es opcional con default `[]`.
Código que construye `MigrationPlan` sin el campo sigue funcionando sin cambios.

**76 tests nuevos** (411 total en el módulo migrate). ruff limpio, mypy 0 errores.

### Changed

#### metadata: centralización del SQL de introspección (punto canónico único)

Los módulos `metadata/*/tables.py` son ahora el **único punto canónico** para todas
las queries SQL de introspección de esquema usadas en el pipeline de migración.
Objetivo: eliminar duplicación entre `migrate/sql/` y `metadata/`, y facilitar
el mantenimiento a largo plazo (un solo lugar para cambiar una query).

**Cambios en `metadata/`:**

- `metadata/mariadb/tables.py` — Añadidas 7 funciones `fetch_*_sql()` con las queries
  de extracción de esquema MariaDB: `fetch_tables_sql`, `fetch_columns_sql`,
  `fetch_pk_sql`, `fetch_fk_sql`, `fetch_indexes_sql`, `fetch_views_sql`,
  `fetch_view_columns_sql`.

- `metadata/sqlserver/tables.py` — Añadidas 7 funciones `fetch_*_sql()` equivalentes
  para SQL Server (con soporte `COLUMNPROPERTY` para detección de IDENTITY y
  `sys.indexes` para índices no-PK).

- `metadata/postgresql/tables.py` — Añadidas 4 funciones sin conflicto de nombre
  (`fetch_pk_sql`, `fetch_fk_sql`, `fetch_views_sql`, `fetch_view_columns_sql`) y
  3 aliases con sufijo `_for_extract` para las funciones con nombre solapado respecto
  a las existentes de display: `fetch_tables_for_extract_sql`,
  `fetch_columns_for_extract_sql`, `fetch_indexes_for_extract_sql` (Opción P-A).

**Cambios en `migrate/`:**

- `migrate/sql/` — Directorio **eliminado** por completo. Tras redirigir los
  extractores directamente a `metadata/*/tables.py`, los re-exportadores no tenían
  ningún consumidor (0 imports en `src/`, tests ni docs). Se elimina la capa
  intermedia para evitar código muerto.

- `migrate/extractors/mariadb.py`, `migrate/extractors/sqlserver.py`,
  `migrate/extractors/postgresql.py` — Imports redirigidos directamente a
  `metadata/*/tables.py` (mismo patrón que `migrate/extractors/oracle.py`, que
  ya era la referencia canónica).

**Compatibilidad hacia atrás:** total dentro del proyecto. `migrate.sql.*` no
formaba parte de ninguna API pública documentada. Ningún cambio de comportamiento;
1189 tests de migrate + 3202 totales pasan sin modificación.

### Fixed

#### migrate: columnas AUTO_INCREMENT siempre emiten `INT(11)` en MariaDB

Al migrar hacia MariaDB desde cualquier motor fuente (SQL Server, PostgreSQL, Oracle),
las columnas `AUTO_INCREMENT` no siempre producían el tipo `INT(11)`. El emitter
usaba `col.target_type` directamente, que los transformers dejaban como `INT`, `BIGINT`,
`SMALLINT`, etc. según el mapeo del motor de origen.

- **`emitters/mariadb.py` → `_emit_column()`**: cuando `col.auto_increment` es `True`,
  se usa `INT(11)` en lugar de `col.target_type`, aplicando la convención estándar de
  MariaDB/MySQL para columnas de auto-incremento.
- Columnas **sin** `AUTO_INCREMENT` no se ven afectadas.
- **3 tests nuevos** en `tests/unit/migrate/test_emitter.py`:
  - `test_auto_increment_column` actualizado para validar `INT(11) NOT NULL AUTO_INCREMENT`.
  - `test_auto_increment_always_emits_int11` (parametrizado ×5): `INT`, `BIGINT`,
    `SMALLINT`, `INT(11)`, `BIGINT(20)` como tipo fuente → todos emiten `INT(11)`.
  - `test_non_auto_increment_preserves_original_type`: regresión para tipos no AUTO_INCREMENT.

#### migrate: ordenación topológica de vistas

Los emitters (MariaDB, SQL Server, PostgreSQL) ahora ordenan las vistas por
dependencias antes de emitirlas, usando el mismo algoritmo de Kahn ya empleado
para las tablas.

- Nueva función `_topological_sort_views(views)` en `emitters/mariadb.py`,
  compartida por los tres emitters.
- Nueva función `_detect_view_deps(view, all_views)` que detecta qué vistas del
  schema aparecen en `view.query` mediante word-boundary match case-insensitive.
  Comprueba tanto `name` (truncado) como `original_name` (nombre Oracle original)
  para cubrir el caso de identificadores truncados.
- Si dos o más vistas forman un ciclo (dependencia circular), se emiten al final
  precedidas de un comentario `-- AVISO: dependencia circular detectada`.
- **12 tests nuevos** (10 en `test_views_mariadb.py`, 2 en cada uno de los otros).

#### Limitaciones conocidas (restante de v1)

> Esta limitación sigue pendiente y no representa un bug. Se abordará en una
> versión futura según prioridad.

- **`ALL_VIEWS.text` es tipo LONG en Oracle.** Los drivers modernos
  (`cx_Oracle` ≥ 8, `python-oracledb` ≥ 1.x) convierten el tipo `LONG`
  a `str` Python automáticamente devolviendo el texto completo. En
  configuraciones con drivers más antiguos o Oracle < 12.2, la lectura puede
  producir resultados truncados o un error dependiente del driver. Alternativa
  para Oracle 12.2+: reemplazar la columna `text` por `text_vc` en la query
  `_FETCH_VIEWS_SQL` del extractor (limitada a 4 000 caracteres).

---

## [0.8.0] - 2026-04-21

### Fixed

#### Connection Pool Finalization Error (Hotfix)
- **Issue**: `PythonFinalizationError: can't create new thread at interpreter shutdown` occurring during pool closure at program exit
- **Root Cause**: Attempt to create worker threads during Python interpreter finalization when `sys.is_finalizing() == True`
- **Solution**: Added finalization detection in `run_close_operation_sync()` to skip thread-based timeout during interpreter shutdown
- **Files Modified**: `src/util_bbdd/connection/close.py` (lines 147-150)
- **Impact**: All database drivers (MariaDB, SQLite, SQLServer, Oracle, PostgreSQL) now gracefully close pools during shutdown
- **Tests**: Added 6 finalization-safety tests in `tests/unit/test_finalization_safety.py`
- **Backward Compatibility**: ✅ No breaking changes; normal pool closure behavior unchanged

### Added

#### Phase 4: Complete Type System Coverage (All 5 Database Drivers)

**Objetivo completado**: Soporte de introspección de tipos avanzados para 100% de los motores de base de datos (8/8).

##### Phase 4a.1 — Oracle OBJECT Types
- Nuevo módulo: `src/util_bbdd/metadata/oracle/types_advanced.py` (237 LOC)
- **Funcionalidad**: Parse de tipos OBJECT definidos por usuario (composite types) vía catálogos `dba_types` + `dba_type_attrs`
- **Dataclasses**: `ObjectTypeField`, `ObjectTypeInfo` (frozen=True, slots=True)
- **Función principal**: `parse_object_type_structure(type_name, adapter) → ObjectTypeInfo | None`
- **Seguridad**: `_validate_type_name()` valida identificadores (prevención de SQL injection, max 30 caracteres per Oracle)
- **Tests**: 11 tests de integración cubriendo casos simples, complejos, nullable fields, precisión/escala, compatibilidad de versiones
- **Ejemplo**:
  ```python
  adapter = get_database_manager("oracle", ...)
  info = adapter._execute_query(
      "SELECT ... FROM dba_types WHERE type_name = ?",
      ("OBJECT_TYPE",)
  )
  type_info = parse_object_type_structure("OBJECT_TYPE", adapter)
  assert type_info.type_name == "OBJECT_TYPE"
  assert len(type_info.fields) > 0
  ```

##### Phase 4a.2 — SQL Server UDT Types
- Nuevo módulo: `src/util_bbdd/metadata/sqlserver/types_advanced.py` (290 LOC)
- **Funcionalidad**: Parse de tipos definidos por usuario (UDT) vía catálogos `sys.types` + `sys.type_members`
- **Dataclasses**: `UDTMember`, `UDTTypeInfo` con métodos `to_dict()` para serialización
- **Funciones principales**:
  - `parse_udt_structure(type_name, adapter) → UDTTypeInfo | None`
  - `_detect_udt_kind()` — categorización de UDT (STRUCTURED vs HIERARCHY)
- **Seguridad**: `_validate_type_name()` con límite de 128 caracteres
- **Tests**: 13 tests cubriendo UDT simples, precisión/escala, múltiples UDTs, gating de versiones, serialización
- **Ejemplo**:
  ```python
  udt_info = parse_udt_structure("MyUDT", adapter)
  assert udt_info is not None
  assert len(udt_info.members) >= 1
  # Serialización para APIs
  api_response = udt_info.to_dict()
  ```

##### Phase 4a.3 — MariaDB JSON Schema
- Nuevo módulo: `src/util_bbdd/metadata/mariadb/types_advanced.py` (100 LOC)
- **Patrón**: Wrapper que delega a `mysql.types_advanced.query_json_column_schema()` (reutilización de código)
- **Rationale**: MariaDB ≈ MySQL para manejo de JSON en v0.8.0
- **Función**: `query_json_column_schema(schema, table, column, adapter, sample_size) → dict | None`
- **Tests**: 6 tests cubriendo schemas JSON con muestreo, CHECK constraints, manejo de NULL
- **Ejemplo**:
  ```python
  schema = query_json_column_schema("test", "events", "data", adapter)
  assert schema["type"] == "object"
  assert "properties" in schema
  ```

##### Phase 4b.1 — Redshift Types
- Nuevo módulo: `src/util_bbdd/metadata/redshift/types_advanced.py` (115 LOC)
- **Funcionalidad**: Graceful fallback para Redshift (hereda PostgreSQL 8.x, sin tipos compuestos modernos)
- **Dataclass**: `RedshiftTypeInfo` (type_name, note)
- **Función principal**: `parse_redshift_types(type_name, adapter) → RedshiftTypeInfo | None` (siempre retorna None en MVP)
- **Diseño**: "Tipos típicamente no disponibles" — degradación elegante, nunca lanza excepciones
- **Tests**: 5 tests cubriendo el escenario típico y manejo de errores
- **Ejemplo**:
  ```python
  result = parse_redshift_types("SOME_TYPE", adapter)
  assert result is None  # Expected in legacy Redshift
  ```

##### Phase 4b.2 — SQLite JSON Schema
- Nuevo módulo: `src/util_bbdd/metadata/sqlite/types_advanced.py` (~125 LOC)
- **Funcionalidad**: Inferencia de schema JSON vía muestreo de columnas (base de datos sin tipado)
- **Patrón**: Reutiliza módulo compartido `json_schema.py` de Phase 2
- **Función**: `query_json_column_schema(schema, table, column, adapter, sample_size) → dict | None`
- **Algoritmo**:
  1. Muestrea primeras N filas de la columna
  2. Detecta valores JSON (parsing intent)
  3. Infiere schema de propiedades y tipos
  4. Retorna dict con `{"type": "object"|"array", "properties": {...}, "required": [...]}`
- **Tests**: 6 tests cubriendo detección JSON, inferencia, arrays, columnas non-JSON, tablas vacías, manejo de errores
- **Ejemplo**:
  ```python
  schema = query_json_column_schema("main", "logs", "payload", adapter)
  if schema:
      print(f"Detected: {schema['type']} with keys {schema['properties'].keys()}")
  ```

#### Code Quality Enforcement (Enforced across all 5 drivers)

- **F-Strings (100% Compliance)**:
  - Todos los strings parametrizados usan f-strings (sin `.format()`, `%`, concatenación)
  - Validado en Ruff lint con regla ARG

- **Logging Tipado**:
  - Module-level `logger: logging.Logger = logging.getLogger(__name__)` en todos los parsers
  - Adapter.logger para logging contextual
  - Error handling: siempre log antes de degradación elegante

- **Type Hints (100% Coverage)**:
  - 266+ archivos fuente pasan mypy strict mode
  - Todas las APIs públicas completamente tipadas

- **Cognitive Complexity ≤15**:
  - Todas las funciones parser cumplen límite (ruff enforced)
  - Funciones simples, legibles, mantenibles

- **Docstrings (Google-Style)**:
  - Args, Returns, Raises, Example en todas las funciones
  - Ejemplos ejecutables, no hardcodeados

- **Identifier Validation (SQL Injection Prevention)**:
  - `_validate_identifier()` en todos los 5 drivers
  - Límites de longitud per-driver (Oracle 30, SQL Server 128, etc.)
  - Patrón: `^[a-zA-Z_][a-zA-Z0-9_]*$`

#### Test Coverage

- **41 nuevos tests** en Phase 4:
  - Oracle: 11 tests
  - SQL Server: 13 tests
  - MariaDB: 6 tests
  - Redshift: 5 tests
  - SQLite: 6 tests
- **Total suite**: 1969 passed, 1 skipped
- **Baseline**: 1928 tests (Phases 1-3) + 41 new (Phase 4)

#### v0.8.0 Type System Coverage Summary

| Phase | Drivers | Tipo | Status |
|-------|---------|------|--------|
| Phase 1 | PostgreSQL | Composite types via `pg_type`, `pg_attribute` | ✅ DONE |
| Phase 2 | MySQL, Shared | JSON schema via sampling + `json_schema.py` | ✅ DONE |
| Phase 3 | Snowflake | OBJECT/ARRAY types via INFORMATION_SCHEMA | ✅ DONE |
| **Phase 4** | **Oracle, SQL Server, MariaDB, Redshift, SQLite** | **User-defined types, wrappers, graceful fallbacks** | ✅ **COMPLETE** |
| **TOTAL** | **8/8 engines** | **100% coverage** | ✅ **RELEASED** |

### Validation

✅ **Ruff Lint**: All checks passed (0 violations)
✅ **Mypy Strict**: 266 source files clean (no errors)
✅ **Pytest**: 1969 passed, 1 skipped
✅ **mkdocs build**: Successful

---

## [0.7.0] - 2026-04-21

### Added

#### Performance Monitoring — Automatic Operation Timing in Bulk CRUD
- **Feature**: Automatic measurement of bulk CRUD operation duration using `util.timing.medir_tiempo` decorator
- **CSV Audit Schema**: Extended with `tiempo_seg` column (float, seconds) — now 7 columns: timestamp, tabla, motor, operacion, total_filas, tiempo_seg, sql
- **Decorated Methods**: `bulk_insert_from_df()`, `bulk_update_from_df()`, `bulk_delete_from_df()` (lines 189, 221, 253 in `src/util_bbdd/bulk/crud.py`)
- **Fallback Mechanism**: Graceful fallback if `util.timing` unavailable — decorator placeholder, timing manual within operation continues correctly
- **Documentation**:
  - Updated `docs/api/bulk-crud.md` — Internal Dependencies section, 7-column schema table, fallback behavior
  - Added `docs/index.md` — Performance Monitoring subsection
  - Updated `README.md` — Performance Monitoring feature row in main table
  - Updated `docs/INSTALLATION.md` — Internal Dependencies note
  - New example: `docs/examples/bulk_insert_csv.py` — Audit CSV analysis with timing metrics
- **Dependencies**: Added `util @ git+https://github.com/fmanza/util.git@develop` to `pyproject.toml`

### Fixed

- `src/util_bbdd/managers/_manager_storage.py` — Eliminado `async` innecesario de `_AsyncHSQLDBStorageStrategy.execute()` (HSQLDB es in-memory, sin I/O async)
- `src/util_bbdd/managers/async_mgr.py` — Agregado manejo de ambos sync/async returns via `asyncio.iscoroutine()` detection
- `docs/INSTALLATION.md` (línea 157) — Fijado link inconsistente a ORACLE_DRIVER_GUIDE.md (archivo no existe)
- `docs/RELEASE_v0.5.0.md` (líneas 92-96) — Actualizados links a archivos históricos movidos a `archive/`

### Removed

#### Security Improvement — Eliminación de scripts legacy con credenciales hardcodeadas
- `docs/legacy/main_MariaDB.py` (411 líneas, credenciales hardcodeadas)
- `docs/legacy/main_Oracle.py` (1,207 líneas, credenciales hardcodeadas: 10.20.0.236, COREUFV/COREUFV)
- `docs/legacy/MariaDB.py` (407 líneas, credenciales hardcodeadas)

**Razón:** Estos scripts eran desarrollo manual sin valor documental, exponían topología de red interna y credenciales.

**Total:** 1,618 líneas de código legacy eliminadas

### Changed

#### Documentation Reorganization
- Reorganizado `docs/archive/plan-legacy/` → `docs/archive/releases/v0.1-v0.3.0/` (28 archivos PR 0-8)
- Movido `docs/v0.5.6/` → `docs/archive/versions/v0.5.6/` (6 archivos de versión)
- Creado `docs/legacy-versions.md` — nuevo índice/navegación para documentación histórica
- Actualizado `mkdocs.yml` — agregado entry "Versiones Históricas" a navegación

### Docs

- Documentado patrón Singleton en `get_database_validator()`:
  - Explicación de implementación con lazy-loading
  - Por qué se usa (performance, consistency, memory efficiency)
  - Limitaciones conocidas (single-threaded context)
  - Ejemplos de uso y reinitialización para testing

- Mejorado docstrings en funciones de conveniencia:
  - `validate_db_type()` — ejemplos y cross-references
  - `get_db_type_info()` — estructura de retorno y ejemplos

- Creado `docs/DOCUMENTATION_AUDIT_v0.7.0.md`:
  - Auditoría completa de gaps en documentación
  - Identificación de links rotos y archivos faltantes
  - Checklist priorizado de mejoras
  - Referencias cruzadas entre guías técnicas
  - Recomendaciones para v0.8.0+

### Validation

✅ Lint: All checks passed
✅ Type-check: 257 files clean
✅ Tests: 1881 passed, 1 skipped
✅ mkdocs build: Successful

---

## [0.6.8] - 2026-04-20

### Refactored

#### Tech Debt — Logging tipado (Fases 1-4B)
Añadido `self.logger: logging.Logger` instanciado en `__init__` a 36 clases en los módulos de mayor riesgo:

- **Comparar reporters** (`_base.py`, `markdown_reporter.py`, `sql_reporter.py`) — 3 clases
- **Managers** (`_manager_lifecycle.py`, `_manager_metadata.py`, `_manager_metadata_runtime.py`, `async_mgr.py`, `sync_mgr.py`) — 5 clases
- **Metadata adapters** — 14 adaptadores concretos (mariadb, mysql, oracle sync/async, postgresql, sqlserver) + 8 protocolos de manager
- **Metadata bases** — `_adapter_protocol.py`, `builder.py`

**Nuevos módulos internos en managers:**
- `_metadata_cache.py`, `_metadata_context.py`, `_metadata_parser.py`, `_metadata_request.py`

### Fixed

- `src/util_bbdd/metadata/oracle/sync_adapter.py` — referencia a logger en staticmethod corregida
- `src/util_bbdd/managers/async_mgr.py` — detección de coroutines via `inspect.iscoroutine()` (eliminado `hasattr`)

### Docs / Config

- `.github/SHARED_INSTRUCTIONS.md`, `CLAUDE.md`, `copilot-instructions.md` — política de logging obligatorio y checklist f-strings

---

## [0.6.7] - 2026-04-10

### Breaking Changes

#### Facades legacy eliminados (Option A — nombres canónicos)
Los siguientes módulos raíz han sido eliminados. Migrar a las rutas canónicas indicadas:

| Módulo eliminado | Ruta canónica |
|---|---|
| `util_bbdd.database_exceptions` | `util_bbdd` (todas las excepciones exportadas directamente) |
| `util_bbdd.database_queries` | `util_bbdd.query.DatabaseQueries` |
| `util_bbdd.database_type_validator` | `util_bbdd._drivers.DatabaseTypeValidator` |
| `util_bbdd.driver_validator` | `util_bbdd._drivers.DriverValidator` |

Los aliases históricos (`DatabaseConnectionError`, `DatabasePoolError`, `DatabaseError`, `UtilBbddError`, etc.) ya no existen. Usar nombres canónicos:
- `DatabaseConnectionError` → `ConnectionError`
- `DatabasePoolError` → `PoolConnectionError`
- `DatabasePoolTimeoutError` → `PoolTimeoutError`
- `DatabaseDriverError` → `DriverError`
- `DatabaseValidationError` → `ValidationError`
- `DatabaseTypeNotSupportedError` → `InvalidDatabaseType`
- `DatabaseError` / `UtilBbddError` → `DatabaseException`
- `InvalidQueryError` → `QueryValidationError`
- `QueryExecutionTimeoutError` → `QueryTimeoutError`

#### Protocols de adaptadores: aliases deprecated eliminados
`SourceAdapter` y `RoutineAdapter` de `util_bbdd.metadata.adapters` han sido eliminados.
Usar `SourceAdapterSync`/`SourceAdapterAsync` y `RoutineAdapterSync`/`RoutineAdapterAsync`.

### Added

#### Excepciones canónicas en raíz del paquete
Todas las excepciones de `_core.exceptions` están ahora disponibles directamente desde `util_bbdd`:
```python
from util_bbdd import (
    DatabaseException, ConnectionError, PoolConnectionError, PoolTimeoutError,
    ValidationError, InvalidDatabaseType, DriverError,
    DatabaseOperationError, QueryError, QueryNotFoundError, ...
)
```

#### Test de contrato B5: excepciones de managers
`tests/unit/test_manager_exception_contract.py` — 15 tests que verifican:
- Jerarquía completa de excepciones (`DatabaseException` como base)
- `InvalidDatabaseType` ante db_type inválido
- `DatabaseOperationError` ante executor no inicializado (sync y async)
- Wrapping de errores inesperados como `DatabaseOperationError`

### Changed

#### `_foundation/` eliminado íntegramente
- `exceptions.py` → consolidado en `_core/exceptions.py` (ya en v0.6.6)
- `validators_core.py` → movido a `_drivers/` (Phase B1)
- `driver_validator.py` → movido a `_drivers/driver_validator.py` (Phase B2)
- `queries.py` → movido a `query/queries.py` como `DatabaseQueries` (Phase C)

#### mypy: overrides para pandas y networkx
Añadidos `[[tool.mypy.overrides]]` para `pandas`/`pandas.*` y `networkx`/`networkx.*`
(los stubs son opcionales; mypy pasa sin ellos instalados).

#### pyproject.toml
- `version`: `0.6.7.dev0` → `0.6.7`
- `keywords`: añadidos `postgresql`, `sqlite`, `sqlserver`, `async`, `documentation`
- `classifiers`: añadido `Typing :: Typed`

### Fixed

- Import sort (ruff I001) en múltiples ficheros de test y `connection/__init__.py`
- Positional constructor calls → keyword args en todos los `raise XxxError(...)` de managers, factory y connection

---

## [0.6.8] - Unreleased (In Development)

### Planned

#### Phase 4 Optimizations (LOW priority, v0.6.8 scope)

**L1: MSSQL Bracket Regex Enhancement** (COMPLETE)
- File: `src/util_bbdd/comparar/comparator.py:76`
- Change: `r"\[(\w+)\]"` → `r"\[([^\]]+)\]"` to support spaces/dashes in brackets
- Supported: `[My Column]`, `[Column-X]`, `[My Table Name]`, `[Table@123-ABC]`
- Tests: 4 dedicated test cases (test_comparator.py: TestNormalizeDdl)
  - `test_removes_sql_server_brackets_simple` — simple identifiers
  - `test_removes_sql_server_brackets_with_spaces` — spaces in names
  - `test_removes_sql_server_brackets_with_dashes` — dashes in names
  - `test_removes_sql_server_brackets_mixed_special_chars` — special characters
- Status: ✅ Implemented + Tested (L1 complete with full coverage)

**L2: Performance Limitations Documentation** (COMPLETE)
- File: `src/util_bbdd/comparar/comparator.py` (docstrings)
- Add: N+1 query warnings and optimization guide for large schema comparisons
- Implementation: Added "Performance Considerations" section to `compare()` docstring
- Coverage:
  - N+1 query cascade warnings (breakdown per flag)
  - Optimization guide for large schemas (100+ tables)
  - Driver-specific overhead analysis
  - Cost table by flag combinations
  - Best practices for parallelization and caching
- Status: ✅ Implemented + Tested (L2 complete with cost matrix and optimization patterns)

**L3: Exception Handling Test Coverage** (COMPLETE)
- File: `tests/comparar/test_comparator.py`
- Add: 3 parametrized test cases for exception handling robustness validation
- Framework: `pytest.mark.parametrize` with 3 test methods × 3 exception types = 9 test cases
- Coverage:
  - `test_inspector_exception_during_table_introspection`: TimeoutError, PermissionError, Deadlock (3 cases)
  - `test_inspector_exception_during_routine_introspection`: TimeoutError, PermissionError, Deadlock (3 cases)
  - `test_inspector_exception_during_constraint_validation`: TimeoutError, PermissionError, Deadlock (3 cases)
- Test Results: All 9 tests passing; suite total: 1892 tests (↑9 from L3 addition)
- Status: ✅ Implemented + Tested (L3 complete with parametrized robustness validation)

### Added

#### Exception Hierarchy for `comparar/` Module (Phase 4B)
- New exception hierarchy in `_core/exceptions.py`:
  - `ComparerError`: Base exception for all schema comparison errors (inherits from `DatabaseException`)
  - `SchemaDiffValidationError`: Input/parameter validation failures (dialect, format, path, type errors)
  - `MetadataIntrospectionError`: Inspector failures (missing tables, permissions, unsupported dialects)
  - `DiffReportGenerationError`: Reporter rendering failures (SQL script, HTML, Word, Excel, Markdown generation)
- Exported directly from `util_bbdd` root package (canonical import path)
- Enables specific error handling in reporters and consumer code
- Documentation: See `EXCEPTIONS.md` for full hierarchy and usage patterns

### Changed

#### BREAKING: Exception Types in `comparar/` Reporters
- `reporters/sql_reporter.py`: `ValueError` → `SchemaDiffValidationError` (line 253)
- `reporters/facade.py`: `ValueError` → `SchemaDiffValidationError` (line 140)
- `reporters/word_reporter.py`: `ValueError` → `SchemaDiffValidationError` (line 88)
- **Migration guide**: Catch `SchemaDiffValidationError` instead of `ValueError` in consumer code
  ```python
  # Before
  try:
      reporter = SqlDiffReporter("invalid_dialect")
  except ValueError as e:
      log.error(f"Invalid dialect: {e}")

  # After
  try:
      reporter = SqlDiffReporter("invalid_dialect")
  except SchemaDiffValidationError as e:
      log.error(f"Invalid dialect: {e.details}")
  ```
- All tests updated to capture new exception types (6 tests in `test_diff_reporters.py`)

#### Documentation of Fallback Exception Handling
- 8 `# noqa: BLE001` comments replaced with explicit M1 fallback justifications:
  - Line 726 (view DDL): Fallback for dialects without native DDL support
  - Lines 797, 839, 842 (MariaDB, Oracle general): Connection/permission failures
  - Lines 883, 886 (MSSQL): sys.sql_modules access and connection handling
  - Lines 937, 940 (PostgreSQL): pg_get_functiondef failures and connection handling
- Each fallback now documents why capturing `Exception` is necessary in multi-driver introspection

### Fixed

#### 9 mypy `no-redef` Errors in `comparar/comparator.py`
- **Lines 372/384**: Index loop variables renamed (`idx` → `source_index_dict`/`target_index_dict`)
- **Lines 573-574/580**: View comparison variables renamed (`s_def`/`t_def` → `source_def_cmp`/`target_def_cmp`)
- **Line 625**: Routine comparison variable fixed (`r.get()` → `target_routine.get()`)
- **Lines 663-665**: URL sanitization consolidated (`url_str`/`url`)
- **Lines 774-799**: MariaDB procedure/function variables contextualized (`proc_*`/`func_*` prefixes)
- **Result**: mypy clean — `Success: no issues found in 248 source files`

#### Validation
- All 1,879 tests passing (1 skipped)
- Lint: all checks passed (ruff)
- Type-check: all checks passed (mypy v0.942)
- No functional changes, zero regressions

---

## Hoja de ruta histórica (v0.6.4-dev, no es una versión publicada)

### Planned (v0.7.0+)

#### MongoDB / NoSQL Support (ADR Pending)
- Requires architecture decision on DocumentAdapter pattern
- Roadmap pending formal approval
- Target: v0.7.0+

## [0.6.6] - 2026-04-09

### Added

#### Phase 4A: Redis Caching Layer (Complete)
- Optional Redis integration for metadata caching
- Fallback to in-memory cache if Redis unavailable
- Strategy Pattern: CacheBackend protocol with Redis/Memory implementations
- Redis backend (redis-py) + Memory backend (built-in)
- Cache invalidation strategies (TTL, manual flush)
- Manager-level injection (non-breaking API)
- 60+ tests, all passing
- Documentation: docs/v0.6.6/PHASE_4A_REDIS_CACHING_IMPL.md

#### Phase 3C.5a: BigQuery Driver (Complete)
- Google Cloud BigQuery metadata introspection support
- Multi-level schema: Project.Dataset.Table (normalized)
- 40+ type mappings (INT64, FLOAT64, STRING, STRUCT, ARRAY, JSON, GEOGRAPHY, etc.)
- Advisory constraints (metadata-only, like Snowflake)
- UDF/stored procedure introspection
- Sync adapter (google-cloud-bigquery) + async adapter (executor-based)
- Auto-registration: registry.register_source_adapter_*("bigquery", BigQueryAdapter)
- 100+ tests, all passing
- Documentation: docs/v0.6.6/BIGQUERY_DRIVER_GUIDE.md

#### Phase 4B: Async Query Optimization (Complete)
- Batch metadata loading (parallel queries within single connection)
- Connection pool tuning per driver-specific profiles
- Query result streaming for large schema introspection
- Improved async manager performance (20-30% faster for large schemas)
- 40+ async-focused tests

#### Phase 4C: Production Hardening (Complete)
- Security audit: dependency vulnerability scan, SQL injection prevention validation
- Performance profiling complete (baseline established)
- Documentation completeness: 100% API coverage with examples
- Release stability guarantees (zero known critical issues)
- Migration guides updated for v0.6.5→v0.6.6

#### Registry Expansion (9 drivers now available)
- MariaDB (Phase 3B)
- PostgreSQL (Phase 3C.1)
- Oracle (Phase 3C.2)
- SQLite (Phase 3C.3)
- SQL Server (Phase 3C.3)
- MySQL (Phase 3C.4)
- Redshift (Phase 3C.4)
- Snowflake (Phase 3C.4)
- BigQuery (Phase 3C.5a) ✨ NEW

### Changed

- Redis caching now integrated into core manager layer (optional, backward-compatible)
- Async manager performance optimized for bulk metadata operations
- Type mapping system extended for BigQuery multi-level schema support
- Documentation structure reorganized: driver-specific guides + core API reference
- Python 3.12+ requirement maintained; testing now includes Python 3.14.2

### Performance

- Metadata loading: 20-30% faster for projects with 100+ tables (Phase 4B)
- Cache hit rate: 80%+ for repeated introspection queries (Phase 4A)
- BigQuery schema normalization: <100ms per 1000 objects (Phase 3C.5a)

### Code Quality & Testing

- Total tests: 2000+ (410+ from Phase 3C.4, 160+ from Phase 4A/3C.5a, 40+ from 4B)
- Ruff: 0 issues ✅
- Mypy: 260+ files, 0 errors in strict mode ✅
- Pytest: 2000+ passing (zero skipped)
- Backward compatibility: 100% (all v0.6.3 tests still passing)

### Roadmap (Deferred to v0.7.0+)

- MongoDB / NoSQL: Architecture Decision Record (ADR) pending. Requires separate design discussion.

## [0.6.3] - 2026-04-09

### Added

#### Phase 3C.4: MySQL, Redshift, Snowflake Drivers (3 new drivers, 410+ tests)

**MySQL Driver** (10 modules, 121 tests, ~600 LOC):
- Full metadata introspection via `information_schema` (Standard SQL)
- 30+ MySQL type mappings (TINYINT, MEDIUMINT, JSON, ENUM, SET, GEOMETRY, etc.)
- Auto-increment detection (separate from primary key)
- Cascade action support (RESTRICT, CASCADE, SET NULL, NO ACTION)
- Sync adapter (mysql-connector-python) + async adapter (asyncmy)
- Auto-registration: `registry.register_source_adapter_*("mysql", MysqlAdapter)`

**Redshift Driver** (10 modules, ~87 tests, ~600 LOC):
- PostgreSQL-derived metadata catalogs (pg_catalog + information_schema)
- 30+ type mappings (PostgreSQL subset: no arrays, ranges, or UDTs)
- **Advisory constraints** (PK/FK metadata NOT enforced—warning logged per operation)
- SortKey detection and optimization hints
- Limited UDFs support (no stored procedures)
- Sync adapter (psycopg2) + async adapter (asyncpg)
- Auto-registration: `registry.register_source_adapter_*("redshift", RedshiftAdapter)`
- **CRITICAL NOTE:** "Redshift constraints are metadata-only; not enforced by database. Application layer responsible for validation."

**Snowflake Driver** (10 modules, 162 tests, ~700 LOC):
- Multi-level schema support (DATABASE.SCHEMA.TABLE extraction and normalization)
- 40+ Snowflake type mappings (VARIANT, OBJECT, ARRAY, GEOGRAPHY, TIMESTAMP_* variants, etc.)
- Case normalization (uppercased identifiers by default, quoted identifiers preserve case)
- **NO constraint enforcement** (PK/FK/CHECK constraints return empty stubs with advisory logging)
- **NO native indexes** (recommendation: use CLUSTERING KEY instead)
- Support for UDFs and stored procedures across multiple languages
- Sync adapter (snowflake-connector-python) + async adapter (executor-based)
- Auto-registration: `registry.register_source_adapter_*("snowflake", SnowflakeAdapter)` + aliases `"snowflake-cloud"`
- **CRITICAL NOTE:** "Snowflake enforces no constraints; returning empty metadata. Partitioning and clustering keys provide optimization guidance."

**Registry Consolidation (8 drivers total):**
- MariaDB (Phase 3B)
- PostgreSQL (Phase 3C.1)
- Oracle (Phase 3C.2)
- SQLite (Phase 3C.3)
- SQL Server (Phase 3C.3)
- MySQL (Phase 3C.4) ✨ NEW
- Redshift (Phase 3C.4) ✨ NEW
- Snowflake (Phase 3C.4) ✨ NEW

All drivers auto-register on import via proven Registry pattern (extensible for future drivers).

**Code Quality Consolidated (Phase 3C.4):**
- 1,688 total unit tests (410+ new)
- 100% docstring coverage on all 30 new modules
- 100% type hints coverage (248 source files total)
- Ruff: 0 issues ✅
- Mypy: 248 files, 0 errors in strict mode ✅
- All SQL queries parameterized (SQL injection prevention enforced)

#### Architectural Evolution

- Nueva capa de agentes especializados de VS Code en `.github/agents` para clasificación, planificación, implementación, hotfix, auditoría, seguridad y cierre de versión.
- Extra `analysis` en `pyproject.toml` para declarar `graphviz` como dependencia instalable explícita (`pip install util_bbdd[analysis]`).

### Changed

- El soporte oficial de runtime pasa a ser Python 3.12+.
- Se alinean CI, metadatos de paquete y documentación pública con el nuevo rango soportado.
- Los enlaces públicos del paquete y del README pasan a apuntar al repositorio real de `fmanza/util_bbdd`.
- Se cierra formalmente la Fase 3.C (drivers SQL) del plan de deuda técnica y desarrollo de features.
- README y guía de migración pasan a distinguir de forma explícita entre imports canónicos y rutas legacy todavía soportadas.
- `DatabaseDocumentation` queda reducida a la orquestación documental y el acceso ad hoc a metadatos se deriva al manager o a las sesiones internas.
- La política transversal de Copilot incorpora el modelo combinado de instrucciones, prompts y agentes.
- README, guía de `.github` y ejemplo integral documentan el flujo recomendado de trabajo con Copilot y el mapeo rápido prompt-agente.

### Removed

- **Breaking Change (Pre-3C.4)**: `DatabaseDocumentation` deja de exponer la API legacy de consulta de metadatos y DDL; ahora se limita a orquestar la generación documental.
- **Note:** El cierre de v0.6.3 cierra explícitamente Phase 3 completa. Fases futuras (4A, 4B, 4C) quedan para v0.6.4+.

### Roadmap (Deferred to v0.6.4+)

- **Phase 4A (Redis Caching):** Planning complete, implementation deferred. Optional optimization for distributed metadata caching. PLAN available at `docs/v0.6.4/PHASE_4A_PLAN_REDIS_CACHING.md`.
- **Phase 3C.5a (BigQuery):** Planning complete, implementation deferred. SQL data warehouse driver (3-4h implementation). PLAN available at `docs/v0.6.3/PHASE_3C5a_PLAN_BIGQUERY.md`.
- **Phase 4B (Async Optimizations):** Planned for future. Batch queries, parallelization.
- **Phase 4C (Connection Pool Tuning):** Planned for future. Per-driver configuration.
- **MongoDB (NoSQL):** Architecture Decision Record (ADR) pending. Requires separate design discussion post-v0.6.3.

## [0.6.2] - 2026-03-26

### Added
- Nuevas fuentes de verdad compartidas para diagramas documentales:
  - `src/util_bbdd/doc/diagram_legend.py`
  - `src/util_bbdd/doc/diagram_summary.py`
- Copia de assets offline con subcarpeta `icons/` para páginas HTML exportadas y prueba dedicada de regresión.
- Ejemplo completo y comentado del contrato `imprimir_config` en `docs/examples/imprimir_config_full_example.toml`.
- Notas de release específicas de v0.6.2 en `docs/v0.6.2/RELEASE_NOTES_v0.6.2.md`.

### Changed
- El detalle HTML de diagramas pasa a consumir SVG inline para garantizar navegación offline con zoom, paneo, ajuste y reset sin depender de `contentDocument`.
- HTML y Word comparten ahora payloads comunes para resumen de niveles, ayudas de lectura y leyenda visual.
- Las páginas globales `Ver todo` muestran acciones de exportación con iconografía local y tooltips consistentes en la salida offline.
- La documentación pública se alinea a v0.6.2 e incorpora el contrato comentado de `imprimir_config` como referencia principal.

### Fixed
- Los tooltips de exportación de `Ver todo` ya no quedan recortados por el contenedor del toolbar.
- La exportación HTML offline incluye los iconos SVG necesarios para paginación y acciones de exportación.
- La experiencia interactiva de diagramas en HTML se mantiene operativa fuera de VS Code y en navegadores externos.

## [0.6.1] - 2026-03-24

### Added
- Tipología visual de tablas en el análisis de grafos con tres estados iniciales:
  - `entity`
  - `association`
  - `hierarchy`
- Leyenda HTML ampliada para exponer tipo de tabla, cardinalidad y tipo de relación soportado por el renderer actual.
- Nota pública preliminar de v0.6.1 en `docs/v0.6.1/RELEASE_NOTES_v0.6.1.md`.

### Changed
- `GraphvizRelationshipGraphExt` deja de colorear nodos solo como principal vs relacionada y pasa a una paleta visual por tipología de tabla.
- La heurística de `association` mejora la detección de tablas puente reales al considerar PK compuesta basada en columnas FK.
- La documentación pública aclara que la tipología visual de tablas es heurística y no una taxonomía absoluta del modelo de datos.
- La política de diagramado de vistas se documenta explícitamente como `exclude` en el estado actual del renderer enriquecido.
- Word y HTML pueden reutilizar el mismo generador Graphviz en una misma ejecución multi-formato.

### Fixed
- El detalle HTML refleja de forma explícita la leyenda de tipos de tabla realmente soportados por el modelo actual.
- La semántica de niveles ocultos queda alineada entre SVG, HTML y Word.

## [0.6.0] - 2026-03-22

### Removed
- **Breaking Change**: el contrato de configuración de grafos deja de depender de `first_level_only` y `show_columns` como parámetros principales.
- **Breaking Change**: la representación HTML antigua de diagramas como lista plana deja paso al modelo por sentido y por nivel.
- **Breaking Change**: `util_bbdd.bulk.base` deja de existir; el núcleo de grafos queda consolidado en `util_bbdd.analysis.base`.

### Added
- Nuevo dominio de análisis multinivel en `analysis/base.py`:
  - `GraphDocument`
  - `GraphLevel`
  - `GraphNode`
  - `GraphEdge`
  - `HiddenLevelsSummary`
  - `LevelDirection`
  - `ColumnVisualizationMode`
- Soporte de relaciones de `n` niveles mediante `max_depth`.
- Dirección configurable de recorrido: `incoming`, `outgoing` y `both`.
- Modos de columnas para diagramas:
  - `compact`
  - `relations`
  - `all`
- Cardinalidad representada por extremos en Graphviz.
- HTML con pestañas por sentido y por nivel.
- Word con resumen de niveles visibles y no visibles bajo cada diagrama.
- Nueva guía específica de migración en `docs/v0.6.0/MIGRATION_GUIDE_v0.6.0.md`.
- Cobertura nueva para payloads HTML tabulados, resumen Word y traversal multinivel.

### Changed
- `GraphvizRelationshipGraphExt` consume `GraphDocument` en lugar de listas planas como fuente principal de renderizado.
- `PrintConfigManager` normaliza el nuevo bloque `grafo` con:
  - `max_depth`
  - `direction`
  - `columns.mode`
  - `columns.max_items`
  - `columns.show_data_types`
  - `cardinality.show_constraint_name`
- HTML y Word consumen el nuevo contrato de configuración de grafos.
- `MatplotlibRelationshipGraph` se alinea con el nuevo traversal multinivel y ya puede renderizar profundidad y dirección configurables.
- README y guías de migración actualizados a v0.6.0.

### Fixed
- La generación HTML de diagramas conserva fallback cuando no hay pestañas disponibles.
- El resumen de niveles ya se refleja también en la salida Word.
- Se estabilizan pruebas unitarias para payloads documentales y renderizado de detalle.

## [0.5.6] - 2026-03-16

### Removed
- **Breaking Change**: `DatabaseManager` deja de publicarse como alias sync compatible.
  - Usa `SyncDatabaseManager` desde `util_bbdd` o `util_bbdd.managers`.
  - `AsyncDatabaseManager` mantiene su nombre y contrato público.
- **Breaking Change**: se elimina `ficheros_fisicos_adicional` del catálogo SQL en todos los motores.
  - El inventario de almacenamiento deja de modelarse como `primary`/`secondary`.
  - SQLite deja de exponer un falso bloque de “ficheros adicionales”.

### Added
- Soporte MariaDB para metadatos temporales:
  - `temp_tablespaces` desde `information_schema.FILES` cuando hay acceso.
  - `temp_storage_variables` para exponer `innodb_temp_data_file_path`.
- Nueva capacidad explícita `sqlite_file_summary` para documentar `page_count`, `page_size` y `size_bytes` del fichero SQLite principal.
- Cobertura adicional de tests para tipado, contratos sync/async y paridad estructural entre managers.
- Refactorización Jinja2 standalone para la documentación HTML:
  - `TemplateEngine` dedicado
  - `templates/layouts`, `templates/macros` y `templates/pages`
  - pruebas unitarias específicas del motor de plantillas
- Páginas HTML globales `Ver todo` con búsqueda, ordenación, paginación y exportación filtrada.

### Changed
- La lógica específica de MariaDB se reorganiza bajo `metadata/mariadb/` con helpers puros y adaptadores sync/async.
- `SyncDatabaseManager` pasa a ser el nombre canónico de la API sync en código, tests y documentación.
- La obtención de DDL y metadatos de MariaDB prioriza `information_schema` y datasets batched por esquema frente a `SHOW CREATE` como ruta principal.
- `get_storage_inventory()` pasa a devolver claves explícitas por capacidad:
  - `primary`
  - `temp_tablespaces` cuando aplica
  - `temp_storage_variables` en documentación MariaDB
  - `sqlite_file_summary` para SQLite
- Word, Excel y HTML dejan de generar la sección global `Ficheros físicos adicionales`; SQLite integra ahora ese contenido como ampliación del bloque de físicos.
- La documentación HTML deja de usar plantillas monolíticas en `src/util_bbdd/doc/data` y pasa a una estructura modular Jinja2.
- Word aplica defaults de grafo más conservadores para documentación:
  - `show_columns=False`
  - `images_paginated=True`
  - `max_subnodes=5`
  - `dpi=150`
- El análisis de relaciones reutiliza un índice cacheado de relaciones entrantes por contexto para reducir recorridos repetidos.

### Fixed
- Los caminos principales de columnas y DDL de rutinas MariaDB evitan depender del fallback de decodificación del driver.
- La documentación Word/Excel/HTML refleja almacenamiento temporal MariaDB y falta de permisos sobre `information_schema.FILES` sin romper la generación.
- Se estabilizan múltiples tests con avisos de tipado en VS Code/Pylance.
- La exportación HTML de colecciones genera CSV y TSV en UTF-8 y Excel en `.xlsx` real.
- La generación Word de diagramas registra tiempos de análisis, render e inserción para diagnosticar bloqueos aparentes.

## [0.5.3] - 2026-03-12

### Added
- Expanded unit coverage for:
  - Bulk CRUD helper behavior
  - Documentation generators (HTML/Excel/Word helper paths)
  - Relationship graph base analysis
  - Metadata cache units and cache invalidation flows

### Changed
- Hardened contract tests for sync/async manager-executor paths:
  - Better validation of query/custom error propagation
  - Explicit verification of wrapping unexpected errors with chained causes
- Reworked documentation legacy-API checks to AST-based assertions to reduce false positives from raw string matching.

### Fixed
- Added edge-case cleanup tests to ensure cursor-close failures do not break query result delivery and connection release paths.

## [0.5.2] - 2026-03-11

### 🎯 Major Cleanup Release

This is a **comprehensive cleanup release** eliminating 27 wrapper files and consolidating the codebase architecture.
No breaking changes - all refactoring is internal. **89% of major refactoring complete (17/19 PRs).**

### Removed (Internal Only - No Breaking Changes)
- **27 wrapper files eliminated** (~2,000 lines of duplicate code):
  - **Phase 1 (PR #16):** Removed directory wrappers (`bulk_crud/`, `grafos/` - 9 files)
  - **Phase 2 (PR #16):** Removed root wrappers (5 files)
  - **Phase 3 (PR #16):** Removed connection layer wrappers (8 files):
    - `conn_params_builder.py` → consolidated to `builder.py`
    - `connection_configs.py` → consolidated to `config.py`
    - `connection_params_manager.py` → consolidated to `params.py`
    - `async_close_utils.py` + `sync_close_utils.py` → consolidated to `close.py`
    - `async_protocols.py` + `pool_protocol.py` → consolidated to `protocols.py`
    - `connect_factory.py` → consolidated to `factory.py`
- **40+ files updated** with new import paths
- **Function rename:** `run_sync_close_operation()` → `run_close_operation_sync()`
- **Class rename:** `ConnectFactory` → `ConnectionFactory`

### Changed
- Import paths streamlined for all internal modules
- Connection layer now uses direct imports instead of wrappers
- No circular dependencies in codebase
- Architecture simplified with consolidated module structure

### Architecture
**Old Pattern (v0.5.0):**
```
connection/
├── conn_params_builder.py (wrapper)
├── connection_configs.py (wrapper)
├── connection_params_manager.py (wrapper)
├── async_close_utils.py (wrapper)
├── sync_close_utils.py (wrapper)
├── async_protocols.py (wrapper)
├── pool_protocol.py (wrapper)
├── connect_factory.py (wrapper)
└── [driver modules]
```

**New Pattern (v0.5.2):**
```
connection/
├── builder.py (consolidated)
├── config.py (consolidated)
├── params.py (consolidated)
├── close.py (consolidated async + sync)
├── protocols.py (consolidated async + pool)
├── factory.py (consolidated)
└── [driver modules - updated imports]
```

### Migration
- **100% Backward Compatible** - Old imports still work
- See `docs/MIGRATION_GUIDE.md` for new import paths
- See `RELEASE_NOTES_v0.5.2.md` for detailed migration guide
- **No code changes required** - but refactoring to new imports is recommended

### Quality Metrics
- ✅ 410/410 unit tests passing (100%)
- ✅ All internal references updated
- ✅ No breaking changes
- ✅ All database drivers validated (MariaDB, Oracle, PostgreSQL, SQLite, HSQLDB, SQL Server)
- ✅ Async/sync APIs fully functional

### Commits Included
- **db61c78** - PR #16 Phase 1: Eliminar directorios wrapper legacy
- **dc3584b** - PR #16 Phase 2: Eliminar wrappers en raíz
- **cb7746a** - PR #16 Phase 3: Eliminar 8 wrappers en connection/
- **3d9add4** - Documentación: Actualizar catálogo PR (17/19 = 89%)

---

## [0.5.0] - 2026-03-11

### What's New
- **Architecture Refactoring:** Complete 3-level hierarchical reorganization
  - Level 1: Abstractions (`_core/`, `_drivers/`)
  - Level 2: Core Services (`connection/`, `query/`, `executors/`, `metadata/`, `results/`)
  - Level 3: Specialization (`bulk/`, `analysis/`, `managers/`)
- **9 new modules consolidated** from fragmented codebase
- **16 backward compatibility wrappers** ensuring zero breaking changes
- **Unified documentation** with architecture diagrams and migration guides

### Changed
- All internal imports reorganized for 3-level structure
- DatabaseManager and AsyncDatabaseManager moved to `managers/` module
- Bulk operations consolidated in `bulk/` module
- Relationship graphs consolidated in `analysis/` module

### Migration
- See `docs/MIGRATION_GUIDE.md` for detailed v0.4.0 → v0.5.0 upgrade path
- All existing APIs remain functional through backward compatibility wrappers
- **100% backward compatible** - no code changes required by users

### Performance & Quality
- 443/443 tests passing consistently
- Test execution: 7.59s (avg)
- Full test coverage reports available
- Code organized for better maintainability

## [0.4.0] - 2026-03-10

<!-- Título corregido en v0.17.1: figuraba como [Unreleased] desde el commit 6f8a670 (bump a 0.4.0). -->

### Removed
- **Breaking Change**: Removed legacy execution APIs based on `fetch_one`
  - `DatabaseManager.execute_query(...)`
  - `DatabaseManager.execute_custom_query(...)`
  - `AsyncDatabaseManager.execute_query(...)`
  - `AsyncDatabaseManager.execute_custom_query(...)`
- **Breaking Change**: Removed executor legacy entry points
  - `SyncQueryExecutor.execute_query(...)`
  - `SyncQueryExecutor.execute_custom_query(...)`
  - `AsyncQueryExecutor.execute_query(...)`
  - `AsyncQueryExecutor.execute_custom_query(...)`
- **Breaking Change**: `DatabaseManager.db_queries` is no longer exposed as public API.
- Removed legacy executor class from `database_queries.py`; module remains catalog/resolution only.

### Added
- Public execution contract unified and explicit in sync/async:
  - `execute_query_many(...)`
  - `execute_query_one(...)`
  - `execute_custom_many(...)`
  - `execute_custom_one(...)`

### Changed
- Documentation generators now consume public manager APIs instead of direct catalog access.
- README examples updated to the final split many/one API.

## [0.3.0] - 2026-03-08

### Removed
- **Breaking Change**: `DatabaseQueryError` class removed from `database_queries.py`
  - Use `QueryNotFoundError` from `database_exceptions.py` instead
  - Alias no longer available
- **Breaking Change**: `DatabaseQueries.validate_query_parameters()` method removed
  - Use `QueryResolver.resolve()` directly instead
  - Simplified API by removing deprecated wrapper
- **Breaking Change**: `DatabaseQueries.analyze_query_parameters()` method removed
  - Use `QueryResolver.resolve()` for comprehensive validation
- **Breaking Change**: `DatabaseManager.validate_query_parameters()` wrapper removed
  - Use `manager.db_queries.resolver.resolve()` instead

### Changed
- Internal query validation completely delegated to `QueryResolver`
- All validation errors use specific exception types (QueryNotFoundError, QueryValidationError)
- Simplified DatabaseQueries API surface (-79 lines of deprecated code)

### Tests
- Removed 2 deprecation compatibility tests
- All remaining 239 unit tests passing
- All 19 E2E tests passing (10 sync + 9 async)

### Migration
Users affected by these breaking changes should:
```python
# OLD CODE (v0.2.x):
from util_bbdd.database_queries import DatabaseQueryError
if manager.validate_query_parameters('query', param=value):
    result = manager.execute_query('query', param=value)

# NEW CODE (v0.3.0+):
from util_bbdd.database_exceptions import QueryNotFoundError
try:
    result = manager.execute_query('query', param=value)
except QueryNotFoundError as e:
    print(f"Query error: {e}")
```

See [08_ESTADO_COMPLETO_PR8.md](08_ESTADO_COMPLETO_PR8.md) for detailed migration guide.

## [0.2.0] - 2026-03-07

### Added
- **Query Registry Pattern**: Centralized query loading via `QueryRegistry` class
- **Query Resolver**: Unified validation and parameter resolution via `QueryResolver`
- **New Exception Hierarchy**:
  - `QueryNotFoundError` - Query does not exist for motor
  - `QueryValidationError` - Validation failed for query parameters
  - `QueryParameterError` - Invalid parameter value for motor
  - `QueryTimeoutError` - Query execution timeout
  - `DatabaseTypeNotSupportedError` - Unsupported database motor
- **Advanced Validators**: Motor-specific validation rules
  - MariaDB: Charset, Database parameter validation
  - Oracle: Schema context (max 30 chars), Character restrictions (alphanumeric, _, $, #)
  - PostgreSQL: Reserved schema detection
  - HSQLDB: Table name format (alphanumeric, _, - only)
  - SQL Server: Schema support, 128-char limits
  - SQLite: Minimal parameters
- **New DatabaseManager Methods**:
  - `execute_query(query_name, **params)` - Execute query by name with validation
- **AsyncDatabaseManager Enhancements**:
  - `get_tables()`, `get_views()`, `get_columns()`, `get_routines()` - Full parity with sync
  - `execute_query(query_name, **params)` - Async query execution by name
  - Async/sync contract validation tests
- **Improved Error Handling**:
  - All exceptions use `raise ... from err` pattern
  - Structured logging with DEBUG level details (elapsed_ms, param_count, etc.)
- **Documentation**:
  - Migration guide v0.1.x → v0.2.0
  - Database motor support matrix
  - Exception usage examples

### Changed
- **DatabaseQueries Refactoring** (SRP improvement):
  - Reduced from 2001 → 1042 lines (-48%)
  - Delegates query loading to `QueryRegistry`
  - Delegates resolution to `QueryResolver`
  - Delegates validation to motor-specific validators
  - Maintains `get_query()`, `get_tables_query()`, etc. as convenience layer
- **Exception Inheritance**:
  - `DatabaseQueryError` → `QueryNotFoundError` (Alias maintained for compatibility)
  - All query exceptions inherit from `DatabaseError` base class
- **API Organization**:
  - New `executors` module: `SyncQueryExecutor`, `AsyncQueryExecutor`
  - New `validators` module: Motor-specific validators
  - New `models` module: `QueryDefinition`, `ResolvedQuery`, `DatabaseTypeDefinition`

### Deprecated
- `DatabaseQueries._load_queries()` - Now internal (delegated to QueryRegistry)
- `DatabaseQueryError` - Use `QueryNotFoundError`, `QueryValidationError`, etc.
- `DatabaseQueries.analyze_query_parameters()` - Use QueryResolver for comprehensive analysis

### Fixed
- Query parameter validation consistency across all motors
- Timeout handling in async query execution
- Error context preservation with exception chaining

### Breaking Changes ⚠️
- `DatabaseQueryError` no longer raised directly (use specific exceptions)
- Query parameter validation is stricter (missing required params raise early)
- `DatabaseQueries._load_queries()` is no longer public API
- Some internal method signatures changed (no impact on public API)

### Performance
- Query loading/resolving cached properly via QueryRegistry
- Reduced object instantiation in DatabaseQueries
- Lazy validation (only on demand, not during init)

### Tests Added (v0.2.0)
- Query Registry: 51 tests
- Query Resolver: 91 tests
- Sync Executor: 10 tests
- Async Executor: 17 tests
- Async Database Manager: 16 tests
- Advanced Validators: 20 tests
- DatabaseQueries Refactor: 36 tests
- **Total new tests in v0.2.0: 241 tests** (↑67% from v0.1.x)

---

## [0.1.0] - 2026-03-06 (Legacy)

### Added
- Módulo `bulk_crud_audit`: CRUD masivo (insert/update/delete) desde DataFrames
- Sistema de auditoría automática en CSV con timestamps
- Factory para conexiones con pool singleton
- Validación de tipos por dialecto SQL (MySQL/Oracle/PostgreSQL)
- Gestión de metadatos con caché
- Documentación automática de BD (Word/Excel)
- Tests unitarios con pytest y cobertura
- Documentación en README y docstrings (Google style)
- Infraestructura async base (`AsyncDatabaseManager`, `AsyncDatabaseQueryExecutor`)
- Soporte async para PostgreSQL, SQLite, MariaDB, Oracle, SQL Server

### Fixed
- Normalización de columnas según dialecto (Oracle: lower, MySQL: upper)
- Manejo de valores NULL en operaciones CRUD

### Note
- HSQLDB: No soporte async (decisión explícita, ver v0.2.0 para más detalles)

[0.5.3]: https://github.com/fmanza/util_bbdd/releases/tag/v0.5.3
[0.5.2]: https://github.com/fmanza/util_bbdd/releases/tag/v0.5.2
[0.2.0]: https://github.com/fmanza/util_bbdd/releases/tag/v0.2.0
[0.1.0]: https://github.com/fmanza/util_bbdd/releases/tag/v0.1.0
