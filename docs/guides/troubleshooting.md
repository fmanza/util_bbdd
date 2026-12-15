# Troubleshooting — util_bbdd

## 1. Objetivo

Diagnosticar y resolver los errores más frecuentes de conexión, pool, drivers y operaciones bulk en `util_bbdd`.

## 2. Requisitos Previos

- `util_bbdd` instalado y el driver del motor configurado (ver [Guía de Instalación](../installation.md))
- Acceso al log de Python habilitado (`logging.basicConfig(level=logging.DEBUG)`) para diagnóstico de errores de pool y conexión

## 3. Pasos

### Habilitar logging de diagnóstico

```python
import logging
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
)
```

### Verificar conexión básica antes de ejecutar operaciones

```python
from util_bbdd import SyncDatabaseManager

try:
    mgr = SyncDatabaseManager("postgresql", conn_params)
    mgr.get_database_version()
    print("Conexión OK")
    mgr.close()
except Exception as e:
    print(f"Error de conexión: {e}")
```

### Aumentar tamaño del pool para errores de concurrencia

Los parámetros de pool van en `conn_params` y dependen del motor (en PostgreSQL no existe `max_overflow`: daría
`ValidationError`; tabla por motor en la [guía async](async_guide.md#paso-3-configurar-el-pool-segun-el-workload)):

```python
manager = SyncDatabaseManager(
    db_type="postgresql",
    conn_params={
        "host": "...", "database": "...", "user": "...", "password": "...",
        "pool_size": 20,
        "pool_timeout": 60,
    },
)
```

## 4. Verificación

```bash
# Verificar que el driver del motor está instalado
python -c "import psycopg; print('psycopg OK')"     # PostgreSQL (psycopg 3; async: asyncpg)
python -c "import mariadb; print('mariadb OK')"      # MariaDB (Connector/Python)
python -c "import pymysql; print('pymysql OK')"      # MySQL
python -c "import pymssql; print('pymssql OK')"      # SQL Server (por defecto; o pyodbc)

# Verificar conectividad básica con util_bbdd
python -c "
from util_bbdd import SyncDatabaseManager
with SyncDatabaseManager('sqlite', {'database': ':memory:'}) as m:
    print('util_bbdd OK:', m.get_tables())
"
```

## 5. Variantes y Solución de Problemas

| Error / Síntoma | Causa probable | Solución |
|---|---|---|
| `PoolTimeoutError` (pool sync de PostgreSQL, MySQL o SQL Server) | Pool agotado durante `pool_timeout` segundos: más hilos que conexiones, o consultas lentas que las retienen | Aumentar `pool_size` o `pool_timeout`; optimizar las consultas lentas. En async no hay error por esperar: limitar con `asyncio.Semaphore(n)` |
| `DatabaseConfigurationError` (con pool) o `ConnectionError` (conexión única) al crear el manager | Servidor no alcanzable, credenciales incorrectas, listener apagado | Verificar host/port/credenciales; probar la conectividad de red con el puerto |
| `TypeError: BulkCrud.__init__() got an unexpected keyword argument 'chunk_size'` (o `ParallelBulkLoader` con `max_workers`, `audit_csv_path`…) | Código escrito para 2.x: desde 3.0.0 las opciones de `BulkCrud` y `ParallelBulkLoader` van en paquetes | Pasar las opciones en su paquete, p. ej. `BulkCrud(engine, batch=BatchOptions(chunk_size=5_000))`; tabla de equivalencias en [Migración a la API 3.0](api_3_0_migration.md) |
| `InvalidDatabaseType` | `db_type` escrito incorrectamente | Usar exactamente: `mariadb`, `mysql`, `oracle`, `postgresql`, `sqlite`, `hsqldb`, `sqlserver` |
| `No module named 'psycopg'` | Driver no instalado en el entorno virtual activo | Instalar el extra `postgresql` en el entorno virtual correcto: `pip install "util_bbdd[postgresql] @ git+https://github.com/fmanza/util_bbdd.git@v8.0.0"` (los managers usan psycopg 3, no `psycopg2`) |
| `CERT_E_CN_NO_MATCH` con `tls_mode="verify-ca"` en MariaDB sync | El hostname de conexión no figura en el certificado. MariaDB Connector/Python no tiene `ssl_verify_identity`: verifica CA y hostname a la vez (límite del driver) | Conectar con un nombre o IP que esté en el certificado (ver [Guía: Conexión § TLS](connection_guide.md#tls-tls_mode)) |
| `CONNECTION_TLS_MODE_UNSUPPORTED` | El driver no cumple ese `tls_mode` (`verify-full` con MariaDB sync o pymssql) | Un modo de `supported`, o `driver="pyodbc"` en SQL Server (ver [Guía: Conexión § TLS](connection_guide.md#tls-tls_mode)) |
| `CONNECTION_PARAM_RENAMED` / `CONNECTION_PARAM_REMOVED` | `conn_params` con nombres de 7.x | `migrate_conn_params` (ver [Migración a la API 8.0](api_8_0_migration.md)) |
| `pyodbc.Error: ('IM002'...)` SQL Server | ODBC driver nativo no instalado en el SO | Instalar Microsoft ODBC Driver for SQL Server (ver installation.md) |
| `Lost connection to server` MariaDB bulk | `max_allowed_packet` del servidor es insuficiente | Reducir el tamaño de lote a 500 (`BulkCrud(engine, batch=BatchOptions(chunk_size=500))`; en el volcado, `DumpConfig(chunk_size=500)`) o aumentar `max_allowed_packet` en el servidor |
| `Server has gone away` MariaDB | Conexión ociosa cerrada por el servidor | Usar `SyncDatabaseManager.get_sqlalchemy_engine()` que incluye `pool_pre_ping=True` |
| `UnicodeDecodeError: 'latin1' codec can't decode...` MariaDB | Servidor configurado en `latin1` pero cliente intenta leer UTF-8 de `information_schema` | Verificar `init_command` (por defecto `SET NAMES utf8mb4`) en `conn_params` (ver [Guía: Conexión § 6](connection_guide.md#6-parametros-especiales-de-mariadb-init_command-y-encoding_errors)); activo por defecto desde v0.35.0 |
| `PythonFinalizationError` al cerrar | Conexiones no cerradas explícitamente | Usar `with SyncDatabaseManager(...) as m:` o llamar `manager.close()` explícitamente |
| `InterfaceError: Lost connection` durante INSERT MariaDB | `chunk_size` demasiado alto para columnas TEXT/JSON extensas | Reducir el tamaño de lote a 100–500 para tablas con columnas `TEXT`, `BLOB` o `JSON` (`BatchOptions(chunk_size=…)` en `BulkCrud`; `DumpConfig(chunk_size=…)` en el volcado) |
| `graphviz.ExecutableNotFound` al generar grafos | Binarios de Graphviz (`dot`) no en el PATH | Instalar Graphviz del sistema (`apt install graphviz` / `brew install graphviz`) |
| `ImportError` al crear `GraphvizRelationshipGraphExt` | Falta el paquete `graphviz` de Python | Instalar el extra `analysis`. Para diagramas sin Graphviz, la documentación Markdown usa `MermaidRelationshipGraph` |
| El sitio de la documentación Markdown muestra el texto `erDiagram` en lugar del diagrama | Sin Internet: Zensical carga Mermaid de `unpkg.com` | `imprimir["markdown"]["mermaid_js"]` con un `mermaid.min.js` local (ver [Guía: Documentación Markdown](markdown_documentation_guide.md#33-publicar-con-zensical)) |
| `DocumentationConfigError: markdown.trace_map (...) no es válido` | Errata (`requirement`), sección o tipo incorrectos en el mapa de trazabilidad | El mensaje lista todos los errores con su ruta; campos admitidos: `code`, `functional`, `technical`, `requirements`, `tags`, `notes` y, en tablas, `columns` |
| `DocumentationConfigError: markdown.previous: la generación anterior es de otro motor` | `previous` apunta a la documentación de otro motor | Compara generaciones del mismo motor; entre motores, `SchemaComparator` |
| `ValueError` en `MigrationPlanner.plan(..., table_filter=...)` o `DumpError` con `DumpConfig.table_filter` | Ningún patrón casa con una tabla (ni vista, en la migración) del schema | Revisar los patrones *glob* (`*`, `?`, `[ABC]`; sin distinguir mayúsculas) contra los nombres reales; ver [Migración DDL](ddl_migration_guide.md) y [Volcado](dump_guide.md) |
| `ValueError` al crear `DumpConfig` con `tables` y `table_filter` | Las dos formas de elegir tablas son incompatibles | Usar solo una: lista explícita (`tables`) o patrones (`table_filter`) |
| Aviso `FK_OUTSIDE_FILTER` en el plan de migración y el `ALTER TABLE ... FOREIGN KEY` falla en el destino | La FK apunta a una tabla que el filtro deja fuera y que aún no existe en el destino | Crear antes esa tabla en el destino o incluirla en el filtro (`MigrationPlan.frontier` lista las candidatas) |
| `zensical build` falla con `TypeError: Highlight.__init__() missing 1 required positional argument: 'md'` | `mkdocstrings` antiguo (p. ej. 1.0.4) con `pymdown-extensions` 13 | Reinstalar el extra `docs`, que desde la próxima versión pide `mkdocstrings[python]>=1.0.8`, o `pip install -U "mkdocstrings[python]"` |
