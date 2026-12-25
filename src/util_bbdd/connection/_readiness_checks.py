"""Registro de las comprobaciones del readiness (8.0.0, util_bbdd_web G81/G82).

Fuente única de ``category``, ``purposes``, ``dynamic`` y ``privilege`` de cada comprobación: los validadores crean
sus hallazgos con ``param`` y ``code`` y :func:`classify` les añade ``check``, ``category`` y ``purposes`` desde aquí
(no se repiten a mano en cada ``AdvisoryFinding``). :func:`util_bbdd.connection.readiness_catalog` publica el mismo
registro con sus textos ``advisor.check.<id>.what``/``.why``.

La clave del registro es ``(familia, param)``: la familia agrupa los motores con los mismos checks (``mysql`` =
MySQL y MariaDB). Un hallazgo de valor inválido de ``conn_params`` (códigos ``*_not_*``) va al check
``<familia>.param_value`` sea cual sea su parámetro.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Final

from ._advisory import ALL_PURPOSES, AdvisoryFinding, Category, Purpose, advice

READ: Final[frozenset[Purpose]] = frozenset({"read"})
WRITE: Final[frozenset[Purpose]] = frozenset({"write", "bulk"})
BULK: Final[frozenset[Purpose]] = frozenset({"bulk"})
ALL: Final[frozenset[Purpose]] = ALL_PURPOSES
READ_BULK: Final[frozenset[Purpose]] = frozenset({"read", "bulk"})
WRITE_ONLY: Final[frozenset[Purpose]] = frozenset({"write"})

#: Familia de checks de cada ``db_type`` (también los dialectos de SQLAlchemy).
FAMILIES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "mysql": "mysql",
        "mariadb": "mysql",
        "postgresql": "postgresql",
        "sqlserver": "sqlserver",
        "mssql": "sqlserver",
        "oracle": "oracle",
        "sqlite": "sqlite",
    }
)
_FAMILY_DB_TYPES: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType(
    {
        "mysql": ("mariadb", "mysql"),
        "postgresql": ("postgresql",),
        "sqlserver": ("sqlserver",),
        "oracle": ("oracle",),
        "sqlite": ("sqlite",),
    }
)

#: Códigos de un valor inválido en ``conn_params`` (``ConnParamReader`` y los de MySQL).
_INVALID_VALUE_CODES: Final[frozenset[str]] = frozenset(
    {
        "connection_param_not_boolean",
        "connection_param_not_integer",
        "connection_param_not_numeric",
        "mysql_param_not_integer",
        "mysql_autocommit_critical",
        "mysql_pool_timeout_critical",
    }
)
#: Código del INFO de una comprobación que necesita :class:`ReadinessFacts` y no los tuvo.
CHECK_SKIPPED_CODE: Final[str] = "readiness_check_skipped"


@dataclass(frozen=True, slots=True)
class ReadinessCheck:
    """Una comprobación del readiness.

    Attributes:
        id: Identificador estable (``<familia>.<param>``), el ``check`` de sus hallazgos.
        db_types: Motores en los que se hace (``db_type`` de la librería).
        param: Parámetro o variable que revisa (el ``param`` de sus hallazgos).
        category: Grupo (:data:`Category`).
        purposes: Para qué importa (:data:`Purpose`).
        dynamic: True si necesita conexión (variables del servidor, catálogo); False si lee ``conn_params``.
        privilege: Privilegio que necesita la consulta, si no basta con conectar; ``None`` si no hace falta.
        min_version: Versión mínima del servidor en la que existe lo que revisa; ``None`` si en todas.
    """

    id: str
    db_types: tuple[str, ...]
    param: str
    category: Category
    purposes: frozenset[Purpose]
    dynamic: bool
    privilege: str | None = None
    min_version: str | None = None


def _checks(
    family: str, rows: tuple[tuple[str, Category, frozenset[Purpose], bool, str | None, str | None], ...]
) -> list[ReadinessCheck]:
    return [
        ReadinessCheck(
            id=f"{family}.{param.replace('$', '_')}",
            db_types=_FAMILY_DB_TYPES[family],
            param=param,
            category=category,
            purposes=purposes,
            dynamic=dynamic,
            privilege=privilege,
            min_version=min_version,
        )
        for param, category, purposes, dynamic, privilege, min_version in rows
    ]


_S, _D = False, True  # estático (conn_params) / dinámico (conexión)

_REGISTRY: list[ReadinessCheck] = [
    *_checks(
        "mysql",
        (
            ("param_value", "connection", ALL, _S, None, None),
            ("autocommit", "session", WRITE, _S, None, None),
            ("pool_size", "pool", BULK, _S, None, None),
            ("pool_timeout", "pool", BULK, _S, None, None),
            ("read_timeout", "connection", BULK, _S, None, None),
            ("write_timeout", "connection", BULK, _S, None, None),
            ("tls_files", "connection", ALL, _S, None, None),
            ("max_allowed_packet", "server", BULK, _D, None, None),
            ("innodb_buffer_pool_size", "server", BULK, _D, None, None),
            ("innodb_flush_log_at_trx_commit", "server", WRITE, _D, None, None),
            ("innodb_redo_log_capacity", "server", BULK, _D, None, "MySQL 8.0.30"),
            ("innodb_log_file_size", "server", BULK, _D, None, None),
            ("innodb_write_io_threads", "server", BULK, _D, None, None),
            ("read_only", "server", WRITE, _D, None, None),
            ("temp_tables_privilege", "privileges", BULK, _D, "CREATE TEMPORARY TABLES", None),
            ("sql_mode", "session", WRITE, _D, None, None),
            ("character_set_server", "server", WRITE_ONLY, _D, None, None),
            ("net_read_timeout", "session", BULK, _D, None, None),
            ("net_write_timeout", "session", BULK, _D, None, None),
            ("wait_timeout", "session", BULK, _D, None, None),
            ("innodb_lock_wait_timeout", "session", BULK, _D, None, None),
            ("log_bin", "server", BULK, _D, None, None),
        ),
    ),
    *_checks(
        "postgresql",
        (
            ("param_value", "connection", ALL, _S, None, None),
            ("pool_size", "pool", BULK, _S, None, None),
            ("max_overflow", "pool", BULK, _S, None, None),
            ("pool_timeout", "pool", BULK, _S, None, None),
            ("keepalives", "connection", ALL, _S, None, None),
            ("tls_mode", "connection", ALL, _S, None, None),
            ("tls_files", "connection", ALL, _S, None, None),
            ("work_mem", "server", READ_BULK, _D, None, None),
            ("maintenance_work_mem", "server", BULK, _D, None, None),
            ("shared_buffers", "server", ALL, _D, None, None),
            ("effective_cache_size", "server", READ, _D, None, None),
            ("random_page_cost", "server", READ, _D, None, None),
            ("synchronous_commit", "server", WRITE, _D, None, None),
            ("max_connections", "server", ALL, _D, None, None),
            ("transaction_read_only", "server", WRITE, _D, None, None),
            ("temp_tables_privilege", "privileges", BULK, _D, "TEMP", None),
            ("max_wal_size", "server", BULK, _D, None, None),
            ("statement_timeout", "session", BULK, _D, None, None),
            ("lock_timeout", "session", BULK, _D, None, None),
            ("idle_in_transaction_session_timeout", "session", BULK, _D, None, None),
            ("server_encoding", "session", WRITE, _D, None, None),
            ("DateStyle", "session", WRITE, _D, None, None),
            ("TimeZone", "session", WRITE, _D, None, None),
        ),
    ),
    *_checks(
        "sqlserver",
        (
            ("param_value", "connection", ALL, _S, None, None),
            ("use_mars", "connection", READ, _S, None, None),
            ("pool_size", "pool", BULK, _S, None, None),
            ("max_overflow", "pool", BULK, _S, None, None),
            ("pool_timeout", "pool", BULK, _S, None, None),
            ("driver", "connection", WRITE, _S, None, None),
            ("max_degree_of_parallelism", "server", READ_BULK, _D, None, None),
            ("cost_threshold_for_parallelism", "server", READ_BULK, _D, None, None),
            ("fill_factor", "server", BULK, _D, None, None),
            ("recovery_model", "server", BULK, _D, None, None),
            ("compatibility_level", "server", BULK, _D, None, None),
            ("updateability", "server", WRITE, _D, None, None),
            ("log_space", "storage", BULK, _D, "VIEW DATABASE STATE", None),
            ("is_read_committed_snapshot_on", "server", WRITE_ONLY, _D, None, None),
        ),
    ),
    *_checks(
        "oracle",
        (
            ("param_value", "connection", ALL, _S, None, None),
            ("pool_size", "pool", BULK, _S, None, None),
            ("pool_recycle", "pool", BULK, _S, None, None),
            ("tls_files", "connection", ALL, _S, None, None),
            ("v$parameter", "privileges", ALL, _D, "SELECT_CATALOG_ROLE", None),
            ("cursor_sharing", "server", ALL, _D, "SELECT_CATALOG_ROLE", None),
            ("db_writer_processes", "server", BULK, _D, "SELECT_CATALOG_ROLE", None),
            ("pga_aggregate_target", "server", READ_BULK, _D, "SELECT_CATALOG_ROLE", None),
            ("sga_target", "server", ALL, _D, "SELECT_CATALOG_ROLE", None),
            ("undo_retention", "server", BULK, _D, "SELECT_CATALOG_ROLE", None),
            ("open_mode", "server", WRITE, _D, "SELECT_CATALOG_ROLE", None),
            ("nls_date_format", "session", WRITE, _D, None, None),
            ("nls_timestamp_format", "session", WRITE, _D, None, None),
            ("nls_numeric_characters", "session", WRITE, _D, None, None),
            ("nls_characterset", "server", WRITE_ONLY, _D, None, None),
            ("max_string_size", "server", WRITE_ONLY, _D, None, "Oracle 12c"),
            ("tablespace_quota", "storage", WRITE, _D, None, None),
        ),
    ),
    *_checks(
        "sqlite",
        (
            ("param_value", "connection", ALL, _S, None, None),
            ("database", "connection", ALL, _S, None, None),
            ("lock_timeout", "connection", WRITE, _S, None, None),
            ("journal_mode", "session", WRITE, _D, None, None),
            ("synchronous", "session", WRITE, _D, None, None),
            ("cache_size", "session", BULK, _D, None, None),
            ("temp_store", "session", BULK, _D, None, None),
            ("foreign_keys", "session", WRITE, _D, None, None),
            ("query_only", "server", WRITE, _D, None, None),
        ),
    ),
]

#: Comprobaciones por ``id``, en el orden del registro.
CHECKS: Final[Mapping[str, ReadinessCheck]] = MappingProxyType({check.id: check for check in _REGISTRY})
_BY_PARAM: Final[Mapping[tuple[str, str], ReadinessCheck]] = MappingProxyType(
    {(check.id.split(".", 1)[0], check.param): check for check in _REGISTRY}
)


def checks_for(db_type: str) -> tuple[ReadinessCheck, ...]:
    """Comprobaciones de ``db_type`` (nombre de la librería o dialecto), en el orden del registro; ``()`` si ninguna."""
    family = FAMILIES.get(db_type.lower().strip())
    if family is None:
        return ()
    return tuple(check for check in _REGISTRY if check.id.startswith(f"{family}."))


def check_for(db_type: str, finding: AdvisoryFinding) -> ReadinessCheck:
    """La comprobación de un hallazgo de ``db_type``.

    Raises:
        KeyError: Si el hallazgo no corresponde a ninguna comprobación registrada (un error de la librería: los tests
            recorren todos los hallazgos de los validadores).
    """
    family = FAMILIES[db_type.lower().strip()]
    param = "param_value" if finding.code in _INVALID_VALUE_CODES else finding.param
    return _BY_PARAM[(family, param)]


def classify(db_type: str, finding: AdvisoryFinding) -> AdvisoryFinding:
    """``finding`` con ``check``, ``category`` y ``purposes`` de su comprobación."""
    check = check_for(db_type, finding)
    return replace(finding, check=check.id, category=check.category, purposes=check.purposes)


def skipped(check_id: str) -> AdvisoryFinding:
    """INFO de una comprobación que necesita hechos del catálogo (:class:`ReadinessFacts`) que no se pasaron."""
    check = CHECKS[check_id]
    return AdvisoryFinding(
        level="INFO",
        param=check.param,
        current="",
        **advice(CHECK_SKIPPED_CODE),
        check=check.id,
        category=check.category,
        purposes=check.purposes,
    )


__all__: list[str] = [
    "ALL",
    "BULK",
    "CHECKS",
    "CHECK_SKIPPED_CODE",
    "Category",
    "FAMILIES",
    "Purpose",
    "READ",
    "ReadinessCheck",
    "WRITE",
    "check_for",
    "checks_for",
    "classify",
    "skipped",
]
