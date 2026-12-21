# Guía de Instalación — util_bbdd

## 1. Requisitos Previos

- **Python 3.15+**
- `pip` actualizado: `pip install --upgrade pip`
- Acceso a GitHub: `util_bbdd` no está publicado en PyPI y se instala desde su repositorio
- Driver Python del motor de base de datos que vayas a usar (ver [Paso 3](#3-drivers-por-motor))

## 2. Instalación del Paquete

### Instalación básica

Desde el repositorio, fijando la versión con su tag:

```bash
pip install "util_bbdd @ git+https://github.com/fmanza/util_bbdd.git@v9.0.1"
```

### Extras opcionales

Extras declarados en `pyproject.toml` (se combinan: `util_bbdd[postgresql,analysis]`):

```bash
pip install "util_bbdd[postgresql] @ git+https://github.com/fmanza/util_bbdd.git@v9.0.1"
```

| Extra | Para qué |
|---|---|
| `postgresql` | Drivers PostgreSQL: `psycopg[binary]` + `psycopg-pool` (sync) y `asyncpg` (async) |
| `mariadb` | Drivers MariaDB: `mariadb` (MariaDB Connector/Python, sync) y `aiomysql` (async) |
| `mysql` | Drivers MySQL: `pymysql[rsa]` (sync) y `aiomysql` (async) |
| `oracle`, `sqlserver`, `sqlserver-odbc`, `sqlserver-mssql-python`, `hsqldb`, `sqlite-async` | Drivers del resto de motores (ver [Paso 3](#3-drivers-por-motor)) |
| `migrate` | `sqlglot`: reescribe el SQL de las vistas al dialecto destino en `MigrationPlanner` |
| `analysis` | Grafos de relaciones entre tablas (Graphviz) |
| `analysis-matplotlib` | `MatplotlibRelationshipGraph` (matplotlib + networkx) |
| `doc-svg` | Render de SVG a otros formatos (CairoSVG) |
| `docs` | Construir el sitio de documentación (Zensical + mkdocstrings) |
| `dev` | Toolchain de desarrollo (pytest, ruff, mypy, build) |
| `test-drivers` | Drivers que solo usan los tests (pyodbc, aioodbc, pymssql, `sqlalchemy[asyncio]`) |
| `dev-full` | Entorno de referencia del CI: `dev`, `docs`, los drivers de todos los motores (los de SQL Server, vía `test-drivers`), `migrate`, `analysis` y `analysis-matplotlib` |

!!! note
    La generación de documentación de BD (Word, Excel, HTML/Jinja2, Markdown) **no requiere extra**: `openpyxl`, `python-docx` y `jinja2` forman parte de las dependencias base.

### Modo desarrollo (contribuidores)

```bash
git clone https://github.com/fmanza/util_bbdd.git
cd util_bbdd
python -m venv venv
# Windows:    si PowerShell bloquea el script (política "Restricted" por defecto), ejecuta antes:
#               Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
# Windows:    .\venv\Scripts\Activate.ps1
# Linux/Mac:  source venv/bin/activate
pip install -e ".[dev-full]"
```

`dev-full` es el entorno de referencia (el del CI); además necesita Graphviz del sistema (`dot` en el PATH) y, en
Linux, `libmariadb-dev`. Con solo `.[dev]` unos 95 tests fallan por drivers que faltan y otros se saltan.

### Construir la documentación (Zensical)

El sitio se genera con **Zensical**, el único generador, a partir de **`zensical.toml`** (su formato nativo).
El extra `docs` instala Zensical y mkdocstrings (la referencia de la API):

```bash
pip install -e ".[docs]"
zensical serve            # servidor local en http://localhost:8000
zensical build --strict   # sitio estático en site/ (el mismo comando que el CI)
python scripts/build_docs_zip.py --no-build --in-site   # opcional: ZIP offline dentro de site/
```

!!! note
    Zensical no ejecuta plugins de MkDocs: el ZIP offline lo genera el script, no el build. Ver
    [ZENSICAL.md](https://github.com/fmanza/util_bbdd/blob/main/ZENSICAL.md).

## 3. Drivers por Motor

Los drivers **no se incluyen** en la instalación básica; instálalos con el extra del motor o a mano:

| Motor | Driver sync | Driver async | Comando de instalación |
|---|---|---|---|
| PostgreSQL | `psycopg` 3 + `psycopg-pool` | `asyncpg` | extra `postgresql` (o `pip install "psycopg[binary]" psycopg-pool asyncpg`) |
| MariaDB (`db_type="mariadb"`) | `mariadb` (MariaDB Connector/Python) | `aiomysql` | extra `mariadb` (o `pip install mariadb aiomysql`) |
| MySQL (`db_type="mysql"`) | `pymysql` | `aiomysql` | extra `mysql` (o `pip install "pymysql[rsa]" aiomysql`) |
| SQLite | `sqlite3` (stdlib) | `aiosqlite` | extra `sqlite-async` (o `pip install aiosqlite`); sync incluido en Python |
| Oracle | `oracledb` | `oracledb` | extra `oracle` (o `pip install oracledb`) |
| SQL Server | `pymssql` (por defecto), `pyodbc` o `mssql_python` (9.3.0) | `aioodbc` | extra `sqlserver` (o `pip install pymssql`); con ODBC, extra `sqlserver-odbc` (o `pip install pyodbc aioodbc`) + ODBC Driver for SQL Server del SO; el driver de Microsoft, extra `sqlserver-mssql-python` (o `pip install mssql-python`), sin ODBC Driver aparte |
| HSQLDB | `jaydebeapi` | N/A (sin async) | extra `hsqldb` (o `pip install JayDeBeApi`) + Java 8+ y el JAR de HSQLDB |

## 4. Verificación

Verificación sin servidor externo (SQLite en memoria):

```python
from util_bbdd import SyncDatabaseManager

with SyncDatabaseManager(db_type="sqlite", conn_params={"database": ":memory:"}) as mgr:
    mgr.execute_custom_many("CREATE TABLE test (id INTEGER PRIMARY KEY, val TEXT)")
    tablas = mgr.get_tables()
    print("Instalación correcta. Tablas:", [t.name for t in tablas])
    # → Instalación correcta. Tablas: ['test']
```

Verificación con un motor que requiere servidor (ejemplo PostgreSQL):

```bash
python -c "from util_bbdd import SyncDatabaseManager; m = SyncDatabaseManager('postgresql', {'host':'localhost','port':5432,'user':'postgres','password':'secret','database':'test'}); print('OK:', m.get_tables()); m.close()"
```

## 5. Solución de Problemas

| Error / Síntoma | Causa probable | Solución |
|---|---|---|
| `Módulo psycopg (psycopg3) no disponible` | Driver PostgreSQL no instalado | Extra `postgresql` (o `pip install "psycopg[binary]" psycopg-pool`) |
| `No module named 'mariadb'` | Driver MariaDB no instalado | `pip install mariadb` (requiere MariaDB Connector/C en el sistema) |
| `No module named 'pymysql'` | Driver MySQL no instalado | `pip install "pymysql[rsa]"` |
| `'cryptography' package is required for sha256_password or caching_sha2_password` | MySQL 8 sin TLS necesita `cryptography` para autenticar | `pip install "pymysql[rsa]"` |
| `pyodbc.Error: ('IM002'...)` | ODBC driver de SQL Server no instalado en el SO | Instalar [Microsoft ODBC Driver for SQL Server](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server) |
| `oracledb.DatabaseError: DPY-2014` | Oracle Instant Client no encontrado | Descargar Oracle Instant Client y configurar `oracle_client_path` en `conn_params` |
| `Timeout esperando conexión del pool` | Pool agotado | Aumentar `pool_size` en `conn_params` (`{"pool_size": 20, ...}`); `pool_timeout` limita la espera en los pools sync de PostgreSQL, MySQL, SQL Server y Oracle y en todos los pools async de red (Oracle y async desde el hotfix B2); en MariaDB sync solo afecta al pool del `Engine` de SQLAlchemy, porque `mariadb.ConnectionPool` falla al instante si no hay conexión libre. `max_overflow` amplía el pool nativo sync en MySQL, SQL Server, Oracle y PostgreSQL, y el async en Oracle y PostgreSQL (estos dos desde 9.0.0); en el resto solo afecta al `Engine` ([Guía async](guides/async_guide.md)) |
