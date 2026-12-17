# Conexiones

`util_bbdd.connection` normaliza los parámetros de conexión (`build_conn_params`) y crea conexiones y pools por motor
(`ConnectionFactory`); `util_bbdd.factory` añade los pools (`PoolFactory`) y los engines SQLAlchemy. Referencia
curada: [Factory de Conexiones](connection_factory.md).

---

## build_conn_params

::: util_bbdd.connection.builder.build_conn_params
    options:
      show_source: false
      heading_level: 3

---

## Catálogo de parámetros y migración desde 7.x (8.0.0)

`get_connection_spec(db_type, *, locale="es")` describe los parámetros de un motor (grupos, tipos, valores por defecto,
reglas) y `ConnectionSpec.validate(conn_params)` los valida sin conectar; `migrate_conn_params(db_type, conn_params)`
traduce los nombres de 7.x a los de 8.0.0. Se importan desde `util_bbdd.connection`. Guía de migración:
[API 8.0](../guides/api_8_0_migration.md).

::: util_bbdd.connection.spec.get_connection_spec
    options:
      show_source: false
      heading_level: 3

::: util_bbdd.connection.spec.ConnectionSpec
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.spec.ConnectionParamSpec
    options:
      show_source: false
      heading_level: 3

::: util_bbdd.connection.spec.ParamIssue
    options:
      show_source: false
      heading_level: 3

::: util_bbdd.connection.migrate_params.migrate_conn_params
    options:
      show_source: false
      heading_level: 3

::: util_bbdd.connection.migrate_params.MigratedParams
    options:
      show_source: false
      heading_level: 3

---

## ConnectionFactory

::: util_bbdd.connection.factory.ConnectionFactory
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## ConnectionParamsManager

::: util_bbdd.connection.params.ConnectionParamsManager
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## PoolFactory

::: util_bbdd.factory.pool_factory.PoolFactory
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## Engines SQLAlchemy

::: util_bbdd.factory.sqlalchemy_engine_factory.SQLAlchemyEngineFactory
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.factory.async_sqlalchemy_engine_factory.AsyncSQLAlchemyEngineFactory
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## Capacidades y drivers por motor (v4.6.0)

`get_engine_capabilities(db_type)` dice qué operaciones admite un motor y `get_driver_status(db_type)` qué drivers
de Python están instalados (sin importarlos). Las dos se importan desde `util_bbdd.connection`.

::: util_bbdd.core.capabilities.get_engine_capabilities
    options:
      show_source: false
      heading_level: 3

::: util_bbdd.core.capabilities.EngineCapabilities
    options:
      show_source: false
      heading_level: 3

::: util_bbdd._drivers.driver_status.get_driver_status
    options:
      show_source: false
      heading_level: 3

::: util_bbdd._drivers.driver_status.DriverStatus
    options:
      show_source: false
      heading_level: 3

---

## Configuraciones por motor, protocolos y cierre

Dataclasses de configuración de conexión y de pool por motor, protocolos estructurales y utilidades de cierre. Se importan desde `util_bbdd.connection` (`DriverValidator`, desde `util_bbdd.factory`). Constantes: `DEFAULT_CLOSE_TIMEOUT_SECONDS = 10.0` y `FORCE_CLOSE_TIMEOUT_SECONDS = 1.0`. `ParamKind` es el `Literal` `"secret" | "host" | "port" | "path" | "blocked" | "plain"` del campo `kind` de cada parámetro del spec.

::: util_bbdd.connection.config.MySQLConnectionConfig
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.config.MySQLPoolConfig
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.config.MariaDBPoolConfig
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.config.PostgreSQLConnectionConfig
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.config.PostgreSQLPoolConfig
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.config.OracleConnectionConfig
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.config.OraclePoolConfig
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.config.SQLServerConnectionConfig
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.config.SQLServerPoolConfig
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.config.SQLiteConnectionConfig
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.config.SQLitePoolConfig
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.config.HSQLDBConnectionConfig
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.spec.ParamGroup
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.spec.ParamOption
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.spec.ParamRule
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.protocols.ConnectionPoolProtocol
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.protocols.AsyncConnectionProtocol
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.protocols.AsyncPoolProtocol
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.connection.close.normalize_close_mode
    options:
      show_source: false
      heading_level: 3

::: util_bbdd.connection.close.parse_close_timeout
    options:
      show_source: false
      heading_level: 3

::: util_bbdd.connection.close.run_close_operation_sync
    options:
      show_source: false
      heading_level: 3

::: util_bbdd.connection.close.run_close_operation_async
    options:
      show_source: false
      heading_level: 3

::: util_bbdd._drivers.driver_validator.DriverValidator
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"
