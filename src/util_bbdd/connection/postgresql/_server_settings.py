"""Traducción de opciones libpq (psycopg3) a server_settings (asyncpg).

CNX-04 (AUDIT_CODE 2026-09-22): la versión sync (psycopg3) aplica
``schema``/``options``/``application_name`` vía los parámetros libpq ``options=``
y ``application_name=`` (ver ``PostgreSQLConnectionConfig.to_driver_kwargs`` en
``connection/config.py``, que ya combina ``schema`` → ``-c search_path=...`` con
cualquier ``options`` de usuario en un único string). La versión async los
descartaba en silencio porque ``asyncpg.connect()``/``asyncpg.create_pool()`` no
aceptan esas claves directamente — requieren ``server_settings`` (dict plano de
parámetros de sesión del servidor), compartido aquí entre conexión directa y pool.
"""

from __future__ import annotations

import ssl

from typing import Any

from .._tls import ssl_context


def parse_libpq_options(options: str) -> dict[str, str]:
    """Parsea un string de opciones libpq estilo ``-c clave=valor`` a dict.

    Solo reconoce el patrón ``-c clave=valor`` (el uso más común, generado por
    ``PostgreSQLConnectionConfig.to_driver_kwargs()`` para ``schema``/``options``);
    formas más complejas de libpq (comillas anidadas, escapes) no se soportan —
    se ignoran silenciosamente en vez de fallar la conexión.
    """
    settings: dict[str, str] = {}
    for fragment in options.split("-c "):
        fragment = fragment.strip()
        if not fragment or "=" not in fragment:
            continue
        key, _, value = fragment.partition("=")
        key = key.strip()
        value = value.strip()
        if key and value:
            settings[key] = value
    return settings


def build_server_settings(conn_params: dict[str, Any]) -> dict[str, str]:
    """Construye ``server_settings`` para asyncpg desde parámetros ya saneados.

    ``conn_params`` debe venir de ``ConnectionParamsManager.sanitize_for_connection``/
    ``sanitize_for_pool`` (ya en formato psycopg3: ``options``/``application_name``).
    """
    settings: dict[str, str] = {}

    options: Any = conn_params.get("options")
    if options:
        settings.update(parse_libpq_options(str(options)))

    application_name: Any = conn_params.get("application_name")
    if application_name:
        settings["application_name"] = str(application_name)

    return settings


def asyncpg_connect_timeout(conn_params: dict[str, Any]) -> float | None:
    """``timeout`` de ``asyncpg.connect``: ``connect_timeout``, con ``0`` como «sin límite», igual que en libpq."""
    return conn_params.get("connect_timeout") or None


def asyncpg_ssl(conn_params: dict[str, Any]) -> str | ssl.SSLContext | None:
    """Argumento ``ssl`` de asyncpg desde ``sslmode``/``sslrootcert``/``sslcert``/``sslkey`` saneados (8.0.0).

    asyncpg acepta el ``sslmode`` de libpq como cadena, pero no los ficheros: con alguno y un modo que cifra
    siempre (``require``/``verify-*``) se pasa un ``SSLContext`` equivalente (:func:`~util_bbdd.connection._tls.ssl_context`).
    ``require`` con ``sslrootcert`` valida la CA, como ``verify-ca``: es lo que hace libpq, y por tanto el camino sync
    (10.2.0, CON-15).
    """
    mode: Any = conn_params.get("sslmode")
    if mode is None:
        return None
    mode = str(mode).lower()
    ca, cert, key = (conn_params.get(name) for name in ("sslrootcert", "sslcert", "sslkey"))
    if (ca or cert) and mode in {"require", "verify-ca", "verify-full"}:
        return ssl_context("verify-ca" if ca and mode == "require" else mode, ca=ca, cert=cert, key=key)
    return str(mode)


__all__: list[str] = ["asyncpg_connect_timeout", "asyncpg_ssl", "build_server_settings", "parse_libpq_options"]
