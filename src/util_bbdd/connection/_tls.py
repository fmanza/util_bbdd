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
from ._advisory import AdvisoryFinding, advice

TlsMode = Literal["disable", "prefer", "require", "verify-ca", "verify-full"]
"""Modo TLS canónico."""

TLS_MODES: Final[tuple[TlsMode, ...]] = ("disable", "prefer", "require", "verify-ca", "verify-full")
"""Todos los modos, de menos a más seguro."""

VERIFYING_MODES: Final[frozenset[str]] = frozenset({"verify-ca", "verify-full"})
"""Modos que validan el certificado del servidor."""

_DEFAULT_MODES: Final[dict[str, TlsMode]] = {
    "mariadb": "disable",
    "mysql": "prefer",
    "oracle": "disable",
    "postgresql": "prefer",
}
"""``tls_mode`` por defecto de los motores que admiten ficheros TLS."""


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


def tls_file_findings(db_type: str, params: dict[str, Any]) -> list[AdvisoryFinding]:
    """Ficheros TLS indicados que no protegen lo que parece (10.2.0, CON-4): un WARNING por problema.

    ``tls_ca`` sin un ``tls_mode`` que la use no valida nada, y quien la indica cree que sí. Los usa el asesor; al
    conectar son un error (:func:`reject_unused_tls_files`).

    Args:
        db_type: Motor.
        params: Parámetros de conexión. Sin ``tls_mode``, el modo por defecto del motor.
    """
    given = [name for name in ("tls_ca", "tls_cert", "tls_key") if str(params.get(name) or "").strip()]
    if db_type not in _DEFAULT_MODES or not given:
        return []
    mode = str(params.get("tls_mode") or "").strip().lower() or _DEFAULT_MODES[db_type]

    def finding(names: list[str], code: str) -> AdvisoryFinding:
        joined = ", ".join(names)
        return AdvisoryFinding(
            level="WARNING", param="tls_files", current=joined, **advice(code, params=joined, mode=mode)
        )

    if mode == "disable" or (mode == "prefer" and db_type == "mysql"):
        return [finding(given, "tls_files_unused")]
    found: list[AdvisoryFinding] = []
    # libpq valida con ``require`` si hay CA; con ``prefer``, si la validación falla sigue sin cifrar.
    if "tls_ca" in given and mode not in VERIFYING_MODES and not (mode == "require" and db_type == "postgresql"):
        found.append(finding(["tls_ca"], "tls_ca_not_enforced"))
    if "tls_key" in given and "tls_cert" not in given:
        found.append(finding(["tls_key"], "tls_key_without_cert"))
    return found


def reject_unused_tls_files(db_type: str, params: dict[str, Any]) -> None:
    """Rechaza los ficheros TLS que no protegen lo que parece (11.0.0): :func:`tls_file_findings`, como error.

    Un ``tls_mode`` que el motor no admite se deja pasar: :func:`parse_tls_mode` da su propio error, más preciso.

    Raises:
        InvalidArgumentError: ``CONNECTION_TLS_FILES_UNUSED``, con todos los problemas en el mensaje.
    """
    findings = tls_file_findings(db_type, params)
    if not findings:
        return
    from .spec import get_connection_spec  # spec importa config, que importa este módulo

    mode = str(params.get("tls_mode") or "").strip().lower() or _DEFAULT_MODES[db_type]
    if mode not in {option.value for option in get_connection_spec(db_type).param("tls_mode").options}:
        return
    files = [str(item.current) for item in findings]
    problems = ". ".join(item.recommendation for item in findings)
    raise InvalidArgumentError(
        f"Certificados TLS sin efecto en {db_type}: {problems}. Si no los necesitas, quita {', '.join(files)}",
        code="CONNECTION_TLS_FILES_UNUSED",
        params={"db_type": db_type, "mode": mode, "files": ", ".join(files).split(", ")},
    )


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
    "reject_unused_tls_files",
    "ssl_context",
    "tls_file_findings",
    "unsupported_tls_mode",
]
