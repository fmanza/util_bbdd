# Sistema de Validadores (QueryParameterValidator)

Define la interfaz abstracta `QueryParameterValidator` que todos los validadores de parámetros de query deben implementar, y expone `get_type_validator(db_type)` como punto de entrada para obtener el validador concreto de cada motor. Se importan de `util_bbdd.validators`; `QueryResolver` los usa al resolver una query con nombre.

!!! note "No confundir con `DatabaseTypeValidator`"
    Hasta 2026-09-22 esta clase base se llamaba `DatabaseTypeValidator`; se renombró porque colisionaba con
    `_drivers.validator.DatabaseTypeValidator`, que valida si un `db_type` está soportado (no parámetros de query).

## 1. Arquitectura y Diseño

```mermaid
classDiagram
    class QueryParameterValidator {
        <<abstract>>
        +db_type: str
        +validate_parameters(query_def, params) tuple[bool, list[str]]
    }
    class MariaDBValidator {
        +db_type = "mariadb"
        +validate_parameters(query_def, params)
    }
    class OracleValidator {
        +db_type = "oracle"
        +validate_parameters(query_def, params)
    }
    class PostgreSQLValidator {
        +db_type = "postgresql"
        +validate_parameters(query_def, params)
    }
    class SQLiteValidator {
        +db_type = "sqlite"
        +validate_parameters(query_def, params)
    }
    class HSQLDBValidator {
        +db_type = "hsqldb"
        +validate_parameters(query_def, params)
    }
    class SQLServerValidator {
        +db_type = "sqlserver"
        +validate_parameters(query_def, params)
    }
    class MySQLValidator {
        +db_type = "mysql"
    }
    MariaDBValidator <|-- MySQLValidator
    QueryParameterValidator <|-- MariaDBValidator
    QueryParameterValidator <|-- OracleValidator
    QueryParameterValidator <|-- PostgreSQLValidator
    QueryParameterValidator <|-- SQLiteValidator
    QueryParameterValidator <|-- HSQLDBValidator
    QueryParameterValidator <|-- SQLServerValidator
```

## 2. Modelo de Datos / Contratos

### API pública

#### Clase abstracta `QueryParameterValidator`

| Elemento | Tipo | Descripción |
|---|---|---|
| `db_type` | `str` (atributo de clase) | Identificador del motor que valida |
| `validate_parameters` | `abstractmethod (query_def, params) → tuple[bool, list[str]]` | Valida parámetros y retorna `(is_valid, warnings)` |

#### Función de acceso

| Función | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `get_type_validator` | `(db_type)` | Obtiene el validador concreto para el motor (sin distinguir mayúsculas; una instancia cacheada por motor) | `QueryParameterValidator` |
| `validate_read_only` | `(sql, db_type)` | Comprueba con sqlglot (extra `util_bbdd[migrate]`) que `sql` es una única sentencia de lectura: raíz `SELECT`/`UNION`/`INTERSECT`/`EXCEPT`/subconsulta y ningún nodo que escriba, bloquee, cambie la sesión o ejecute código (desde 7.1.0). Desde 10.2.0 rechaza también los comentarios ejecutables de MySQL y MariaDB (`/*!…*/`, `/*M!…*/`) y, en SQL Server, una segunda sentencia sin `;` (`SELECT 1 DELETE FROM t`). Desde 10.3.0 rechaza también funciones que una transacción de solo lectura no frena (ver [Funciones que rechaza](#funciones-que-rechaza-validate_read_only)). Desde 11.2.1 vale para cualquier `sql_mode` de MySQL y MariaDB y con `standard_conforming_strings` activado o no en PostgreSQL. Es una defensa en la aplicación: no sustituye a un usuario sin permisos de escritura ni a `read_only=True` | `None` |
| `READ_ONLY_DIALECTS` | `dict[str, str]` (constante) | Dialecto de sqlglot por motor que admite `validate_read_only`: todos salvo HSQLDB | — |

### Contrato de entrada

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `query_def` | `QueryDefinition` | Definición de la query con `required_params` | Proporcionado por `QueryRegistry` |
| `params` | `dict[str, Any]` | Parámetros a validar | Puede estar vacío si la query no requiere parámetros |
| `db_type` | `str` | Tipo de motor en `get_type_validator` | Debe coincidir con un motor registrado |

### Contrato de salida

- **`validate_parameters`** — siempre retorna `tuple[bool, list[str]]`:
  - `(True, [])` — validación correcta sin advertencias.
  - `(True, ["aviso..."])` — validación correcta con advertencias no bloqueantes.
  - `(False, ["error..."])` — validación fallida; el `QueryResolver` lanzará `QueryValidationError`.
- **`get_type_validator`** — instancia del validador concreto para el motor indicado.

### Errores y casos especiales

| Error | Cuándo ocurre |
|---|---|
| `InvalidArgumentError` (también `ValueError`; código `VALIDATOR_DB_TYPE_UNSUPPORTED`) | `get_type_validator` con `db_type` no registrado (el mensaje lista los 7 soportados) |
| `InvalidArgumentError` | `validate_read_only` rechaza el SQL; `code`: `SQL_READ_ONLY_ENGINE_UNSUPPORTED` (HSQLDB u otro motor sin dialecto), `SQL_READ_ONLY_PARSE_ERROR`, `SQL_READ_ONLY_SINGLE_STATEMENT`, `SQL_READ_ONLY_NOT_A_QUERY` o `SQL_READ_ONLY_FORBIDDEN_NODE` |
| `DriverNotFoundError` | `validate_read_only` sin sqlglot instalado (`SQL_READ_ONLY_SQLGLOT_MISSING`) |
| `TypeError` | Subclase sin implementar `validate_parameters` al instanciarla |

#### Funciones que rechaza `validate_read_only`

Con `SQL_READ_ONLY_FORBIDDEN_NODE` y el nombre en `params["node"]` (desde 10.3.0; lo marcado con ¹, desde 11.2.1):

| Motor | Qué | Ejemplos |
|---|---|---|
| SQL Server | Orígenes de datos externos | `OPENROWSET`, `OPENQUERY`, `OPENDATASOURCE`; una tabla de otro servidor (`servidor.base.esquema.tabla`)¹, con `LinkedServer` |
| SQL Server | Ficheros del servidor¹ | `sys.dm_os_file_exists`, `sys.dm_os_enumerate_filesystem`, `sys.fn_trace_gettable`, `sys.fn_get_audit_file` |
| Oracle | Enlaces a otra base (`tabla@enlace`)¹, con `DatabaseLink` | `SELECT * FROM t@enlace` |
| SQL Server y Oracle | Secuencias, que avanzan aunque se deshaga la transacción¹ | `NEXT VALUE FOR s`, `s.NEXTVAL` |
| MySQL y MariaDB | Ficheros del servidor¹ | `LOAD_FILE` |
| PostgreSQL | Otras conexiones | `dblink*`, `postgres_fdw_disconnect*` |
| PostgreSQL | Ficheros del servidor | `pg_read_file`, `pg_ls_*dir`, `lo_import`, `lo_export` |
| PostgreSQL | Sesiones, bloqueos, configuración y administración | `pg_terminate_backend`, `pg_advisory_lock`, `set_config`, `pg_switch_wal`, `pg_stat_reset` |
| PostgreSQL | Replicación | `pg_drop_replication_slot`, `pg_logical_slot_get_changes` |
| PostgreSQL | SQL escrito en un texto, donde se escondería cualquiera de las anteriores | `query_to_xml`, `ts_stat`, `crosstab`, `connectby` |

!!! warning "La lista no es completa"
    No incluye las funciones propias de cada base, las de otras extensiones ni las de los demás motores. Tampoco `nextval`,
    `setval` y `lo_create` de PostgreSQL, ni las secuencias de MariaDB, que ya frena `read_only=True`. Con SQL escrito por otras personas hace falta además un usuario sin
    permisos de escritura ni de administración.

En MySQL, MariaDB y PostgreSQL, el final de un texto con una barra invertida ante la comilla depende de la configuración del
servidor. `validate_read_only` lo lee de todas las formas y rechaza la consulta si en alguna hay otra operación. Por eso puede
rechazar una consulta correcta con dos textos como `'it\'s'` si entre ellos queda una palabra como `into` o `update`: escribe la comilla
doble (`'it''s'`) y se admite.

**Contrato crítico:** está prohibido lanzar excepciones dentro de `validate_parameters`. Los errores deben retornarse como `(False, [mensaje])`. Una excepción no controlada en un validador rompe el `QueryResolver`.

## 3. Componentes y Clases

| Clase | Responsabilidad |
|---|---|
| `QueryParameterValidator` | Interfaz abstracta; contrato para todos los validadores |
| `MariaDBValidator` | Reglas de validación específicas para MariaDB |
| `MySQLValidator` | Las de MariaDB (subclase) |
| `OracleValidator` | Reglas de validación específicas para Oracle |
| `PostgreSQLValidator` | Reglas de validación específicas para PostgreSQL |
| `SQLiteValidator` | Reglas de validación específicas para SQLite |
| `HSQLDBValidator` | Reglas de validación específicas para HSQLDB |
| `SQLServerValidator` | Reglas de validación específicas para SQL Server |

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `QueryDefinition` (de `query_system`) | Definición de la query a validar | Sí | Sin `QueryDefinition` no hay nada que validar |

## 5. Ejemplos Relacionados

- [Ejemplo: Patrón de Validadores](../examples/validators_pattern.md) — `get_type_validator`, casos válido, inválido y con avisos, motor no soportado y caché de instancias
