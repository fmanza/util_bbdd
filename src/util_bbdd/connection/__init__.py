"""Módulo de conexión: factorías centrales para crear y gestionar conexiones BD.

Proporciona abstracciones consolidadas para:
- Creación de conexiones (factory)
- Configuración de conexiones y pools (config)
- Parámetros de conexión (params, builder)
- Protocolos e interfaces (protocols)
- Cierre de conexiones (close)

Nota: Los archivos originales (connect_factory, connection_configs, etc.)
      se mantienen para compatibilidad hacia atrás. Usar archivos consolidados
      para nuevo código.
"""

# ============================================================================
# Protocolos (debe ser primero para que otros lo importen)
# ============================================================================
# ============================================================================
# Nuevos archivos consolidados (usar estos)
# ============================================================================
from .builder import build_conn_params
from .close import (
    DEFAULT_CLOSE_TIMEOUT_SECONDS,
    FORCE_CLOSE_TIMEOUT_SECONDS,
    normalize_close_mode,
    parse_close_timeout,
    run_close_operation_async,
    run_close_operation_sync,
)
from .config import (
    HSQLDBConnectionConfig,
    MariaDBConnectionConfig,
    MariaDBPoolConfig,
    MySQLConnectionConfig,
    MySQLPoolConfig,
    OracleConnectionConfig,
    OraclePoolConfig,
    PostgreSQLConnectionConfig,
    PostgreSQLPoolConfig,
    SQLiteConnectionConfig,
    SQLitePoolConfig,
    SQLServerConnectionConfig,
    SQLServerPoolConfig,
)
from .factory import ConnectionFactory
from .identity import TargetIdentity, target_identity
from .params import ConnectionParamsManager
from .protocols import (
    AsyncCloseMode,
    AsyncConnectionProtocol,
    AsyncPoolProtocol,
    ConnectionPoolProtocol,
)

__all__: list[str] = [
    # Consolidados - Core
    "ConnectionFactory",
    "ConnectionParamsManager",
    "ParamKind",
    "build_conn_params",
    "ConnectionPoolProtocol",
    "AsyncConnectionProtocol",
    "AsyncPoolProtocol",
    "AsyncCloseMode",
    "parse_close_timeout",
    "normalize_close_mode",
    "run_close_operation_sync",
    "run_close_operation_async",
    "DEFAULT_CLOSE_TIMEOUT_SECONDS",
    "FORCE_CLOSE_TIMEOUT_SECONDS",
    # Configs
    "MariaDBConnectionConfig",
    "MariaDBPoolConfig",
    "MySQLConnectionConfig",
    "MySQLPoolConfig",
    "OracleConnectionConfig",
    "OraclePoolConfig",
    "PostgreSQLConnectionConfig",
    "PostgreSQLPoolConfig",
    "SQLiteConnectionConfig",
    "SQLitePoolConfig",
    "SQLServerConnectionConfig",
    "SQLServerPoolConfig",
    "HSQLDBConnectionConfig",
    # Advisor de rendimiento
    "EngineReadinessAdvisor",
    "EngineReadinessReport",
    "AdvisoryFinding",
    "ReadinessCheckInfo",
    "readiness_catalog",
    # Capacidades y drivers por motor (v4.6.0, G5 y G10 de util_bbdd_web)
    "EngineCapabilities",
    "get_engine_capabilities",
    "DriverStatus",
    "get_driver_status",
    # Catálogo tipado de parámetros (8.0.0, G78 de util_bbdd_web)
    "ConnectionParamSpec",
    "ConnectionSpec",
    "ParamGroup",
    "ParamIssue",
    "ParamKind",
    "ParamOption",
    "ParamRule",
    "get_connection_spec",
    "MigratedParams",
    "migrate_conn_params",
    # Identidad del destino (9.5.0)
    "TargetIdentity",
    "target_identity",
]

from .._drivers.driver_status import DriverStatus, get_driver_status
from ..core.capabilities import EngineCapabilities, get_engine_capabilities
from .migrate_params import MigratedParams, migrate_conn_params
from .performance_advisor import AdvisoryFinding, EngineReadinessAdvisor, EngineReadinessReport
from .readiness_catalog import ReadinessCheckInfo, readiness_catalog
from .spec import (
    ConnectionParamSpec,
    ConnectionSpec,
    ParamGroup,
    ParamIssue,
    ParamKind,
    ParamOption,
    ParamRule,
    get_connection_spec,
)
