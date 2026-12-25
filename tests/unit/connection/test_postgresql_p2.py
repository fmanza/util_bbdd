"""P2 P2–P6 de drivers-connections-audit (FASE 1, 2026-10-08): PostgreSQL.

- **P2**: asyncpg recibía ``sslmode`` convertido a booleano: se perdía la diferencia entre ``prefer``/``allow``/
  ``require``/``verify-*``. asyncpg acepta el ``sslmode`` de libpq como cadena.
- **P3**: el ``connect_timeout`` de la config no llegaba a asyncpg (su parámetro se llama ``timeout``).
- **P4**: ``schema`` se interpolaba en ``options=-c search_path=<schema>`` sin validar: un valor con espacios añadía
  otros ``-c`` (p. ej. ``"x -c statement_timeout=0"``).
- **P5**: la URI del pool (psycopg_pool) no ponía corchetes a hosts IPv6 (``postgresql://u:p@::1:5432/db``).
- **P6**: agotar el pool lanzaba ``psycopg_pool.PoolTimeout`` en vez de ``PoolTimeoutError`` (MySQL sí lo traducía).
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from psycopg.conninfo import conninfo_to_dict

from util_bbdd._core.exceptions import PoolTimeoutError
from util_bbdd.connection.config import PostgreSQLConnectionConfig
from util_bbdd.connection.params import ConnectionParamsManager
from util_bbdd.connection.postgresql import pool_connection_postgresql
from util_bbdd.connection.postgresql.async_connection_postgresql import AsyncPostgreSQLConnection

BASE: dict[str, Any] = {"host": "h", "user": "u", "password": "p", "database": "d"}


def _async_kwargs(**extra: Any) -> dict[str, Any]:
    sanitized = ConnectionParamsManager.sanitize_for_connection("postgresql", {**BASE, **extra})
    return AsyncPostgreSQLConnection._map_connect_kwargs(sanitized)


@pytest.mark.parametrize("tls_mode", ["disable", "prefer", "require", "verify-ca", "verify-full"])
def test_asyncpg_receives_tls_mode_as_libpq_string(tls_mode: str) -> None:
    assert _async_kwargs(tls_mode=tls_mode)["ssl"] == tls_mode


def test_asyncpg_default_tls_mode_is_prefer() -> None:
    assert _async_kwargs()["ssl"] == "prefer"


@pytest.mark.parametrize(("tls_mode", "check_hostname"), [("verify-ca", False), ("verify-full", True)])
def test_asyncpg_with_a_ca_receives_an_ssl_context(tls_mode: str, check_hostname: bool) -> None:
    import ssl

    import certifi

    ctx = _async_kwargs(tls_mode=tls_mode, tls_ca=certifi.where())["ssl"]
    assert isinstance(ctx, ssl.SSLContext)
    assert (ctx.verify_mode, ctx.check_hostname) == (ssl.CERT_REQUIRED, check_hostname)


@pytest.mark.parametrize(("with_ca", "expected"), [(True, True), (False, False)])
def test_asyncpg_require_validates_the_ca_like_libpq(with_ca: bool, expected: bool) -> None:
    """CON-15: con ``require`` y CA, psycopg valida y asyncpg cifraba sin validar."""
    import ssl

    import certifi

    received = _async_kwargs(tls_mode="require", **({"tls_ca": certifi.where()} if with_ca else {}))["ssl"]
    if not expected:
        assert received == "require"
        return
    assert (received.verify_mode, received.check_hostname) == (ssl.CERT_REQUIRED, False)


def test_asyncpg_receives_query_and_lock_timeouts_as_server_settings() -> None:
    settings = _async_kwargs(query_timeout=30, lock_timeout=5)["server_settings"]
    assert (settings["statement_timeout"], settings["lock_timeout"]) == ("30000", "5000")


def test_asyncpg_receives_connect_timeout() -> None:
    assert _async_kwargs(connect_timeout=7)["timeout"] == 7


@pytest.mark.parametrize("schema", ["x -c statement_timeout=0", "a;b", "sales'", "two words"])
def test_unsafe_schema_is_rejected(schema: str) -> None:
    with pytest.raises(ValueError, match="schema"):
        PostgreSQLConnectionConfig.from_params({**BASE, "schema": schema})


@pytest.mark.parametrize("schema", ["public", "ventas_2026", "app,public", "$user,public"])
def test_valid_schema_lists_are_accepted(schema: str) -> None:
    config = PostgreSQLConnectionConfig.from_params({**BASE, "schema": schema})

    assert config.to_driver_kwargs()["options"] == f"-c search_path={schema}"


def _capture_pool(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def _pool(**kwargs: Any) -> Any:
        captured.update(kwargs)
        pool = MagicMock()
        captured["pool"] = pool
        return pool

    monkeypatch.setattr(pool_connection_postgresql, "HAS_PSYCOPG_POOL", True)
    monkeypatch.setattr(pool_connection_postgresql, "PsycopgConnectionPool", _pool, raising=False)
    return captured


@pytest.mark.parametrize(
    ("host", "expected"),
    [("::1", "::1"), ("[::1]", "::1"), ("[::1],[::2]", "::1,::2"), ("db1, [::2]", "db1,::2")],
)
def test_pool_ipv6_host(monkeypatch: pytest.MonkeyPatch, host: str, expected: str) -> None:
    captured = _capture_pool(monkeypatch)

    pool_connection_postgresql.PoolConnection({**BASE, "host": host})._closed = True

    params = conninfo_to_dict(captured["conninfo"])
    assert (params["host"], params["port"]) == (expected, "5432")


def test_pool_timeout_is_translated_to_pool_timeout_error(monkeypatch: pytest.MonkeyPatch) -> None:
    psycopg_pool = pytest.importorskip("psycopg_pool")
    captured = _capture_pool(monkeypatch)
    pool = pool_connection_postgresql.PoolConnection({**BASE, "pool_timeout": 3})
    captured["pool"].getconn.side_effect = psycopg_pool.PoolTimeout("couldn't get a connection after 3.00 sec")

    with pytest.raises(PoolTimeoutError):
        pool.get_connection()
    pool._closed = True
