"""DSN de Oracle a partir de los parámetros saneados (conexión y pool, sync y async)."""

from __future__ import annotations

from typing import Any

from util_bbdd._core.exceptions import InvalidArgumentError

from .._tls import ssl_context

__all__: list[str] = ["apply_call_timeout", "build_oracle_dsn", "oracle_session_kwargs"]


def build_oracle_dsn(oracledb_module: Any, conn_params: dict[str, Any]) -> str:
    """``dsn`` explícito o descriptor de ``makedsn`` con ``service_name`` o ``sid``, por ese orden.

    ``protocol="tcps"`` (``tls_mode`` distinto de ``disable``, ver ``OracleConnectionConfig.to_driver_kwargs``) cambia
    el ``PROTOCOL`` del descriptor (``makedsn`` solo genera TCP).

    Raises:
        InvalidArgumentError: Si no hay ``dsn`` ni ``service_name``/``sid``.
    """
    dsn: Any = conn_params.get("dsn")
    if dsn:
        return str(dsn)
    host: str = str(conn_params.get("host") or "localhost")
    port: int = int(conn_params.get("port", 1521))
    service_name: Any = conn_params.get("service_name")
    sid: Any = conn_params.get("sid")
    if service_name:
        descriptor: str = oracledb_module.makedsn(host=host, port=port, service_name=service_name)
    elif sid:
        descriptor = oracledb_module.makedsn(host=host, port=port, sid=sid)
    else:
        raise InvalidArgumentError(
            "Para Oracle debe proporcionar 'dsn', 'service_name' o 'sid'",
            code="CONNECTION_ORACLE_SERVICE_MISSING",
            params={},
        )
    protocol: str = str(conn_params.get("protocol") or "tcp").upper()
    if protocol != "TCP":
        descriptor = descriptor.replace("(PROTOCOL=TCP)", f"(PROTOCOL={protocol})", 1)
    return descriptor


def oracle_session_kwargs(conn_params: dict[str, Any]) -> dict[str, Any]:
    """kwargs de ``oracledb.connect``/``create_pool`` además de usuario, contraseña y DSN (8.0.0).

    ``tcp_connect_timeout`` (``connect_timeout``) y, con ``tls_mode="verify-ca"``, ``ssl_server_dn_match=False``
    (TCPS validando el certificado pero no el nombre del servidor; solo modo thin). Con ``tls_ca`` (8.1.0), un
    ``ssl_context`` que valida con esa CA (modo thin); la comprobación del nombre la hace python-oracledb
    (``ssl_server_dn_match``), no el contexto.
    """
    kwargs: dict[str, Any] = {}
    if conn_params.get("tcp_connect_timeout") is not None:
        kwargs["tcp_connect_timeout"] = conn_params["tcp_connect_timeout"]
    if conn_params.get("ssl_server_dn_match") is False:
        kwargs["ssl_server_dn_match"] = False
    tls_ca: Any = conn_params.get("tls_ca")
    if tls_ca:
        kwargs["ssl_context"] = ssl_context("verify-ca", ca=str(tls_ca))
    return kwargs


def apply_call_timeout(connection: Any, conn_params: dict[str, Any]) -> Any:
    """Fija ``Connection.call_timeout`` (milisegundos; ``query_timeout``) si se pidió y devuelve la conexión."""
    call_timeout: Any = conn_params.get("call_timeout")
    if call_timeout:
        connection.call_timeout = int(call_timeout)
    return connection
