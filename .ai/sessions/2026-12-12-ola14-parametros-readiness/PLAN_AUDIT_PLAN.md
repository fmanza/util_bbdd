# PLAN + AUDIT_PLAN — Ola 14: parámetros de conexión normalizados y readiness ampliado → util_bbdd 8.0.0

- Fecha: 2026-12-12 · Base: `develop` `9837d594` (util_bbdd 7.2.1, tag `v7.2.1`) · Rama de IMPLEMENT:
  `feat/ola14-parametros-readiness`.
- Flujo: `new_feature` (PLAN → AUDIT_PLAN → IMPLEMENT → AUDIT_CODE → VERSION). Versión **MAJOR**: se rompe la API
  de parámetros de conexión a propósito (D16-1, D16-2 aprobadas en la web).
- Fuente (util_bbdd_web, solo lectura): `.ai/sessions/2026-12-12-parametros-readiness/PLAN.md` §2, §3.1–§3.3, §4
  (G77–G82), §5 «Entrega B» y AUDIT_PLAN.
- Estado: **PLAN + AUDIT_PLAN; pendiente de aprobación** (decisiones D14-1 a D14-8 de §8). No se ha tocado `src/`.

---

## 0. Resumen

| Fase | Commit | Huecos | Qué deja hecho |
|---|---|---|---|
| U-14.1 | `feat(connection)!: catálogo tipado de parámetros por motor` | G78 | `get_connection_spec`, `ConnectionSpec.validate`, `data/connection_spec.json`, textos es/en; `connection_params` sale de `database_types.json` |
| U-14.2 | `feat(connection)!: vocabulario común de parámetros y migrate_conn_params` | G77, G79 | Nombres canónicos en las `*Config`, `tls_mode`, timeouts, `driver`, pool del Engine en todos los motores de servidor; `CONNECTION_PARAM_RENAMED`/`_REMOVED`; `migrate_conn_params` |
| U-14.3 | `feat(connection): readiness en el idioma pedido y error_code` | G80 | `locale` en `get_engine_readiness`/`assess`; `error_code` + `error_params` |
| U-14.4 | `feat(connection): categorías, propósitos y comprobaciones de escritura del readiness` | G81 | `category`, `purposes`, registro de comprobaciones, `purpose=`; comprobaciones nuevas de §5 |
| U-14.5 | `feat(connection): readiness_catalog` | G82 | Catálogo estático localizado, sin conexión |
| U-14.6 | `docs: guía de migración a 8.0.0 (parámetros de conexión)` | — | `docs/guides/api_8_0_migration.md`, guías de conexión, `error_codes.md`, `zensical.toml` |
| — | `release: v8.0.0 - parámetros de conexión normalizados y readiness ampliado` | — | `/version-closure` |

Orden U-14.1 → U-14.2 no se invierte: el spec es la fuente única de nombres, y U-14.2 cambia los nombres *dentro* del
spec ya montado (un solo sitio que tocar). U-14.1 se entrega con los nombres de hoy para que su commit sea
verificable por sí solo.

---

## 1. Code reality check (util_bbdd 7.2.1)

| Tema | Lo que hay hoy | Dónde |
|---|---|---|
| Claves aceptadas | Campos de `<Motor>ConnectionConfig` + `<Motor>PoolConfig` + `close_timeout` (+ `encoding` en Oracle, aceptado e ignorado) | `connection/params.py:31-79` (`_CONFIG_CLASSES`, `_EXTRA_KEYS`, `allowed_keys`) |
| Catálogo | `database_types.json` → `connection_params` (`required`, `optional[]`, `kinds`); lo leen `_drivers/validator.py:196-232`, `builder._with_declared_optionals` (`builder.py:78-95`), `ConnectionParamsManager.param_kinds` (`params.py:84-110`) y los managers (`get_required_params`/`get_optional_params`/`get_db_info`: `sync_mgr.py:761-807`, `async_mgr.py:557-585`) | — |
| Valores por defecto | Solo en las `*Config` (dataclasses); `builder._default()` los lee de ahí | `builder.py:26-32`, `config.py` |
| Reglas | Validación imperativa repartida: `_build_*_params` (requeridos), `from_params` (tipos, rangos, opciones), Oracle `CONNECTION_ORACLE_SERVICE_MISSING` en dos sitios | `builder.py:98-236`, `config.py:155-892` |
| Alias de entrada | `filepath` → `database` (SQLite); `dbname` (PostgreSQL) se envía **además** de `database` al driver; `database` en Oracle = `service_name` | `params.py:173-186`, `config.py:502-503`, `oracle/_dsn.py:27` |
| Engine | `create_engine(..., creator=ConnectionFactory.create_connection)` en MariaDB, MySQL, Oracle, PostgreSQL y SQL Server: TLS, timeouts y demás pasan por las mismas `*Config` que los managers | `factory/sqlalchemy_engine_factory.py:20-53` |
| Pool del Engine | `pool_size`/`max_overflow`/`pool_timeout`/`pool_recycle` de `conn_params` con defaults 5/10/30/3600, en todos los motores de servidor | `factory/_pool_policy.py` |
| Hueco nuevo | **PostgreSQL, Oracle y MariaDB rechazan `max_overflow`/`pool_recycle`** (no son campo de su `PoolConfig`), así que no se puede ajustar el pool del Engine que usan la carga y el volcado paralelos; SQL Server rechaza `pool_recycle` | `config.py:261-290, 521-550, 641-662, 752-781` |
| Capas (Regla #6) | `connection` = capa 4, `metadata` = capa 5, `managers`/`bulk` = 6, `doc`/`dump` = 7: **`connection` no puede importar `metadata/facts.py`** | `scripts/gen_arquitectura_capas.py:43-51` |
| Readiness | `EngineReadinessAdvisor` (Strategy por motor, `_VALIDATORS`); `AdvisoryFinding(level, param, current, recommendation, code, params)`; `EngineReadinessReport(db_type, findings, checked_at, dynamic, supported, error)` | `connection/performance_advisor.py:46-86`, `connection/_advisory.py:40-111` |
| Readiness: textos | `recommendation` siempre en español (`advice()` con `_ES`); `recommendation_in(Translator)` exige el `Translator` privado; `error` con 5 textos fijos en español; algunos `current` también en español («(parámetros de cursor, no verificables en conn_params)») | `_advisory.py:16, 58-79`; `performance_advisor.py:181, 192, 245, 387, 431, 436`; `managers/async_mgr.py:696`; `oracle/_variables.py:69-75` |
| Readiness: SQL | Variables del servidor dentro de los validadores (`SHOW`, `PRAGMA`, `sys.configurations`, `sys.databases`, `v$parameter`), con listas blancas | `postgresql/_variables.py:23-34, 283-297`, `mariadb/_variables.py:78`, `sqlserver/_variables.py:172-182`, `oracle/_variables.py:174-191`, `sqlite/_variables.py:14-175` |
| Hechos ya en `metadata/facts.py` | `can_create_temp_tables` (PG), `temp_tables_privilege` (PG + MySQL/MariaDB, con `None` = no verificable), `compatibility_level` (SQL Server) | `metadata/facts.py:89-124` |
| MySQL: ya comprobado | `max_allowed_packet` e `innodb_buffer_pool_size` frente a `MySQLOptimalConfig` (perfil `dev`: 16 MiB / 256 MiB). El docstring dice «256 MB (default en MySQL)»: el valor por defecto real es 128 MiB (ver §2) | `mariadb/_readiness.py:162-185`, `mariadb/_config.py:36-59` |
| Consumidores del readiness | `doc` (sección «Condiciones del motor», ya usa `recommendation_in` con su idioma), `audit/readiness.py` (Excel de `bulk`/`dump`, contrato estructural), `BulkCrud.report_once` | `audit/readiness.py:69-70` |
| Uso de nombres viejos | `sql_server_driver` en 15 módulos de `src/` (managers, factories, `_drivers/driver_validator.py`); `oracle_thick_mode` en 7; `sslmode` en 6; tests: ~80 ficheros con algún nombre viejo | `grep` del 2026-12-12 |

---

## 2. Verificaciones (los «PENDIENTE DE VERIFICAR» de la web)

| Punto | Resultado | Evidencia |
|---|---|---|
| `timeout` de SQL Server (P5) | **Es el tiempo máximo de las consultas** con pymssql (`timeout: query timeout in seconds, default 0`). Con pyodbc **no se aplica** (se pasa `timeout=login_timeout` a `pyodbc.connect`, que es el de conexión). Además, con pymssql **`login_timeout` se descarta** (`params.pop("login_timeout")`), así que pymssql usa su valor por defecto de 60 s aunque el usuario ponga 20. → `timeout` = `query_timeout`, `login_timeout` = `connect_timeout`; en 8.0 se aplican los dos con los dos drivers (pyodbc: `Connection.timeout` tras conectar) | `pymssql.connect.__doc__` (pymssql 2.4.7 del venv); `connection/sqlserver/connection_sqlserver.py:90-108, 205-208` |
| TLS de python-oracledb (26.2.0 en el venv) | Thin: `protocol=tcps` **siempre valida** el certificado contra el almacén del sistema o `wallet_location` (directorio con `ewallet.pem`, no un fichero de CA); `ssl_server_dn_match=True` por defecto (nombre de host o `ssl_server_cert_dn`). «Cifrar sin validar» solo con un `ssl_context` propio, y solo en Thin. → Oracle admite `disable`, `verify-ca` (`ssl_server_dn_match=False`) y `verify-full`; **no** `prefer` ni `require`. `tls_ca` en Thin vía `ssl_context` con `cafile` (**a confirmar en el banco**, §6 U-14.2); en Thick lo manda `sqlnet.ora` → `tls_ca` no aplica (`applies_when oracle_client_mode=thin`). `tls_cert`/`tls_key` (TLS mutuo) fuera: en Oracle va por wallet | `oracledb.ConnectParams.__init__.__doc__` (`ssl_server_dn_match`, `wallet_location`, `ssl_context`, `tcp_connect_timeout`) |
| `max_allowed_packet` | **MySQL 8.4: 64 MiB** (67 108 864). **MariaDB 11.4: 16 MiB** (16 777 216). También: `innodb_buffer_pool_size` 128 MiB en los dos; `innodb_lock_wait_timeout` 50; `net_read/write_timeout` 30/60; `wait_timeout` 28 800; `sql_mode` con `STRICT_TRANS_TABLES` en los dos; `character_set_server` `utf8mb4` (MySQL) / `latin1` (MariaDB compilado; la imagen Docker lo cambia por configuración) | `mysqld --no-defaults --verbose --help` en las imágenes `mysql:8.4` y `mariadb:11.4` del banco |
| Umbrales en el banco | El banco fuerza `--max-allowed-packet=64M` e `--innodb-buffer-pool-size=512M` (no sirve para leer defaults: por eso se leyeron de las imágenes). Los contenedores **no** están levantados hoy: los umbrales de SQL Server y Oracle (log, `NLS_*`, `MAX_STRING_SIZE`, cuota) se leen al inicio de U-14.4 con `docker compose -f docker-compose.bench.yml up -d` y se anotan en TRACEABILITY antes de fijarlos; sin umbral defendible → INFO | `docker-compose.bench.yml:49-130` |
| TLS de PyMySQL (MySQL) | Con `ssl_ca` y **sin** `ssl_verify_cert`, PyMySQL cifra **sin validar** (`verify_mode=False` → `CERT_NONE`, `check_hostname=False`). Solo `ssl_verify_identity=True` valida CA + nombre | `pymysql.connections.Connection.__init__` y `_create_ssl_ctx` del venv |
| TLS de MariaDB | Connector/Python 1.1.14 (sync) valida la CA pero **no el hostname**; aiomysql (async) valida los dos; con `ssl_ca` sin `ssl_verify_cert` la librería ya fuerza la validación | `config.py:218-238`; `tests/integration/test_mariadb_tls_own_ca.py:10, 84-110` |

Consecuencia: el mapa TLS de U-14.2 traduce **el comportamiento efectivo de hoy**, no el nombre del parámetro (§3.3).

---

## 3. Diseño

### 3.1 API nueva (`util_bbdd.connection`)

```python
from util_bbdd.connection import get_connection_spec, migrate_conn_params, readiness_catalog

spec = get_connection_spec("oracle", locale="en")        # ConnectionSpec, inmutable, cacheado por (db_type, locale)
spec.groups      # tuple[ParamGroup(code, label)]          orden fijo: target, auth, tls, timeouts, driver, pool, advanced
spec.params      # tuple[ConnectionParamSpec, ...]
spec.rules       # tuple[ParamRule(kind, params, when), ...]   kind: "one_of" | "requires" | "applies_when"
spec.param("tls_mode")                                   # ConnectionParamSpec | KeyError
spec.validate({"user": "u", "password": "p", "host": "db"})
# -> tuple[ParamIssue(code="CONNECTION_PARAMS_ONE_OF", params={"params": ["service_name", "sid", "dsn"]}), ...]

migrate_conn_params("sqlserver", {"sql_server_driver": "pyodbc", "encryption": "mandatory", "trust_cert": True})
# -> MigratedParams(params={"driver": "pyodbc", "tls_mode": "require"},
#                   renamed=(("encryption", "tls_mode"), ("sql_server_driver", "driver"), ("trust_cert", "tls_mode")),
#                   dropped=(), notes=())
```

| Tipo (`@dataclass(frozen=True, slots=True)`) | Campos |
|---|---|
| `ParamGroup` | `code: GroupCode`, `label: str` |
| `ConnectionParamSpec` | `name`, `group`, `level: Literal["basic", "advanced"]`, `type: Literal["str", "int", "float", "bool", "enum", "dict"]`, `required: bool`, `default: object \| None`, `options: tuple[ParamOption(value, label), ...]`, `unit: Literal["s", "connections"] \| None`, `min`, `max`, `kind: ParamKind`, `label`, `help` |
| `ParamRule` | `kind`, `params: tuple[str, ...]`, `when: Mapping[str, object]` (solo `applies_when`/`requires`: `{"driver": "pyodbc"}`) |
| `ParamIssue` | `code: str`, `params: Mapping[str, object]` (mismos `code` que las excepciones de hoy; §3.4) |
| `MigratedParams` | `params: dict[str, object]`, `renamed: tuple[tuple[str, str], ...]`, `dropped: tuple[str, ...]`, `notes: tuple[ParamIssue, ...]` (D14-3) |

- **Datos**: `src/util_bbdd/data/connection_spec.json` (estructura y reglas, sin textos) + `data/i18n/{es,en}/connection.json`
  (`group.<code>`, `param.<name>.label`, `param.<name>.help`, `param.<db_type>.<name>.help` si un motor necesita otra
  ayuda, `option.<name>.<value>`). `connection_params` **desaparece** de `database_types.json` y de
  `get_db_type_info_static()` (D16-1 de la web).
- **Una fuente de verdad**: el spec declara nombres y reglas; los **defaults siguen en las `*Config`** y el spec los toma
  de ahí al cargarse (no se duplican en el JSON). Tests de coherencia: conjunto de parámetros del spec ==
  `allowed_keys(db_type)`; cada `default` == default del campo; cada `options` == valores que acepta `from_params`.
- **`validate` es la única puerta**: `ConnectionParamsManager.prepare_and_validate` y `build_conn_params` llaman a
  `spec.validate(params)` y lanzan `InvalidArgumentError(code, params)` con el **primer** issue (el mensaje lleva todos
  los `code` en `params["issues"]`); las `from_params` dejan de validar requeridos y reglas (siguen convirtiendo tipos
  y validando formatos propios: `schema` de PostgreSQL, `init_command` de MariaDB, `charset`).
- `validate` no conecta, no lee ficheros y no resuelve DNS (`tls_ca` solo se comprueba como texto no vacío).
- `ConnectionParamsManager.param_kinds`/`param_kind`/`redact_secrets` se conservan (misma firma) leyendo `kind` del
  spec. `_drivers/validator.py` deja de leer `connection_params` (capa 2 no puede ver el spec, capa 4).
- Managers: `get_required_params()`/`get_optional_params()` **se retiran** y `get_db_info()` pierde
  `required_params`/`optional_params` (D14-6): el sustituto es `get_connection_spec(db_type)`.

### 3.2 Vocabulario canónico y mapa de renombrado (U-14.2)

Grupos y parámetros por motor (`·` = no aplica; *cursiva* = `level="advanced"`):

| Grupo | Parámetro | PG | MySQL | MariaDB | SQL Server | Oracle | SQLite | HSQLDB |
|---|---|---|---|---|---|---|---|---|
| target | `host` · `port` | ✓ | ✓ | ✓ | ✓ | ✓ (one_of) | · | · |
| target | `database` | ✓ | ✓ | ✓ | ✓ | · | ✓ ruta (`path`) | · |
| target | `service_name` · `sid` · `dsn` | · | · | · | · | ✓ `one_of` | · | · |
| target | `schema` | ✓ | · | · | ✓ | ✓ | · | ✓ |
| target | `jdbc_url` · `jdbc_jar` | · | · | · | · | · | · | ✓ |
| auth | `user` · `password` | ✓ | ✓ | ✓ | ✓ | ✓ | · | ✓ (`password` opcional) |
| tls | `tls_mode` | ✓ | ✓ | ✓ | ✓ | ✓ | · | · |
| tls | `tls_ca` | ✓ | ✓ | ✓ | · | ✓ thin | · | · |
| tls | `tls_cert` · `tls_key` | ✓ | ✓ | ✓ | · | · | · | · |
| timeouts | `connect_timeout` | ✓ | ✓ | ✓ | ✓ | ✓ (nuevo) | · | · |
| timeouts | `query_timeout` | ✓ (nuevo) | · | · | ✓ | ✓ (nuevo) | · | · |
| timeouts | `lock_timeout` | ✓ (nuevo) | · | · | · | · | ✓ | · |
| driver | `driver` | · | · | · | ✓ `pymssql`\|`pyodbc` | · | · | · |
| driver | `odbc_driver` | · | · | · | ✓ `applies_when driver=pyodbc` | · | · | · |
| driver | `oracle_client_mode` · `oracle_client_path` | · | · | · | · | ✓ (`path` `requires` `thick`) | · | · |
| driver | *`jdbc_driver`* | · | · | · | · | · | · | ✓ |
| pool | `pool_size` · `max_overflow` · `pool_timeout` · `pool_recycle` | ✓ | ✓ | ✓ | ✓ | ✓ | · | · |
| advanced | *`close_timeout`* | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| advanced | *`application_name`*, *`keepalives`*, *`max_idle`* | ✓ | · | · | · | · | · | · |
| advanced | *`read_timeout`*, *`write_timeout`*, *`charset`*, *`autocommit`*, *`unix_socket`* (`path`), *`catalog_charset_mode`* | · | ✓ | ✓ | · | · | · | · |
| advanced | *`init_command`* (`blocked`) | · | · | ✓ | · | · | · | · |
| advanced | *`charset`* (`applies_when driver=pymssql`), *`use_mars`* | · | · | · | ✓ | · | · | · |
| advanced | *`isolation_level`* | · | · | · | · | · | ✓ | · |
| advanced | *`connection_properties`* | · | · | · | · | · | · | ✓ |

`kind` de cada canónico (test: ningún parámetro sin `kind`, falla cerrado): `password` → `secret`; `host`, `dsn`,
`jdbc_url` → `host`; `port` → `port`; `tls_ca`, `tls_cert`, `tls_key`, `oracle_client_path`, `unix_socket`,
`jdbc_jar`, `database` de SQLite → `path`; `init_command` → `blocked`; el resto `plain`.

**Mapa de `migrate_conn_params`** (determinista: se recorre en el orden de esta tabla; si el nombre nuevo ya viene en
`params`, **gana el nuevo** y el viejo va a `dropped` con una `note` `CONNECTION_PARAM_CONFLICT`):

| Motor | Viejo → nuevo | Conversión de valor |
|---|---|---|
| PostgreSQL | `dbname` → `database` | igual (si los dos, `database`) |
| PostgreSQL | `sslmode` → `tls_mode` | igual; `allow` → `prefer` (más estricto) |
| PostgreSQL | retirados: `options`, `fallback_application_name`, `tcp_keepalives_idle`, `tcp_keepalives_interval`, `tcp_keepalives_count`, `target_session_attrs` | a `dropped` |
| MySQL | `ssl_ca`/`ssl_cert`/`ssl_key` → `tls_ca`/`tls_cert`/`tls_key`; `ssl_verify_cert` + `ssl_verify_identity` → `tls_mode` | §3.3 |
| MariaDB | `ssl` + `ssl_*` + `ssl_verify_cert` → `tls_mode` + `tls_*` | §3.3 |
| MariaDB | retirado: `pool_name` | a `dropped` |
| SQL Server | `login_timeout` → `connect_timeout`; `timeout` → `query_timeout`; `sql_server_driver` → `driver`; `driver_name` → `odbc_driver` (solo si `driver=pyodbc`; con pymssql, a `dropped`); `encryption` + `trust_cert` → `tls_mode` | §3.3 |
| SQL Server | retirado: `as_dict` | a `dropped` |
| Oracle | `database` → `service_name` (si no hay `service_name`; si lo hay, `dropped` + `CONNECTION_PARAM_CONFLICT`); `protocol` → `tls_mode`; `oracle_thick_mode` → `oracle_client_mode` (`True` → `thick`, `False` → `thin`); `max_lifetime` → `pool_recycle` | §3.3 |
| Oracle | retirado: `encoding` | a `dropped` |
| SQLite | `timeout` → `lock_timeout`; `filepath` → `database` (alias de entrada de hoy) | igual |
| SQLite | retirados: `check_same_thread` (fijo `False`, como hoy por defecto), `cached_statements` (fijo 100), `pool_size` (ya ignorado) | a `dropped` |
| HSQLDB | — (solo se quitan los duplicados `jdbc_url`/`jdbc_jar` de `optional`) | — |

Contrato de `migrate_conn_params`: idempotente (`migrate(migrate(p).params) == migrate(p).params` con `renamed=()`),
no valida (eso es `spec.validate`), no inventa valores (un parámetro ausente sigue ausente), copia los desconocidos tal
cual (los rechazará `validate`), nunca registra valores. El test congelado de la web se escribe contra esta tabla.

Rechazo en tiempo de ejecución (D16-2): un nombre viejo en `conn_params` → `InvalidArgumentError` con
`CONNECTION_PARAM_RENAMED` `{db_type, param, replacement}`; un retirado → `CONNECTION_PARAM_REMOVED` `{db_type, param}`
(D14-2). Los dos antes que `CONNECTION_PARAM_UNKNOWN`, que se queda para lo que nunca existió.

**Semántica nueva de timeouts** (una unidad, segundos, `min=0`, `0` = sin límite):

| Parámetro | PostgreSQL | SQL Server | Oracle | SQLite |
|---|---|---|---|---|
| `connect_timeout` | libpq `connect_timeout` / asyncpg `timeout` (hoy) | pymssql `login_timeout` (**hoy se descarta**), pyodbc/aioodbc `timeout` | `tcp_connect_timeout` (nuevo) | · |
| `query_timeout` | `-c statement_timeout=<ms>` en `options` / `server_settings` (asyncpg) | pymssql `timeout` (hoy); pyodbc `Connection.timeout` (**hoy no se aplica**) | `Connection.call_timeout` en ms (por viaje de ida y vuelta: se documenta) | · |
| `lock_timeout` | `-c lock_timeout=<ms>` | · | · | `timeout` de `sqlite3` (hoy) |

MySQL/MariaDB no ganan `query_timeout`/`lock_timeout` en 8.0 (D14-4): PyMySQL y Connector/Python no tienen un
mecanismo de cliente; haría falta SQL de sesión al conectar (`max_execution_time` solo afecta a `SELECT` en MySQL;
`max_statement_time` es de MariaDB) y `init_command` es `blocked`. Siguen `read_timeout`/`write_timeout` (avanzados).

### 3.3 TLS: `tls_mode` por motor (nunca rebaja la seguridad efectiva)

Modos: `disable` < `prefer` < `require` < `verify-ca` < `verify-full`. Cada motor declara los que puede **cumplir**
(`options` del spec); un modo no admitido → `CONNECTION_TLS_MODE_UNSUPPORTED` `{db_type, driver, value, supported}`.

| Motor (driver) | Modos admitidos | Traducción | Default 8.0 = efectivo de hoy |
|---|---|---|---|
| PostgreSQL (psycopg) | los 5 | `sslmode`, `sslrootcert`, `sslcert`, `sslkey` | `prefer` (default de libpq) |
| PostgreSQL (asyncpg) | los 5 | `ssl=<modo>`; con `tls_ca`/`tls_cert`: `SSLContext` (`check_hostname` solo en `verify-full`) | `prefer` |
| MySQL (PyMySQL, aiomysql) | `disable`, `require`, `verify-ca`, `verify-full` | `SSLContext` propio: `require` `CERT_NONE`; `verify-ca` `CERT_REQUIRED` sin hostname; `verify-full` con hostname | `disable` |
| MariaDB (Connector/Python sync) | `disable`, `require`, `verify-ca` | `ssl=True`, `ssl_verify_cert`, `ssl_ca/cert/key`; `verify-full` → **rechazado** con el driver sync (no comprueba hostname; §2) | `disable` |
| MariaDB (aiomysql async) | los 4 de MySQL | `SSLContext` | `disable` |
| SQL Server (pyodbc/aioodbc) | `disable`, `prefer`, `require`, `verify-full` | `Encrypt=no/no/yes/yes`, `TrustServerCertificate=…/yes/yes/no` | `prefer` (`optional`) |
| SQL Server (pymssql) | `disable`, `prefer`, `require` | `encryption` `off`/(sin enviar)/`require` + la comprobación de sesión cifrada de hoy | `prefer` |
| Oracle (thin) | `disable`, `verify-ca`, `verify-full` | `tcp` / `tcps` + `ssl_server_dn_match=False` / `tcps`; `tls_ca` → `ssl_context(cafile=…)` | `disable` (`tcp`) |
| Oracle (thick) | `disable`, `verify-full` | `tcps`; la validación la manda `sqlnet.ora` | `disable` |

Migración de los parámetros viejos (comportamiento **efectivo** de 7.2.1; un caso que hoy cifra sin validar no se
«sube» en silencio a validar, porque dejaría de conectar, sino que se conserva y se avisa con una `note`):

| Entrada 7.2.1 | Efectivo hoy | `tls_mode` 8.0 | `note` |
|---|---|---|---|
| MySQL `ssl_ca` (sin `ssl_verify_*`) | cifra **sin** validar | `require` + `tls_ca` | `TLS_CA_NOT_VERIFIED` (proponer `verify-ca`) |
| MySQL `ssl_verify_cert=True` | CA | `verify-ca` | — |
| MySQL `ssl_verify_identity=True` | CA + hostname | `verify-full` | — |
| MySQL `ssl_cert`/`ssl_key` solos | cifra sin validar | `require` | — |
| MariaDB `ssl=True` (sin CA) | cifra; Connector/C verifica por huella (MariaDB 11.4) | `require` | — |
| MariaDB `ssl_ca` (sin `ssl_verify_cert`) | CA (sync) / CA + hostname (async) | `verify-ca` | `TLS_ASYNC_HOSTNAME_NOT_REQUIRED` si se usa async (D14-5) |
| MariaDB `ssl_verify_cert=False` | cifra sin validar | `require` | — |
| SQL Server `encryption=off` | sin TLS | `disable` | — |
| SQL Server `optional` (± `trust_cert`) | cifra si el servidor lo ofrece | `prefer` | — |
| SQL Server `mandatory` + `trust_cert=True` | cifra sin validar | `require` | — |
| SQL Server `mandatory`, pyodbc | cifra y valida | `verify-full` | — |
| SQL Server `mandatory`, pymssql | cifra; validación según FreeTDS | `require` | `TLS_VALIDATION_DRIVER_DEFINED` |
| Oracle `protocol=tcps` | cifra y valida (DN/hostname) | `verify-full` | — |
| PostgreSQL `sslmode=allow` | prueba sin TLS primero | `prefer` | — |

### 3.4 Códigos de `ParamIssue` / excepción

Se reutilizan los de hoy (`CONNECTION_PARAM_MISSING`, `_UNKNOWN`, `_INVALID`, `_NOT_INTEGER`, `_NOT_NUMERIC`,
`_NOT_BOOLEAN`, `_BELOW_MINIMUM`, `CONNECTION_INIT_COMMAND_MULTIPLE_STATEMENTS`) y se añaden:
`CONNECTION_PARAM_RENAMED`, `CONNECTION_PARAM_REMOVED`, `CONNECTION_PARAM_ABOVE_MAXIMUM`, `CONNECTION_PARAMS_ONE_OF`
(ninguno o más de uno de `service_name`/`sid`/`dsn`), `CONNECTION_PARAM_REQUIRES` (`tls_key` sin `tls_cert`;
`oracle_client_path` sin `thick`; `tls_*` con `tls_mode=disable`; `tls_ca` con `tls_mode=require` se admite porque es
lo que deja la migración de MySQL, §3.3), `CONNECTION_PARAM_NOT_APPLICABLE`
(`odbc_driver` con `driver=pymssql`) y `CONNECTION_TLS_MODE_UNSUPPORTED`. `CONNECTION_ORACLE_SERVICE_MISSING` pasa a
`CONNECTION_PARAMS_ONE_OF`. Todos documentados en `docs/api/error_codes.md` (el test que lo exige ya existe).

### 3.5 Readiness: idioma y `error_code` (U-14.3)

- `EngineReadinessAdvisor.assess(db_type, conn_params, *, engine=None, locale="es", purpose=None)`,
  `assess_async(...)` y `SyncDatabaseManager/AsyncDatabaseManager.get_engine_readiness(*, locale="es", purpose=None)`:
  cada `AdvisoryFinding.recommendation` sale ya en `locale` (`recommendation_in` con un `Translator` interno);
  `Translator` sigue privado. `locale` inválido → `LOCALE_UNSUPPORTED` (como el resto de la librería).
- `current` deja de llevar frases: los valores que hoy son texto («parámetros de cursor…», «sin permiso») pasan a
  `current=""` + `params` y la frase va a la recomendación traducida.
- `EngineReadinessReport`: `error` → **`error_code: str | None`** + `error_params: Mapping[str, str]` (solo el tipo de
  excepción, como hoy) + `error: str | None` con el texto en `locale` (para logs y quien no traduzca):

| Hoy (`error`) | `error_code` |
|---|---|
| «Sin engine: solo checks estáticos» | `READINESS_STATIC_ONLY` |
| «Sin engine para los checks dinámicos (X)» | `READINESS_NO_ENGINE` `{exception}` |
| «Sin conexión para los checks dinámicos (X)» | `READINESS_NO_CONNECTION` `{exception}` |
| «La verificación del motor no está disponible (no terminó o falló)» | `READINESS_UNAVAILABLE` |
| «No se pudo verificar el motor (X)» | `READINESS_INTERNAL_ERROR` `{exception}` |

### 3.6 Readiness: categorías, propósitos y comprobaciones nuevas (U-14.4)

- **Registro de comprobaciones** (fuente única de U-14.4 y U-14.5): `ReadinessCheck(id, db_types, param, category,
  purposes, dynamic, privilege, min_version)` en `connection/_readiness_checks.py`. Cada hallazgo se crea con
  `finding(check_id, level, current, **params)`, que copia `category`/`purposes` del registro: no se repiten a mano.
  Tests: todo `code` emitido pertenece a una comprobación registrada; toda comprobación tiene `what`/`why` es/en.
- `AdvisoryFinding` gana `check: str`, `category: Literal["connection", "pool", "server", "session", "privileges",
  "storage"]` y `purposes: frozenset[Literal["read", "write", "bulk"]]` (con valor por defecto para no romper a quien
  construya hallazgos: `""`, `"server"`, `frozenset({"read", "write", "bulk"})`). `purpose="write"` filtra los
  hallazgos cuyo `purposes` lo contiene.
- **Privilegios y hechos de catálogo sin romper la Regla #6** (D14-1): `connection` (capa 4) no puede importar
  `metadata` (capa 5). Se define en `connection/_advisory.py` el Protocol `ReadinessFacts` (`temp_tables_privilege()`,
  `compatibility_level()`, `tablespace_quota()`, …, cada uno `-> T | None`, `None` = no verificable) y su
  implementación `metadata/readiness_facts.py` sobre `metadata/facts.py` (SQL nuevo en `metadata/<motor>/…`, ADR-003).
  La inyectan quien está por encima: `managers.get_engine_readiness` y `BulkCrud.report_once` (capa 6). Sin `facts`
  (uso directo del advisor), esas comprobaciones salen como `INFO` `READINESS_CHECK_SKIPPED`. Las **variables del
  servidor y de sesión** (`SHOW`, `PRAGMA`, `sys.configurations`, `v$parameter`, `nls_session_parameters`) siguen en
  los validadores, con lista blanca, como hoy.

| Motor | Comprobación nueva | Cat. | Propósitos | Nivel | Fuente |
|---|---|---|---|---|---|
| PostgreSQL | `transaction_read_only` / `pg_is_in_recovery()` | server | write, bulk | CRITICAL | validador |
| PostgreSQL | privilegio `TEMP` | privileges | bulk | WARNING (UPDATE 2,35× más lento) | facts (`can_create_temp_tables`) |
| PostgreSQL | `max_wal_size` < 4 GB (default 1 GB) | server | bulk | INFO | validador (`SHOW`) |
| PostgreSQL | `statement_timeout`, `lock_timeout`, `idle_in_transaction_session_timeout` ≠ 0 | session | bulk | WARNING | validador |
| PostgreSQL | `server_encoding` ≠ `UTF8`; `DateStyle`/`TimeZone` | session | write, bulk | WARNING / INFO | validador |
| MySQL/MariaDB | `read_only` / `super_read_only` (MySQL) | server | write, bulk | CRITICAL | validador |
| MySQL/MariaDB | `CREATE TEMPORARY TABLES` (con `None` = no verificable por roles) | privileges | bulk | WARNING / INFO | facts (`temp_tables_privilege`) |
| MySQL/MariaDB | `max_allowed_packet` < 16 MiB → WARNING; < 64 MiB → INFO para `bulk` (sustituye al umbral del perfil `dev`) | server | bulk | WARNING / INFO | validador (ya se lee) |
| MySQL/MariaDB | `sql_mode` sin `STRICT_TRANS_TABLES` | session | write, bulk | WARNING (trunca en silencio) | validador |
| MySQL/MariaDB | `character_set_server`/`collation_server` no `utf8mb4` | server | write | INFO | validador |
| MySQL/MariaDB | `net_read_timeout`/`net_write_timeout` < defaults, `wait_timeout` < 600, `innodb_lock_wait_timeout` < 50 | session | bulk | INFO | validador |
| MySQL/MariaDB | `log_bin` activo | server | bulk | INFO | validador |
| SQL Server | `compatibility_level` < 130 (sin `OPENJSON`: recuento y UPDATE rápidos de 7.2.0 desactivados) | server | bulk | WARNING | facts (`compatibility_level`) |
| SQL Server | BD `READ_ONLY` (`DATABASEPROPERTYEX`) | server | write, bulk | CRITICAL | validador |
| SQL Server | log: uso (`sys.dm_db_log_space_usage`) y crecimiento en % con `FULL` | storage | bulk | WARNING / INFO | facts (DMV con `VIEW DATABASE STATE`; sin permiso → INFO con `privilege`) |
| SQL Server | `is_read_committed_snapshot_on` | server | write | INFO | validador |
| Oracle | `open_mode` READ ONLY (`v$database`; sin permiso → INFO) | server | write, bulk | CRITICAL | validador |
| Oracle | `NLS_DATE_FORMAT`, `NLS_TIMESTAMP_FORMAT`, `NLS_NUMERIC_CHARACTERS` de sesión (`nls_session_parameters`, sin privilegios) | session | write, bulk | INFO (WARNING si la fecha no lleva año de 4 cifras) | validador |
| Oracle | `NLS_CHARACTERSET` no `AL32UTF8`; `MAX_STRING_SIZE` | server | write | INFO | validador (`nls_database_parameters`) |
| Oracle | cuota en el tablespace por defecto (`user_users` + `user_ts_quotas`; `UNLIMITED TABLESPACE` → OK) | storage | write, bulk | WARNING (ORA-01536) | facts |
| Oracle | `arraysize/prefetchrows`: se **retira** (no afecta al INSERT; no es de conexión) | — | — | — | — |
| SQLite | `foreign_keys` desactivado | session | write, bulk | INFO | validador (`PRAGMA`) |
| SQLite | `query_only` o fichero de solo lectura | server | write, bulk | CRITICAL | validador |
| Todos (estáticas) | hallazgos de `pool_*` | pool | bulk | — | recategorizadas |

Las estáticas que hoy leen nombres viejos (`sslmode`, `keepalives`, `max_lifetime`, `sql_server_driver`, `use_mars`,
`timeout` de SQLite) se pasan a los canónicos en U-14.2 y sus `code` del catálogo `advisor` se renombran
(`postgresql_sslmode_info` → `postgresql_tls_mode_info`, etc.; lista en la guía de migración).

Coste: ~6–10 consultas de lectura más por informe; objetivo < 1 s por motor con el banco local (se mide en U-14.4).

### 3.7 `readiness_catalog(db_type, *, locale="es")` (U-14.5)

`-> tuple[ReadinessCheckInfo(id, param, category, purposes, dynamic, privilege, what, why), ...]` desde el registro de
§3.6; no conecta ni importa drivers; motor sin comprobaciones (HSQLDB) → `()`; `db_type` desconocido →
`InvalidDatabaseType`. Textos en `advisor.json` (`check.<id>.what`/`.why`) es/en.

---

## 4. Rutas afectadas

| Ruta | Cambio | Fase |
|---|---|---|
| `src/util_bbdd/connection/spec.py` (nuevo) | Tipos, carga y caché del spec, `validate`, `get_connection_spec` | U-14.1 |
| `src/util_bbdd/connection/migrate_params.py` (nuevo) | `migrate_conn_params`, `MigratedParams`, mapa y tabla TLS | U-14.2 |
| `src/util_bbdd/connection/_tls.py` (nuevo) | Traducción `tls_mode` → kwargs/`SSLContext` por driver (una función por motor) | U-14.2 |
| `src/util_bbdd/data/connection_spec.json` (nuevo), `data/i18n/{es,en}/connection.json` (nuevos) | Datos del spec y textos | U-14.1/2 |
| `src/util_bbdd/data/database_types.json` | Fuera `connection_params` | U-14.1 |
| `src/util_bbdd/connection/{config,params,builder,__init__}.py` | Validación por el spec; campos canónicos; `allowed_keys` del spec | U-14.1/2 |
| `src/util_bbdd/connection/{postgresql,mysql,mariadb,sqlserver,oracle,sqlite}/*.py` | Solo donde leen `conn_params` crudos (TLS de asyncpg/aiomysql, `call_timeout`, `Connection.timeout` de pyodbc, `login_timeout` de pymssql) | U-14.2 |
| `src/util_bbdd/factory/{sqlalchemy,async_sqlalchemy}_engine_factory.py`, `managers/{sync_mgr,async_mgr,_manager_lifecycle_sync}.py`, `_drivers/{validator,driver_validator}.py` | `driver`, `oracle_client_mode`; managers sin `get_required/optional_params`; `get_engine_readiness(locale, purpose)` | U-14.1/2/3 |
| `src/util_bbdd/connection/{_advisory,performance_advisor,_readiness_checks}.py` y `*/_variables.py`, `mariadb/_readiness.py` | `locale`, `error_code`, registro, `ReadinessFacts`, comprobaciones nuevas | U-14.3/4/5 |
| `src/util_bbdd/metadata/readiness_facts.py` (nuevo) y `metadata/{postgresql,mysql,sqlserver,oracle}/…` | Hechos de privilegios/catálogo | U-14.4 |
| `src/util_bbdd/bulk/crud.py` | `report_once` inyecta `ReadinessFacts`; `driver_name` → `odbc_driver` | U-14.2/4 |
| `src/util_bbdd/data/i18n/{es,en}/advisor.json` | Códigos renombrados, nuevos, `check.*`, `READINESS_*` | U-14.3/4/5 |
| `tests/…` | §6 | todas |
| `docs/guides/api_8_0_migration.md` (nuevo), `docs/guides/` de conexión por motor, `docs/api/error_codes.md`, `README.md`, `.ai/runtime.md`, `zensical.toml`, `CHANGELOG.md`, `pyproject.toml` | U-14.6 / VERSION | U-14.6 |
| `docs/architecture.md` + `scripts/gen_arquitectura_capas.py` | Solo si cambia algún import entre paquetes (`managers`/`bulk` → `metadata` ya existen: no se espera) | U-14.4 |

---

## 5. Componentes y tipos

Resumidos en §3.1 (spec), §3.3 (TLS), §3.5 (informe) y §3.6–3.7 (registro y catálogo). Ningún tipo nuevo se exporta
desde la raíz (`util_bbdd/__init__.py` sigue con sus 13 puntos de entrada); todos desde `util_bbdd.connection`.

---

## 6. Tests

| Fase | Tests | Fichero |
|---|---|---|
| U-14.1 | Por motor: spec == `allowed_keys`; defaults == `*Config`; `options` == lo que acepta `from_params`; todo parámetro con `kind`, `label`/`help` es/en y grupo válido; `validate` de cada regla (one_of de Oracle, `requires`, `applies_when`, min/max); `prepare_and_validate` y `build_conn_params` dan el mismo `code` que `validate`; caché por `(db_type, locale)`; `connection_params` ya no está en `get_db_type_info_static` | `tests/unit/connection/test_connection_spec.py` (nuevo) + los de `params`/`builder` |
| U-14.2 | `migrate_conn_params`: cada fila de §3.2 y §3.3, idempotencia, conflicto viejo+nuevo, desconocidos intactos, sin valores en logs; rechazo `RENAMED`/`REMOVED` con `replacement`; traducción TLS por driver (kwargs/`SSLContext` esperados); `query_timeout`/`connect_timeout` llegan a cada driver (pymssql `login_timeout` ya no se descarta; pyodbc `Connection.timeout`); pool del Engine aceptado en PG/Oracle/MariaDB/SQL Server | `tests/unit/connection/test_migrate_params.py`, `test_tls_mapping.py` (nuevos) + adaptación de los existentes |
| U-14.2 banco | `tls_mode` en MariaDB con CA propia (`docker-compose.bench-tls.yml`: `require`, `verify-ca`, `verify-full` rechazado en sync, aceptado en async); PostgreSQL `require`; SQL Server `require`/`verify-full` con pyodbc; Oracle `tcps` thin con `tls_ca` (**si el banco de Oracle no tiene TCPS configurado, se marca PENDIENTE y `tls_ca` de Oracle queda fuera de 8.0.0**, D14-8) | `tests/integration/test_tls_modes.py` (nuevo), `test_mariadb_tls_own_ca.py` |
| U-14.3 | `locale="en"` traduce todas las recomendaciones de los 5 validadores; `error_code` en cada camino de error; `LOCALE_UNSUPPORTED`; ningún `current` con texto | `tests/unit/connection/test_performance_advisor*.py` |
| U-14.4 | Cada comprobación nueva con conexión simulada (valores límite); `purpose` filtra; sin `facts` → `READINESS_CHECK_SKIPPED`; registro completo; banco: los 5 motores sin hallazgos CRITICAL con su configuración y duración < 1 s | unit + `tests/integration/test_readiness_engines.py` |
| U-14.5 | Catálogo por motor y locale; sin conexión ni import de drivers; HSQLDB `()` | `tests/unit/connection/test_readiness_catalog.py` (nuevo) |
| Todas | Arquitectura (Regla #6), conformidad de Protocols (`ReadinessFacts` en `test_protocol_conformance.py`), códigos en `error_codes.md` | existentes |

Puerta de cada fase: `ruff check src tests`, `ruff format src tests`, `mypy src tests/unit/test_protocol_conformance.py`,
`pytest` (shell limpio sin URLs del banco), integración del banco cuando la fase toca drivers (U-14.2, U-14.4) y
`zensical build --strict`. Salidas largas a `build/logs/`.

---

# AUDIT_PLAN

## Riesgos funcionales

- **Ruptura deliberada**: todo `conn_params` con nombres viejos deja de funcionar. Mitigación: error con el nombre
  nuevo (`RENAMED`) o con «retirado» (`REMOVED`), `migrate_conn_params` y guía con la tabla completa. La web migra con
  su mapa congelado comparado contra esta función.
- **TLS**: el riesgo real es *subir* la verificación en silencio (deja de conectar) o *bajarla* (inseguro). Se traduce el
  comportamiento efectivo de 7.2.1 (§2 lo verificó en PyMySQL, Connector/Python y pymssql), con `note` cuando el efectivo
  era más débil de lo que el nombre sugería (`ssl_ca` de MySQL). MariaDB async hoy valida hostname: con `verify-ca`
  se conserva ese comportamiento en async (D14-5) para no rebajarlo.
- **Bugs corregidos que cambian comportamiento**: pymssql pasará a respetar `connect_timeout` (antes 60 s fijo) y pyodbc
  a aplicar `query_timeout` (antes ignorado). Una consulta larga con pyodbc que hoy termina podría cortarse si alguien
  tenía `timeout` puesto sin efecto: se avisa en la guía.
- **Valores por defecto que cambian**: ninguno salvo los fijados para SQLite (`check_same_thread=False`,
  `cached_statements=100`, que ya eran los defaults). El pool del Engine sigue con 5/10/30/3600.
- **Readiness**: hallazgos que antes no existían pueden poner en amarillo informes de documentación (`doc`) y la hoja
  del Excel de auditoría; `purposes` permite filtrarlos. `arraysize/prefetchrows` desaparece.
- **Oracle `query_timeout`** = `call_timeout` es por viaje de ida y vuelta, no por sentencia completa: se documenta así
  en `help`; un `executemany` con muchos viajes puede superar el total sin cortar.

## Riesgos técnicos (incluye LSP/ISP)

- **Regla #6**: resuelto con el Protocol `ReadinessFacts` (DIP) en capa 4 e implementación en capa 5, inyectada desde la
  capa 6. Alternativa descartada: SQL de privilegios en `connection/` (rompe ADR-003) o mover el advisor a `managers`
  (rompe a `bulk`/`doc`, que lo usan).
- **LSP**: los cinco validadores siguen cumpliendo `ReadinessValidator`; la firma gana `facts: ReadinessFacts | None`
  con defecto `None` (sustituibles entre sí). `audit/readiness.py` (contrato estructural `ReadinessReportView`) solo
  necesita `recommendation`, que sigue: no se toca su Protocol.
- **ISP**: `ReadinessFacts` pequeño (un método por hecho, todos opcionales en el sentido de devolver `None`); el spec
  expone datos inmutables, no un servicio con estado.
- **Sync/async**: los mismos `*Config` alimentan los dos caminos; la traducción TLS a `SSLContext` (asyncpg, aiomysql,
  PyMySQL, Oracle thin) se centraliza en `connection/_tls.py` para que sync y async no diverjan.
- **Volumen de tests a adaptar** (~80 ficheros con nombres viejos): se hace con un script de un solo uso que aplica
  `migrate_conn_params` a los literales y revisión manual de las aserciones TLS; ningún test se borra para que pase.
- **Caché del spec**: `functools.cache` sobre `(db_type, locale)` con objetos inmutables (sin estado mutable global).
- **Complejidad**: `validate` y la tabla TLS se escriben como datos + funciones pequeñas para no superar C901 12.

## Riesgos de seguridad

- `kind` en todo parámetro canónico (test que falla cerrado): `tls_ca`/`tls_cert`/`tls_key`/`oracle_client_path`/
  `unix_socket`/`jdbc_jar` → `path`; `dsn`/`jdbc_url` → `host`; `password` → `secret`; `init_command` → `blocked`.
- Retirar `options` de PostgreSQL elimina la vía de inyectar `-c` arbitrarios; `query_timeout`/`lock_timeout` se
  validan como enteros ≥ 0 y se escriben con formato fijo (`-c statement_timeout=<int>`), como hoy `schema`.
- `migrate_conn_params`, `validate` y el readiness no registran valores (solo nombres y `code`); `ParamIssue.params`
  nunca lleva el valor de un `secret` (test).
- `SSLContext` propio: `require` desactiva la validación **solo** cuando se pide `require`; ningún camino baja de
  `verify-*` a `CERT_NONE` (test por motor). `VERIFY_X509_STRICT` se trata como hoy hace PyMySQL (certificados
  autogenerados de MySQL).
- El readiness sigue siendo solo lectura (consultas a vistas y variables); los permisos que faltan se informan como
  `privilege`, no se intenta nada que los necesite.

## Simplificaciones posibles

- **Sin `target_mode`** en Oracle (D14-7): la regla `one_of(service_name, sid, dsn)` ya dice qué rellenar; el modo
  elegido se deduce del campo relleno. Guardar un parámetro más solo crearía estados incoherentes
  (`target_mode=sid` con `service_name`).
- Defaults leídos de las `*Config` (no duplicados en el JSON).
- Un solo `validate` para el spec, `build_conn_params` y `prepare_and_validate`.
- `query_timeout`/`lock_timeout` solo donde el driver ya tiene el mecanismo o libpq lo acepta en `options` (sin SQL al
  conectar).

## Fuera de alcance

- `query_timeout`/`lock_timeout` en MySQL/MariaDB (D14-4) y TLS mutuo en Oracle (wallet).
- Multi-host de PostgreSQL; `prefer` en MySQL/MariaDB (los drivers no lo implementan).
- Cambiar nada del servidor desde el readiness; readiness para HSQLDB.
- Cambios en `util_bbdd_web` (Entrega C).

## Veredicto: **GO_CONDICIONAL**

Condiciones: aprobación de D14-1 a D14-8. Las verificaciones del banco que quedan (TLS de Oracle y SQL Server, umbrales
de SQL Server/Oracle) se hacen al inicio de U-14.2 y U-14.4; si alguna no se puede confirmar, la opción afectada queda
fuera de 8.0.0 y se anota, sin inventarla.

---

## 8. Decisiones para el usuario

| # | Decisión | Recomendación |
|---|---|---|
| D14-1 | Cómo lee el readiness (capa 4) los privilegios de `metadata/facts.py` (capa 5) | **Protocol `ReadinessFacts` inyectado** por managers y `BulkCrud`; sin él, `INFO READINESS_CHECK_SKIPPED` |
| D14-2 | Código para los parámetros retirados (sin sustituto) | **`CONNECTION_PARAM_REMOVED`** aparte de `CONNECTION_PARAM_RENAMED` |
| D14-3 | Avisos de la migración que no son renombres ni descartes (TLS efectivo más débil, conflicto viejo+nuevo) | **`MigratedParams.notes`** (campo añadido a `params/renamed/dropped`; no afecta al mapa congelado de la web) |
| D14-4 | `query_timeout`/`lock_timeout` en MySQL/MariaDB | **No en 8.0** (sin mecanismo de cliente; `init_command` es `blocked`); se quedan `read_timeout`/`write_timeout` |
| D14-5 | MariaDB `ssl_ca` → `verify-ca`; el camino async hoy valida además el hostname | **Conservar** la validación de hostname en async con `verify-ca` (no rebajar) y documentarlo; `verify-full` solo async |
| D14-6 | `get_required_params`/`get_optional_params` de los managers y claves de `get_db_info()` | **Retirarlos**; sustituto `get_connection_spec` |
| D14-7 | `target_mode` de Oracle | **No** como parámetro: regla `one_of` |
| D14-8 | `tls_ca` de Oracle (thin, `ssl_context`) si el banco no permite probar TCPS | **Fuera de 8.0.0** hasta probarlo (sin inventar); `tls_mode` de Oracle sí entra |
