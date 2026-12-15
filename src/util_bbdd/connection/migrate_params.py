"""Conversión de ``conn_params`` de util_bbdd 7.x al vocabulario de 8.0.0 (G77/G79 de util_bbdd_web).

Desde 8.0.0 los nombres viejos se rechazan (``CONNECTION_PARAM_RENAMED`` con el nombre nuevo, o
``CONNECTION_PARAM_REMOVED``); :func:`migrate_conn_params` convierte los parámetros guardados. El mapa es fijo y
determinista (:data:`RENAMED`, :data:`REMOVED`): quien guarde parámetros puede congelarlo en su propia migración y
compararlo con esta función.

TLS: se traduce el comportamiento **efectivo** de 7.2.1 con el driver de entonces, no el nombre del parámetro, así que
la traducción nunca rebaja la seguridad (ni la sube en silencio, que dejaría de conectar). Cuando el efectivo era más
débil de lo que el nombre sugería, lo dice una nota (``MigratedParams.notes``).

Cliente de Oracle: igual, el modo **efectivo**. En 7.x ``OracleConnection.connect`` y el pool activaban el modo thick
con solo ``oracle_client_path`` (el «modo legacy»), aunque ``oracle_thick_mode`` faltara o fuera ``False``; 8.0.0 solo
lo activa con ``oracle_client_mode='thick'``. Con la ruta, la conversión pone ``thick`` (nota
``ORACLE_CLIENT_MODE_EFFECTIVE``) para que la conexión siga usando el Instant Client.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final

from .spec import ParamIssue, _has_value, _issue, _parse_bool

#: Nombre viejo → nombre nuevo, por motor, en el orden en que se aplican.
RENAMED: Final[Mapping[str, Mapping[str, str]]] = MappingProxyType(
    {
        "postgresql": MappingProxyType({"dbname": "database", "sslmode": "tls_mode"}),
        "mysql": MappingProxyType(
            {
                "ssl_ca": "tls_ca",
                "ssl_cert": "tls_cert",
                "ssl_key": "tls_key",
                "ssl_verify_cert": "tls_mode",
                "ssl_verify_identity": "tls_mode",
            }
        ),
        "mariadb": MappingProxyType(
            {
                "ssl": "tls_mode",
                "ssl_ca": "tls_ca",
                "ssl_cert": "tls_cert",
                "ssl_key": "tls_key",
                "ssl_verify_cert": "tls_mode",
            }
        ),
        "sqlserver": MappingProxyType(
            {
                "login_timeout": "connect_timeout",
                "timeout": "query_timeout",
                "sql_server_driver": "driver",
                "driver_name": "odbc_driver",
                "encryption": "tls_mode",
                "trust_cert": "tls_mode",
            }
        ),
        "oracle": MappingProxyType(
            {
                "database": "service_name",
                "protocol": "tls_mode",
                "oracle_thick_mode": "oracle_client_mode",
                "max_lifetime": "pool_recycle",
            }
        ),
        "sqlite": MappingProxyType({"timeout": "lock_timeout", "filepath": "database"}),
        "hsqldb": MappingProxyType({}),
    }
)

#: Parámetros retirados sin sustituto, por motor.
REMOVED: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType(
    {
        "postgresql": (
            "options",
            "fallback_application_name",
            "tcp_keepalives_idle",
            "tcp_keepalives_interval",
            "tcp_keepalives_count",
            "target_session_attrs",
        ),
        "mysql": (),
        "mariadb": ("pool_name",),
        "sqlserver": ("as_dict",),
        "oracle": ("encoding",),
        "sqlite": ("check_same_thread", "cached_statements", "pool_size"),
        "hsqldb": (),
    }
)

#: Destino de Oracle por precedencia en 7.x: con uno presente, los siguientes se ignoraban.
_ORACLE_TARGETS: Final[tuple[str, ...]] = ("dsn", "service_name", "sid", "database")


@dataclass(frozen=True, slots=True)
class MigratedParams:
    """Resultado de :func:`migrate_conn_params`.

    Attributes:
        params: Parámetros con los nombres de 8.0.0 (los desconocidos se copian tal cual: los rechazará
            :meth:`~util_bbdd.connection.ConnectionSpec.validate`).
        renamed: Pares ``(viejo, nuevo)`` aplicados, en el orden de :data:`RENAMED`.
        dropped: Parámetros descartados (retirados, o viejos que pierden frente a uno nuevo o de más precedencia).
        notes: Avisos sin valores: ``CONNECTION_PARAM_CONFLICT`` (venían el viejo y el nuevo; gana el nuevo),
            ``CONNECTION_PARAM_SUPERSEDED`` (Oracle: un destino que 7.x ignoraba) y ``TLS_VALIDATION_DRIVER_DEFINED``
            (SQL Server con pymssql: la validación la decide FreeTDS) y ``ORACLE_CLIENT_MODE_EFFECTIVE`` (Oracle: con
            ``oracle_client_path`` 7.x usaba el modo thick aunque ``oracle_thick_mode`` faltara o fuera ``False``).
    """

    params: dict[str, object]
    renamed: tuple[tuple[str, str], ...]
    dropped: tuple[str, ...]
    notes: tuple[ParamIssue, ...]


class _Migration:
    """Estado de una conversión (copia de entrada, renombrados, descartes y notas)."""

    def __init__(self, db_type: str, params: Mapping[str, Any]) -> None:
        self.db_type = db_type
        self.source: dict[str, Any] = dict(params)
        self.renamed: list[tuple[str, str]] = []
        self.dropped: list[str] = []
        self.notes: list[ParamIssue] = []

    def old(self, name: str) -> Any:
        return self.source.get(name)

    def present(self, *names: str) -> bool:
        return any(name in self.source for name in names)

    def drop(self, name: str) -> None:
        if name in self.source:
            del self.source[name]
            self.dropped.append(name)

    def rename(self, old: str, new: str, value: Any) -> None:
        """Pone ``new`` = ``value`` salvo que ``new`` ya viniera en la entrada (gana el nuevo, con nota)."""
        del self.source[old]
        if new in self.source and (old, new) not in self.renamed and not any(n == new for _, n in self.renamed):
            self.dropped.append(old)
            self.notes.append(_issue("CONNECTION_PARAM_CONFLICT", self.db_type, param=old, replacement=new))
            return
        self.source[new] = value
        self.renamed.append((old, new))

    def rename_group(self, olds: tuple[str, ...], new: str, value: Any) -> None:
        """Varios viejos que producen un solo nuevo (TLS). ``value=None``: sin efecto en 7.x, se descartan."""
        if value is None:
            for old in olds:
                self.drop(old)
            return
        if new in self.source and not any(n == new for _, n in self.renamed):
            for old in olds:
                self.drop(old)
                self.notes.append(_issue("CONNECTION_PARAM_CONFLICT", self.db_type, param=old, replacement=new))
            return
        for old in olds:
            del self.source[old]
            self.renamed.append((old, new))
        self.source[new] = value


def _flag(value: Any) -> bool | None:
    return None if value is None else _parse_bool(value)


def _tls_postgresql(m: _Migration) -> None:
    if m.present("sslmode"):
        mode = str(m.old("sslmode") or "prefer").strip().lower()
        m.rename_group(("sslmode",), "tls_mode", "prefer" if mode in {"allow", ""} else mode)


def _tls_mysql(m: _Migration) -> None:
    """7.x empaquetaba los ``ssl_*`` en el dict ``ssl`` de PyMySQL 2.x (y un ``SSLContext`` equivalente en aiomysql).

    Sin ninguno con valor: modo PREFERRED de PyMySQL (``prefer``, el valor por defecto de 8.0.0). Con CA: valida la CA
    y el host salvo ``ssl_verify_cert=False`` (``require``) o ``ssl_verify_identity=False`` (``verify-ca``); sin CA, el
    nombre del host nunca se comprobaba: ``ssl_verify_cert=True`` valida con el almacén del sistema (``verify-ca``) y
    el resto cifra sin validar (``require``). Comprobado contra MySQL 8.4 con PyMySQL 2.2.8.
    """
    if not m.present("ssl_ca", "ssl_cert", "ssl_key", "ssl_verify_cert", "ssl_verify_identity"):
        return
    ca, cert, key = (_has_value(m.old(n)) for n in ("ssl_ca", "ssl_cert", "ssl_key"))
    verify_cert, verify_identity = _flag(m.old("ssl_verify_cert")), _flag(m.old("ssl_verify_identity"))
    mode: str | None
    if ca:
        mode = "require" if verify_cert is False else "verify-ca" if verify_identity is False else "verify-full"
    elif verify_cert:
        mode = "verify-ca"
    elif cert or key or verify_cert is not None or verify_identity is not None:
        mode = "require"
    else:
        mode = None  # todos sin valor: PREFERRED, que es el valor por defecto
    for old, new in (("ssl_ca", "tls_ca"), ("ssl_cert", "tls_cert"), ("ssl_key", "tls_key")):
        if m.present(old):
            m.rename(old, new, m.old(old))
    flags = tuple(n for n in ("ssl_verify_cert", "ssl_verify_identity") if m.present(n))
    if flags:
        m.rename_group(flags, "tls_mode", mode)
    elif mode is not None and "tls_mode" not in m.source:
        m.source["tls_mode"] = mode


def _tls_mariadb(m: _Migration) -> None:
    """7.x: TLS con ``ssl`` o cualquier fichero o ``ssl_verify_cert``; con CA se validaba salvo ``ssl_verify_cert=False``."""
    if not m.present("ssl", "ssl_ca", "ssl_cert", "ssl_key", "ssl_verify_cert"):
        return
    ca = _has_value(m.old("ssl_ca"))
    files = ca or _has_value(m.old("ssl_cert")) or _has_value(m.old("ssl_key"))
    verify_cert = _flag(m.old("ssl_verify_cert"))
    if not (_flag(m.old("ssl")) or files or verify_cert is not None):
        mode = "disable"
    elif verify_cert is True or (verify_cert is None and ca):
        mode = "verify-ca"
    else:
        mode = "require"
    for old, new in (("ssl_ca", "tls_ca"), ("ssl_cert", "tls_cert"), ("ssl_key", "tls_key")):
        if m.present(old):
            m.rename(old, new, m.old(old))
    flags = tuple(n for n in ("ssl", "ssl_verify_cert") if m.present(n))
    if flags:
        m.rename_group(flags, "tls_mode", mode)
    elif "tls_mode" not in m.source:
        m.source["tls_mode"] = mode


def _tls_sqlserver(m: _Migration) -> None:
    """7.x: ``encryption`` (``optional`` por defecto) + ``trust_cert``; pymssql no aplicaba ``trust_cert``."""
    olds = tuple(n for n in ("encryption", "trust_cert") if m.present(n))
    if not olds:
        return
    encryption = str(m.old("encryption") or "optional").strip().lower()
    trust = bool(_flag(m.old("trust_cert")))
    driver = str(m.old("driver") or m.old("sql_server_driver") or "pymssql").strip().lower()
    if encryption == "off":
        mode = "disable"
    elif encryption != "mandatory":
        mode = "prefer"
    elif trust:
        mode = "require"
    elif driver == "pyodbc":
        mode = "verify-full"
    else:
        mode = "require"
        m.notes.append(_issue("TLS_VALIDATION_DRIVER_DEFINED", m.db_type, param="encryption", replacement="tls_mode"))
    m.rename_group(olds, "tls_mode", mode)


def _tls_oracle(m: _Migration) -> None:
    if m.present("protocol"):
        tcps = str(m.old("protocol") or "tcp").strip().lower() == "tcps"
        m.rename_group(("protocol",), "tls_mode", "verify-full" if tcps else "disable")


def _oracle_target(m: _Migration) -> None:
    """Destino de Oracle: deja el de más precedencia en 7.x (``dsn`` > ``service_name`` > ``sid`` > ``database``)."""
    chosen = next((n for n in _ORACLE_TARGETS if _has_value(m.old(n))), None)
    for name in _ORACLE_TARGETS:
        if name in m.source and name != chosen:
            m.drop(name)
            m.notes.append(_issue("CONNECTION_PARAM_SUPERSEDED", m.db_type, param=name, replacement=chosen))
    if chosen == "database":
        m.rename("database", "service_name", m.old("database"))


def _oracle_client(m: _Migration) -> None:
    """Modo del cliente de Oracle efectivo en 7.x: thick siempre que hubiera ``oracle_client_path`` con valor.

    ``OracleConnection.connect`` (rama «modo legacy») y ``OraclePoolConnection`` iniciaban el Instant Client con solo
    la ruta, sin mirar ``oracle_thick_mode``. Sin ruta, ``oracle_thick_mode`` se traduce por su valor (bucle de
    :data:`RENAMED`). Con ``oracle_client_mode`` ya presente (parámetros de 8.0) no se toca: la conversión es idempotente.
    """
    if not _has_value(m.old("oracle_client_path")) or "oracle_client_mode" in m.source:
        return
    if m.present("oracle_thick_mode"):
        if not _flag(m.old("oracle_thick_mode")):
            m.notes.append(
                _issue(
                    "ORACLE_CLIENT_MODE_EFFECTIVE",
                    m.db_type,
                    param="oracle_thick_mode",
                    replacement="oracle_client_mode",
                )
            )
        m.rename("oracle_thick_mode", "oracle_client_mode", "thick")
        return
    m.source["oracle_client_mode"] = "thick"
    m.notes.append(
        _issue("ORACLE_CLIENT_MODE_EFFECTIVE", m.db_type, param="oracle_client_path", replacement="oracle_client_mode")
    )


_TLS: Final[Mapping[str, Callable[[_Migration], None]]] = MappingProxyType(
    {
        "postgresql": _tls_postgresql,
        "mysql": _tls_mysql,
        "mariadb": _tls_mariadb,
        "sqlserver": _tls_sqlserver,
        "oracle": _tls_oracle,
    }
)

#: Conversión de valor de los renombrados que no son TLS ni destino de Oracle.
_VALUE: Final[Mapping[str, Callable[[Any], Any]]] = MappingProxyType(
    {"oracle_thick_mode": lambda value: "thick" if _flag(value) else "thin"}
)


def migrate_conn_params(db_type: str, params: Mapping[str, Any]) -> MigratedParams:
    """Convierte ``params`` de util_bbdd 7.x a los nombres de 8.0.0.

    Determinista e idempotente (``migrate(migrate(p).params)`` no cambia nada), no valida (eso es
    :meth:`~util_bbdd.connection.ConnectionSpec.validate`), no inventa valores (un parámetro ausente sigue ausente,
    salvo ``tls_mode`` cuando se deduce de los parámetros TLS viejos y ``oracle_client_mode='thick'`` cuando hay
    ``oracle_client_path``, que en 7.x ya activaba el modo thick) y no registra valores.

    Args:
        db_type: Motor.
        params: Parámetros guardados (no se modifican).

    Returns:
        Los parámetros convertidos, los renombrados, los descartados y las notas.

    Raises:
        InvalidDatabaseType: Si el motor no tiene catálogo.

    Example:
        >>> result = migrate_conn_params("sqlserver", {"sql_server_driver": "pyodbc", "encryption": "mandatory"})
        >>> result.params, result.renamed
        ({'driver': 'pyodbc', 'tls_mode': 'verify-full'}, (('sql_server_driver', 'driver'), ('encryption', 'tls_mode')))
    """
    from .spec import get_connection_spec

    normalized = get_connection_spec(db_type).db_type
    m = _Migration(normalized, params)
    if normalized == "oracle":
        _oracle_target(m)
        _oracle_client(m)
    tls = _TLS.get(normalized)
    for old, new in RENAMED[normalized].items():
        if not m.present(old):
            continue
        if new in {"tls_mode", "tls_ca", "tls_cert", "tls_key"} and tls is not None:
            tls(m)
            tls = None
            continue
        if new.startswith("tls_"):
            continue
        convert = _VALUE.get(old)
        m.rename(old, new, convert(m.old(old)) if convert else m.old(old))
    for name in REMOVED[normalized]:
        m.drop(name)
    return MigratedParams(params=m.source, renamed=tuple(m.renamed), dropped=tuple(m.dropped), notes=tuple(m.notes))


def renamed_to(db_type: str, name: str) -> str | None:
    """Nombre de 8.0.0 de un parámetro renombrado de ``db_type`` (``None`` si no lo es)."""
    return RENAMED.get(db_type, {}).get(name)


def is_removed(db_type: str, name: str) -> bool:
    """``True`` si ``name`` es un parámetro retirado de ``db_type``."""
    return name in REMOVED.get(db_type, ())


__all__: list[str] = ["REMOVED", "RENAMED", "MigratedParams", "is_removed", "migrate_conn_params", "renamed_to"]
