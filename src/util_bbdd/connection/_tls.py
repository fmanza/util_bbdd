"""``tls_mode`` común a todos los motores (8.0.0, G77 de util_bbdd_web) y su traducción a ``SSLContext``.

Modos, de menos a más seguro: ``disable`` (sin TLS), ``prefer`` (TLS si el servidor lo ofrece), ``require`` (TLS sin
validar el certificado), ``verify-ca`` (TLS validando la CA) y ``verify-full`` (CA y nombre del host). Cada motor
admite los que su driver puede cumplir (``options`` de ``tls_mode`` en :func:`~util_bbdd.connection.get_connection_spec`);
la traducción a los parámetros de cada driver está en su ``<Motor>ConnectionConfig.to_driver_kwargs``.
"""

from __future__ import annotations

import ssl

from typing import Any, Final, Literal

from .._core.exceptions import InvalidArgumentError

TlsMode = Literal["disable", "prefer", "require", "verify-ca", "verify-full"]
"""Modo TLS canónico."""

TLS_MODES: Final[tuple[TlsMode, ...]] = ("disable", "prefer", "require", "verify-ca", "verify-full")
"""Todos los modos, de menos a más seguro."""

VERIFYING_MODES: Final[frozenset[str]] = frozenset({"verify-ca", "verify-full"})
"""Modos que validan el certificado del servidor."""


def parse_tls_mode(params: dict[str, Any], db_type: str, default: TlsMode, supported: tuple[TlsMode, ...]) -> TlsMode:
    """``tls_mode`` de ``params`` (``default`` si no tiene valor), validado contra los modos del motor.

    Raises:
        InvalidArgumentError: ``CONNECTION_PARAM_INVALID`` si el modo no existe o el motor no lo admite.
    """
    raw: Any = params.get("tls_mode")
    mode: str = default if raw is None or str(raw).strip() == "" else str(raw).strip().lower()
    if mode not in supported:
        raise InvalidArgumentError(
            f"Parametro invalido para {db_type}: tls_mode={mode} (admitidos: {', '.join(supported)})",
            code="CONNECTION_PARAM_INVALID",
            params={"db_type": db_type, "param": "tls_mode", "value": mode, "supported": list(supported)},
        )
    return mode


def unsupported_tls_mode(db_type: str, driver: str, mode: str, supported: tuple[str, ...]) -> InvalidArgumentError:
    """Error de un modo que el motor admite pero no el driver en uso (p. ej. ``verify-full`` con MariaDB sync)."""
    return InvalidArgumentError(
        f"tls_mode={mode} no está disponible para {db_type} con el driver {driver} (admitidos: {', '.join(supported)})",
        code="CONNECTION_TLS_MODE_UNSUPPORTED",
        params={"db_type": db_type, "driver": driver, "value": mode, "supported": list(supported)},
    )


def ssl_context(mode: str, ca: str | None = None, cert: str | None = None, key: str | None = None) -> ssl.SSLContext:
    """``SSLContext`` de ``mode``: valida la CA en ``verify-*`` y el nombre del host solo en ``verify-full``.

    ``prefer`` y ``require`` cifran sin validar. Sin ``ca``, la validación usa el almacén del sistema. Se quita
    ``VERIFY_X509_STRICT`` (Python 3.13+), como PyMySQL: los certificados autogenerados de MySQL no lo pasan.
    """
    ctx = ssl.create_default_context(cafile=ca)
    ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    ctx.check_hostname = mode == "verify-full"
    ctx.verify_mode = ssl.CERT_REQUIRED if mode in VERIFYING_MODES else ssl.CERT_NONE
    if cert:
        ctx.load_cert_chain(cert, keyfile=key)
    return ctx


__all__: list[str] = [
    "TLS_MODES",
    "VERIFYING_MODES",
    "TlsMode",
    "parse_tls_mode",
    "ssl_context",
    "unsupported_tls_mode",
]
