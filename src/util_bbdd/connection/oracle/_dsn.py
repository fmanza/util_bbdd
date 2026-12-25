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

    Un ``dsn`` explícito se envía tal cual, así que con ``protocol="tcps"`` tiene que pedirlo él (10.2.0): ver
    :func:`_check_dsn_tls`.

    Raises:
        InvalidArgumentError: Si no hay ``dsn`` ni ``service_name``/``sid``, o si el ``dsn`` no cumple ``tls_mode``
            (``CONNECTION_TLS_MODE_UNSUPPORTED``).
    """
    dsn: Any = conn_params.get("dsn")
    if dsn:
        if str(conn_params.get("protocol") or "tcp").lower() == "tcps":
            _check_dsn_tls(oracledb_module, str(dsn), verify_host=conn_params.get("ssl_server_dn_match") is not False)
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


def _check_dsn_tls(oracledb_module: Any, dsn: str, *, verify_host: bool) -> None:
    """Rechaza un ``dsn`` que conectaría con menos seguridad que la pedida en ``tls_mode`` (10.2.0, CON-2).

    python-oracledb hace lo que diga el ``dsn``: sin TCPS conecta en claro, y ``SSL_SERVER_DN_MATCH=OFF`` prevalece
    sobre el parámetro del mismo nombre. El análisis no conecta. El mensaje no incluye el ``dsn``, que puede llevar
    credenciales.
    """
    mode = "verify-full" if verify_host else "verify-ca"
    try:
        parsed: Any = oracledb_module.ConnectParams()
        parsed.parse_connect_string(dsn)
    except Exception:
        raise _dsn_tls_error(
            mode, "no se puede comprobar si el dsn cifra la conexión (alias de tnsnames.ora o LDAP)", ("disable",)
        ) from None
    if any(str(protocol).lower() != "tcps" for protocol in _as_list(parsed.protocol)):
        raise _dsn_tls_error(mode, "el dsn no usa TCPS en todas sus direcciones", ("disable",))
    if verify_host and not all(_as_list(parsed.ssl_server_dn_match)):
        raise _dsn_tls_error(mode, "el dsn desactiva SSL_SERVER_DN_MATCH", ("disable", "verify-ca"))


def _as_list(value: Any) -> list[Any]:
    """``ConnectParams`` da un valor suelto con una dirección y una lista con varias."""
    return value if isinstance(value, list) else [value]


def _dsn_tls_error(mode: str, reason: str, supported: tuple[str, ...]) -> InvalidArgumentError:
    return InvalidArgumentError(
        f"tls_mode={mode} no se cumple en oracle: {reason} (con este dsn: {', '.join(supported)})",
        code="CONNECTION_TLS_MODE_UNSUPPORTED",
        params={"db_type": "oracle", "driver": "oracledb", "value": mode, "supported": list(supported)},
    )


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
