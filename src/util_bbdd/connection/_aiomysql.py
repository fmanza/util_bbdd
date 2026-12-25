"""Traducción única de los kwargs de ``MariaDBConnectionConfig``/``MySQLConnectionConfig`` a ``aiomysql.connect``.

La usan la conexión y el pool async de MariaDB y de MySQL (antes había tres implementaciones con listas distintas).
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import ssl

from collections.abc import Awaitable, Collection
from typing import Any

from ._advisory import warn_once
from .mysql.connection_mysql import build_ssl_context, pop_mysql_ssl_options

logger: logging.Logger = logging.getLogger(__name__)

#: Parámetros con nombre de ``aiomysql.connect`` (0.3.2). Se usan si ``connect`` acepta ``**kwargs`` (dobles de test o
#: envoltorios), cuya firma no dice qué admite el driver real.
AIOMYSQL_CONNECT_PARAMS: frozenset[str] = frozenset(
    {
        "host",
        "user",
        "password",
        "db",
        "port",
        "unix_socket",
        "charset",
        "sql_mode",
        "read_default_file",
        "conv",
        "use_unicode",
        "client_flag",
        "cursorclass",
        "init_command",
        "connect_timeout",
        "read_default_group",
        "autocommit",
        "echo",
        "local_infile",
        "loop",
        "ssl",
        "auth_plugin",
        "program_name",
        "server_public_key",
    }
)


def _supported_params(connect: Any) -> set[str]:
    parameters = inspect.signature(connect).parameters.values()
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters):
        return set(AIOMYSQL_CONNECT_PARAMS)
    return {p.name for p in parameters if p.kind is not inspect.Parameter.VAR_POSITIONAL}


#: Lo que ``open_within_connect_timeout`` espera de más para que el plazo del driver venza primero.
_DRIVER_TIMEOUT_MARGIN_SECONDS: float = 1.0


async def open_within_connect_timeout[T](
    opening: Awaitable[T], connect_kwargs: dict[str, Any], *, connections: int = 1
) -> T:
    """Espera ``opening`` (``aiomysql.connect`` o ``create_pool``) como mucho ``connect_timeout`` × ``connections``.

    aiomysql solo aplica ``connect_timeout`` a abrir el socket: si el servidor acepta la conexión y no contesta (un
    proxy sin servidor detrás, por ejemplo), esperaba sin límite. ``connections``: las que abre, una detrás de otra.

    Raises:
        TimeoutError: Si se agota el plazo. Sin ``connect_timeout`` (0 en los parámetros) no hay plazo.
    """
    timeout: float | None = connect_kwargs.get("connect_timeout")
    limit = timeout * max(connections, 1) if timeout else None
    try:
        # Con margen: si no se abre el socket, vence antes el plazo de aiomysql, con su error 2003
        async with asyncio.timeout(None if limit is None else limit + _DRIVER_TIMEOUT_MARGIN_SECONDS) as deadline:
            return await opening
    except TimeoutError:
        if not deadline.expired():
            raise
    # Fuera del ``except``: la traza del error original retendría la conexión a medias, y su socket, sin cerrar.
    raise TimeoutError(f"El servidor no ha completado la conexión en {limit} s (connect_timeout)")


def build_aiomysql_connect_kwargs(
    driver_kwargs: dict[str, Any],
    connect: Any,
    *,
    exclude: Collection[str] = (),
) -> dict[str, Any]:
    """Adapta los kwargs de una config MySQL/MariaDB a la firma real de ``aiomysql.connect``.

    aiomysql llama ``db`` a la base de datos y no acepta ``read_timeout``/``write_timeout`` ni las claves TLS de
    PyMySQL: los parámetros ``ssl_*`` se convierten en ``ssl=SSLContext`` (misma semántica que el camino sync, ver
    :func:`~util_bbdd.connection.mysql.connection_mysql.build_ssl_context`) y se descarta (con aviso) todo lo que su
    firma no admita.

    Args:
        driver_kwargs: Salida de ``<Motor>ConnectionConfig.to_driver_kwargs()`` (o de la config de pool).
        connect: ``aiomysql.connect`` (se inspecciona su firma).
        exclude: Claves que no se envían aunque el driver las admita. MariaDB excluye ``init_command`` y pone el
            suyo (``mariadb_aiomysql_init_command``): su ``SET NAMES utf8mb4`` es para el conector sync.
    """
    kwargs: dict[str, Any] = {key: value for key, value in driver_kwargs.items() if key not in exclude}
    if "database" in kwargs:
        kwargs["db"] = kwargs.pop("database")
    if kwargs.get("connect_timeout") == 0:  # sin límite: aiomysql daría por agotado un plazo de 0 s al instante
        del kwargs["connect_timeout"]
    supported: set[str] = _supported_params(connect)
    # ``ssl=True`` (MariaDB) activa TLS aunque no haya ficheros; aiomysql solo acepta ``ssl=SSLContext``.
    tls_requested: bool = kwargs.pop("ssl", None) is True
    ssl_options: dict[str, Any] = pop_mysql_ssl_options(kwargs)
    if (ssl_options or tls_requested) and "ssl" in supported:
        ctx = build_ssl_context(ssl_options)
        if ctx.verify_mode == ssl.CERT_NONE:
            # Una vez por servidor: el async_creator de un AsyncEngine pasa por aquí en cada conexión nueva.
            warn_once(
                logger,
                ("aiomysql-tls-unverified", kwargs.get("host"), kwargs.get("port")),
                "⚠️ TLS async sin verificar el certificado del servidor (tls_mode='require'): use verify-ca o verify-full",
            )
        kwargs["ssl"] = ctx
    elif ssl_options or tls_requested:
        logger.warning("⚠️ El connect async no acepta 'ssl': la conexión no usará TLS")
    discarded: set[str] = set(kwargs) - supported
    if discarded:
        logger.debug(f"Parámetros no soportados por aiomysql.connect descartados: {sorted(discarded)}")
    return {key: value for key, value in kwargs.items() if key in supported and value is not None}
