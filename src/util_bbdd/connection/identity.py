"""Identidad del destino de unos ``conn_params``, para saber si dos conexiones van a la misma base (9.5.0)."""

from __future__ import annotations

import hashlib
import json
import re

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .spec import get_connection_spec

#: ``host[:puerto]/servicio`` (EZConnect de Oracle), con o sin ``//``.
_EZCONNECT = re.compile(r"(?://)?(?P<host>\[[^\]]+\]|[^:/\s()]+)(?::(?P<port>\d+))?/(?P<service>[^:/?\s]+).*")
_LOOPBACK: frozenset[str] = frozenset({"localhost", "::1", "[::1]"})
#: Mismo protocolo y mismo tipo de servidor: una base se puede dar de alta con cualquiera de los dos.
_SAME_ENGINE: dict[str, str] = {"mariadb": "mysql"}


@dataclass(frozen=True)
class TargetIdentity:
    """Motor, servidor y base de datos de una conexión, normalizados. Sin usuario, contraseña ni otras opciones.

    Attributes:
        engine: Motor; ``mysql`` también para MariaDB.
        host: Servidor en minúsculas (``127.0.0.1`` para ``localhost``); vacío en los motores de fichero.
        port: Puerto, el de por defecto del motor si no se indicó; ``None`` si no se conoce.
        database: Base de datos, servicio o SID de Oracle, o ruta absoluta de SQLite.
    """

    engine: str
    host: str
    port: int | None
    database: str

    def fingerprint(self) -> str:
        """SHA-256 (hex) de la identidad: para compararla o guardarla sin exponer el servidor."""
        payload = json.dumps([self.engine, self.host, self.port, self.database], ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def target_identity(db_type: str, conn_params: Mapping[str, Any]) -> TargetIdentity:
    """Identidad normalizada del destino de ``conn_params``, **sin conectar**.

    Compara los parámetros, no los servidores: dos nombres DNS o una IP y su nombre dan identidades distintas aunque
    sean la misma máquina. Dos conexiones a la misma base con distinto usuario dan la misma.

    Args:
        db_type: Motor (``postgresql``, ``mysql``, ``mariadb``, ``sqlserver``, ``oracle``, ``sqlite``, ``hsqldb``).
        conn_params: Parámetros de conexión, como los de :func:`build_conn_params`.

    Returns:
        :class:`TargetIdentity`, comparable y con :meth:`~TargetIdentity.fingerprint`.

    Raises:
        InvalidDatabaseType: Si el motor no está soportado.

    Example:
        >>> a = target_identity("postgresql", {"host": "DB", "database": "ventas", "user": "ana"})
        >>> b = target_identity("postgresql", {"host": "db", "port": 5432, "database": "ventas", "user": "luis"})
        >>> a == b
        True
    """
    engine = db_type.strip().lower()
    spec = get_connection_spec(engine)
    if engine == "sqlite":
        return TargetIdentity(engine, "", None, _sqlite_path(str(conn_params.get("database") or "")))
    if engine == "hsqldb":
        # La URL puede llevar credenciales y opciones detrás de ";".
        return TargetIdentity(engine, "", None, str(conn_params.get("jdbc_url") or "").split(";", 1)[0].strip().lower())
    default_port = next((param.default for param in spec.params if param.name == "port"), None)
    if engine == "oracle" and conn_params.get("dsn"):
        return _oracle_dsn(str(conn_params["dsn"]), default_port)
    database = conn_params.get("database")
    if engine == "oracle":
        database = str(conn_params.get("service_name") or conn_params.get("sid") or "").lower()
    elif engine == "sqlserver":
        database = str(database or "").lower()  # con la intercalación por defecto no distingue mayúsculas
    return TargetIdentity(
        _SAME_ENGINE.get(engine, engine),
        _host(str(conn_params.get("host") or "localhost")),
        _port(conn_params.get("port"), default_port),
        str(database or ""),
    )


def _host(host: str) -> str:
    name = host.strip().lower().rstrip(".")
    return "127.0.0.1" if name in _LOOPBACK else name


def _port(port: Any, default: Any) -> int | None:
    value = default if port in (None, "") else port
    return None if value is None else int(value)


def _sqlite_path(database: str) -> str:
    if database in ("", ":memory:"):
        return database
    return str(Path(database).resolve()).casefold() if Path("A") == Path("a") else str(Path(database).resolve())


def _oracle_dsn(dsn: str, default_port: Any) -> TargetIdentity:
    target = dsn.rsplit("@", 1)[-1].strip()  # usuario/clave@destino
    match = _EZCONNECT.fullmatch(target)
    if match is None:  # alias o descriptor de tnsnames
        return TargetIdentity("oracle", "", None, re.sub(r"\s+", "", target).lower())
    return TargetIdentity("oracle", _host(match["host"]), _port(match["port"], default_port), match["service"].lower())


__all__: list[str] = ["TargetIdentity", "target_identity"]
