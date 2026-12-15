# Verificador de Condiciones del Motor (EngineReadinessAdvisor)

`util_bbdd.connection.EngineReadinessAdvisor` revisa, en modo solo lectura, la configuración de conexión y de pool y los
parámetros del servidor que afectan a las cargas masivas, y devuelve hallazgos (`AdvisoryFinding`) con su nivel y una
recomendación. Desde 8.0.0 cada hallazgo lleva la comprobación que lo emitió (`check`), su categoría y para qué uso
importa; el informe sale en el idioma pedido y `readiness_catalog` describe las comprobaciones sin conectar.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    A[check db_type, conn_params, connection?] --> B{motor}
    B -- mysql / mariadb --> C[checks estáticos + MySQLVariableValidator]
    B -- postgresql / mssql / sqlserver / oracle / sqlite --> D[validador del motor: check_static + check_dynamic]
    B -- otro --> E[lista vacía]
    C & D --> K[hechos del catálogo: privilegios, log, cuota]
    K --> L[classify: check, category, purposes]
    L --> F[hallazgos por severidad descendente]
    F --> G[assess: EngineReadinessReport]
    F --> H[report: un bloque en el LOG]
    H --> I[report_once: una vez por Engine]
    I --> J[engine_report: informe guardado]
```

Los checks **estáticos** usan solo `conn_params` (no conectan). Los **dinámicos** necesitan una conexión y leen
parámetros del servidor. El advisor no cambia nada en el servidor: las recomendaciones son texto para quien administra
el motor.

## 2. Modelo de Datos / Contratos

### API pública

Importación: `from util_bbdd.connection import EngineReadinessAdvisor, EngineReadinessReport, AdvisoryFinding,
ReadinessCheckInfo, readiness_catalog`; hechos del catálogo: `from util_bbdd.metadata.readiness_facts import
CatalogReadinessFacts`.

| Método / atributo | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `check` | `(db_type, conn_params, *, connection=None, facts=None)` | Ejecuta los checks del motor; dinámicos solo con `connection`; `facts` crea los hechos del catálogo sobre ella | `list[AdvisoryFinding]` |
| `assess_async` | `async (db_type, conn_params, *, engine=None, locale="es", purpose=None, facts=None)` | Como `assess`, con un `AsyncEngine`: los dinámicos usan su conexión vía `run_sync` | `EngineReadinessReport` |
| `assess` | `(db_type, conn_params, *, engine=None, locale="es", purpose=None, facts=None)` | `check` con las condiciones de la verificación; `engine` aporta la conexión de los dinámicos; `purpose` deja los hallazgos de ese uso | `EngineReadinessReport` |
| `report` | `(db_type, conn_params, *, connection=None, facts=None)` | `check` y un único mensaje al LOG (WARNING si hay WARNING o CRITICAL; si no, INFO) | `list[AdvisoryFinding]` |
| `report_once` | `(engine, *, facts=None)` | Verifica e informa `engine` solo la primera vez en el proceso y guarda el informe | `bool` (`True` si verificó esta llamada) |
| `engine_report` | `(engine, *, timeout=60.0)` | Informe guardado de `engine`; lo verifica si no lo estaba y espera si otro hilo lo está verificando | `EngineReadinessReport` |
| `describe_engine` | `(engine)` (estático) | `motor · host:puerto/base`, sin usuario ni contraseña | `str` |
| `report_name` | `(db_type)` (estático) | Nombre del motor en los informes: minúsculas y `mssql` → `sqlserver` | `str` |
| `SUPPORTED_DB_TYPES` | `frozenset[str]` | `mysql`, `mariadb`, `postgresql`, `mssql`, `sqlserver`, `oracle`, `sqlite` | — |

`SyncDatabaseManager.get_engine_readiness(*, locale="es", purpose=None)` llama a `assess` con los `conn_params` del
manager, su engine de SQLAlchemy y `facts=CatalogReadinessFacts` ([managers sync](managers_sync.md));
`await AsyncDatabaseManager.get_engine_readiness(...)`, a `assess_async` con su `AsyncEngine`
([managers async](managers_async.md)). `BulkCrud` pasa también los hechos a `report_once`.

`readiness_catalog(db_type, *, locale="es")` → `tuple[ReadinessCheckInfo, ...]`: las comprobaciones del motor en el
orden del registro, sin conectar ni importar drivers. HSQLDB devuelve `()`; un motor desconocido, `InvalidDatabaseType`;
un idioma no soportado, `InvalidArgumentError` (`LOCALE_UNSUPPORTED`).

```python
from util_bbdd.connection import readiness_catalog

for info in readiness_catalog("postgresql", locale="en"):
    print(info.id, info.category, sorted(info.purposes), info.what)
```

### Contrato de entrada

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `db_type` | `str` | Motor; se compara en minúsculas y sin espacios | Un motor fuera de `SUPPORTED_DB_TYPES` no tiene checks |
| `conn_params` | `dict[str, Any]` | Parámetros de conexión y pool (`pool_size`, `pool_timeout`, `autocommit`, `tls_mode`…) | Solo se evalúan las claves presentes que conoce cada motor |
| `connection` | conexión SQLAlchemy | Conexión activa para los checks dinámicos | Opcional |
| `engine` | `sqlalchemy.engine.Engine` | Engine síncrono | `report_once`/`engine_report` leen host, puerto, base y pool de `engine.url` y `engine.pool` |
| `locale` | `str` | Idioma de `recommendation` y `error` (`es`, `en`) | Otro valor: `InvalidArgumentError` (`LOCALE_UNSUPPORTED`) antes de verificar |
| `purpose` | `"read" \| "write" \| "bulk" \| None` | Deja solo los hallazgos que importan para ese uso | Otro valor: `InvalidArgumentError` (`READINESS_PURPOSE_INVALID`) |
| `facts` | `Callable[[Connection], ReadinessFacts]` | Crea los hechos del catálogo (privilegio de tablas temporales, nivel de compatibilidad, log, cuota) sobre la conexión de los dinámicos; normalmente `CatalogReadinessFacts` | Sin él y con conexión, esas comprobaciones salen como INFO `readiness_check_skipped` |

### Contrato de salida

`AdvisoryFinding` (dataclass inmutable):

| Campo | Tipo | Descripción |
|---|---|---|
| `level` | `"OK" \| "INFO" \| "WARNING" \| "CRITICAL"` | Severidad |
| `param` | `str` | Parámetro evaluado |
| `current` | `str` | Valor leído, formateado |
| `recommendation` | `str` | Recomendación en el idioma del informe; vacía en `OK` |
| `code` | `str` | Clave del texto en `data/i18n/<idioma>/advisor.json` (vacía si el texto es libre) |
| `params` | `dict[str, Any]` | Valores de los marcadores del texto |
| `check` | `str` | Comprobación que lo emitió (`familia.param`, p. ej. `postgresql.max_wal_size`, `mysql.read_only` también para MariaDB); el `id` de `readiness_catalog` |
| `category` | `"connection" \| "pool" \| "server" \| "session" \| "privileges" \| "storage"` | Grupo |
| `purposes` | `frozenset["read" \| "write" \| "bulk"]` | Para qué uso importa |

`EngineReadinessReport` (dataclass inmutable) distingue «sin hallazgos» de «no verificado»:

| Campo | Tipo | Descripción |
|---|---|---|
| `db_type` | `str` | Motor verificado, con el nombre de la librería en todos los caminos (`report_name`): SQL Server es siempre `sqlserver`, también desde un engine `mssql` |
| `findings` | `tuple[AdvisoryFinding, ...]` | Hallazgos por severidad descendente |
| `checked_at` | `datetime` | Momento de la verificación, en UTC |
| `dynamic` | `bool` | `True` si hubo conexión y se intentaron los checks dinámicos |
| `supported` | `bool` | `False` si el motor no tiene checks (p. ej. HSQLDB) |
| `error_code` | `str \| None` | Por qué no hubo checks dinámicos: `READINESS_STATIC_ONLY`, `READINESS_NO_ENGINE`, `READINESS_NO_CONNECTION`, `READINESS_UNAVAILABLE` o `READINESS_INTERNAL_ERROR` |
| `error_params` | `dict[str, Any]` | Solo `exception` (el tipo de la excepción, nunca su mensaje) |
| `locale` | `str` | Idioma de los textos |
| `error` | `str \| None` (propiedad) | Texto de `error_code` en `locale` |

`report.in_locale("en")` devuelve el mismo informe con los textos en otro idioma; `report.error_in(translator)`, solo
el motivo.

`ReadinessCheckInfo` (dataclass inmutable): `id`, `param`, `category`, `purposes`, `dynamic` (necesita conexión),
`privilege` (privilegio que necesita la consulta, si no basta con conectar), `min_version`, `what` y `why` (en el idioma
pedido).

### Errores y casos especiales

| Situación | Comportamiento |
|---|---|
| Valor de `conn_params` con tipo inválido (`pool_size="abc"`, `keepalives="quizá"`) | Un CRITICAL para ese parámetro («debe ser entero/booleano/numérico») y se omite solo su check; el resto, también los dinámicos, sigue. Los booleanos aceptan `"true"`/`"false"`, `"yes"`/`"no"`, `"on"`/`"off"` y `1`/`0` |
| Fallo del servidor o del driver al leer un parámetro (`SQLAlchemyError`), o valor del servidor que no se puede interpretar | Se registra en DEBUG y ese check se omite |
| Error interno del advisor o de un validador (de programación) | WARNING con traza («error interno en los checks …»); `check` no lanza. Si falla en los checks dinámicos, se conservan los estáticos |
| Sin conexión en `assess`, `report_once` o `engine_report` | Solo checks estáticos; `dynamic=False` y el motivo en `error_code` |
| `engine_report` cuando otro hilo no termina en `timeout` | Informe vacío con `error_code="READINESS_UNAVAILABLE"`; no lanza |
| Un hecho del catálogo sin permiso (log de SQL Server, tablas temporales) | INFO que explica qué no se pudo leer; el resto sigue |
| Fallo al leer los hechos del catálogo | WARNING en el log y cada comprobación que los usa sale como INFO `readiness_check_skipped` |
| Contraseña en `conn_params` | `report` sustituye `password`, `passwd`, `pwd` y `secret` por `***` antes de escribir |
| `report_once` con el mismo `Engine` | La clave es el objeto, no la URL; `engine.dispose()` no provoca otra verificación. Las referencias son débiles: no retiene el engine |

## 3. Componentes y Clases

| Componente | Responsabilidad |
|---|---|
| `EngineReadinessAdvisor` | Punto de entrada: elige el validador del motor en un registro (Strategy: `motor → validador`), ordena, informa y guarda por engine |
| `AdvisoryFinding` | Un hallazgo |
| `EngineReadinessReport` | Hallazgos y condiciones de la verificación |
| `readiness_catalog`, `ReadinessCheckInfo` | Catálogo estático de las comprobaciones, con textos es/en |
| `connection/_readiness_checks.py` (interno) | Registro único de comprobaciones: `id`, motores, `param`, categoría, propósitos, si es dinámica y privilegio; `classify` copia esos datos a cada hallazgo |
| `metadata.readiness_facts.CatalogReadinessFacts` | Hechos del catálogo: privilegio de tablas temporales (PostgreSQL, MySQL, MariaDB), nivel de compatibilidad y log (SQL Server), cuota del tablespace por defecto (Oracle) |
| `MySQLVariableValidator` | Lectura de variables de MySQL/MariaDB con `SHOW VARIABLES` ([referencia](mysql_variables.md)) |
| `PostgreSQLVariableValidator`, `SQLServerVariableValidator`, `OracleVariableValidator`, `SQLiteVariableValidator` | Checks estáticos (`check_static`) y dinámicos (`check_dynamic`) de cada motor (`util_bbdd.connection.<motor>`); cumplen el Protocol `ReadinessValidator` |
| `MySQLReadinessValidator` | Interno (`connection/mariadb/_readiness.py`): los checks de MySQL/MariaDB con la misma interfaz; lee las variables con `MySQLVariableValidator` |
| `audit.readiness.ReadinessSheetWriter` | Hoja «Condiciones del motor» de los Excel de `bulk` y `dump` ([auditoría bulk](bulk_audit.md), [informe de volcado](dump_reporter.md)) |

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `sqlalchemy` | Conexión y engine | Sí | El módulo no funciona |
| Lectura de parámetros del servidor | MySQL/MariaDB: `SHOW VARIABLES`; PostgreSQL: `SHOW` (lista blanca) y `pg_is_in_recovery()`; SQL Server: `sys.configurations`, `sys.databases`, `DATABASEPROPERTYEX` y `sys.dm_db_log_space_usage` (`VIEW DATABASE STATE`); Oracle: `NLS_SESSION_PARAMETERS`, `NLS_DATABASE_PARAMETERS`, `USER_TS_QUOTAS`, `V$PARAMETER` y `V$DATABASE`; SQLite: `PRAGMA` (lista blanca) | Para los checks dinámicos | Se omiten los checks que no se pueden leer (Oracle comprueba antes el acceso a `V$PARAMETER`; los NLS no lo necesitan) |

## 5. Ejemplos Relacionados

- [Guía: validación de parámetros de rendimiento](../guides/performance_readiness_guide.md) — umbrales por motor,
  `report_once`, `assess` y las hojas de los Excel.
- [Generación de documentación](../examples/database_documentation_generation.md) — sección «Condiciones del motor»
  en Word, Excel y HTML.
- [Verificar las Condiciones del Motor](../examples/engine_readiness_advisor.md) — checks estáticos, informe del
  manager con los dinámicos y motor sin checks, sobre SQLite.
- Documentación funcional: [Condiciones del Motor](../functional/engine_readiness.md).
