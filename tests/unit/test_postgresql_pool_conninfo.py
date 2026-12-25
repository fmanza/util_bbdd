"""Tests de regresión CNX-01 (AUDIT_CODE 2026-09-22).

``PoolConnection.__create_pool()`` construía el ``conninfo`` de psycopg por interpolación
f-string sin URL-encoding: un ``user``/``password``/``database`` con caracteres reservados de
URI (``/``, ``#``, ``%``, espacios) se parseaba mal o cambiaba el destino real de la conexión.
"""

from __future__ import annotations

import logging

from typing import Any, cast

import pytest

from util_bbdd.connection.postgresql import pool_connection_postgresql


class _FakePsycopgPool:
    """Captura el conninfo pasado por PoolConnection sin conectar a una BD real."""

    last_conninfo: str | None = None

    def __init__(self, *, conninfo: str, **_kwargs: Any) -> None:
        _FakePsycopgPool.last_conninfo = conninfo
        self.wait_called = False

    def wait(self, timeout: float | None = None) -> None:
        self.wait_called = True


def _build_pool(monkeypatch: pytest.MonkeyPatch, conn_params: dict[str, Any]) -> str:
    monkeypatch.setattr(pool_connection_postgresql, "PsycopgConnectionPool", _FakePsycopgPool)

    pool = object.__new__(pool_connection_postgresql.PoolConnection)
    pool.logger = logging.getLogger(__name__)
    pool.pool_size = 5
    pool.max_overflow = 10
    pool.pool_timeout = 30
    pool.max_idle = 300
    pool.conn_params = cast(dict[str, "str | int | bool"], conn_params)

    pool._PoolConnection__create_pool()  # type: ignore[attr-defined]

    assert _FakePsycopgPool.last_conninfo is not None
    return _FakePsycopgPool.last_conninfo


def test_conninfo_url_encodes_password_with_reserved_characters(monkeypatch: pytest.MonkeyPatch) -> None:
    conninfo = _build_pool(
        monkeypatch,
        {"user": "app_user", "password": "p@ss/word#1", "host": "localhost", "port": 5432, "database": "mydb"},
    )

    params = _libpq_params(conninfo)
    assert (params["password"], params["host"], params["dbname"]) == ("p@ss/word#1", "localhost", "mydb")


def test_conninfo_url_encodes_user_and_database_with_slash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un '/' sin escapar en user/database desplazaba los componentes siguientes de la URI."""
    conninfo = _build_pool(
        monkeypatch,
        {"user": "dom/user", "password": "pw", "host": "localhost", "port": 5432, "database": "my/db"},
    )

    params = _libpq_params(conninfo)
    assert (params["user"], params["password"], params["host"]) == ("dom/user", "pw", "localhost")
    assert params["dbname"] == "my/db"


@pytest.mark.parametrize("value", ["a b", "a'b", "a\\b", "x' host=malo", "a=b", " "])
def test_conninfo_values_cannot_add_parameters(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    params = _libpq_params(_build_pool(monkeypatch, {**_BASE, "password": f"p{value}"}))
    assert (params["password"], params["host"]) == (f"p{value}", "localhost")


@pytest.mark.parametrize("host", ["h1,h2", "/var/run/postgresql", "::1", "[::1]"])
def test_conninfo_accepts_what_the_direct_connection_accepts(monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    """CON-9: varios hosts o un socket daban ``invalid integer value`` o apuntaban a otro sitio."""
    params = _libpq_params(_build_pool(monkeypatch, {**_BASE, "host": host}))
    assert (params["host"], params["port"]) == (host.strip("[]"), "5432")


def test_conninfo_without_credentials_omits_them(monkeypatch: pytest.MonkeyPatch) -> None:
    conninfo = _build_pool(
        monkeypatch,
        {"host": "localhost", "port": 5432, "database": "mydb"},
    )

    assert not {"user", "password"} & set(_libpq_params(conninfo))


# H6 (sesión 2026-09-29b): el conninfo solo llevaba user/password/host/port/database y ``options``; el pool ignoraba
# sslmode (sslmode="require" conectaba sin TLS), connect_timeout, keepalives, application_name, etc.
_BASE: dict[str, Any] = {"user": "u", "password": "pw", "host": "localhost", "port": 5432, "database": "mydb"}


def _driver(conn_params: dict[str, Any]) -> dict[str, Any]:
    """``conn_params`` del usuario → kwargs del pool (lo que ``PoolConnection.__init__`` guarda en ``conn_params``)."""
    from util_bbdd.connection.config import PostgreSQLPoolConfig

    return PostgreSQLPoolConfig.from_params(conn_params).to_driver_kwargs()


def _libpq_params(conninfo: str) -> dict[str, Any]:
    """Parámetros tal como los interpreta libpq (parser real de psycopg, sin conectar)."""
    psycopg = pytest.importorskip("psycopg")
    return dict(psycopg.conninfo.conninfo_to_dict(conninfo))


def test_conninfo_carries_sslmode_and_libpq_options(monkeypatch: pytest.MonkeyPatch) -> None:
    conninfo = _build_pool(
        monkeypatch,
        _driver(
            {
                **_BASE,
                "tls_mode": "verify-full",
                "tls_ca": "/ca.pem",
                "connect_timeout": 7,
                "application_name": "mi app",
                "schema": "ventas",
                "query_timeout": 30,
            }
        ),
    )
    params = _libpq_params(conninfo)
    assert params["sslmode"] == "verify-full"
    assert params["sslrootcert"] == "/ca.pem"
    assert params["connect_timeout"] == "7"
    assert params["application_name"] == "mi app"
    assert params["options"] == "-c search_path=ventas -c statement_timeout=30000"
    assert params["dbname"] == "mydb"


@pytest.mark.parametrize(("keepalives", "expected"), [(True, "1"), (False, "0")])
def test_conninfo_boolean_options_as_integers(monkeypatch: pytest.MonkeyPatch, keepalives: bool, expected: str) -> None:
    params = _libpq_params(_build_pool(monkeypatch, {**_BASE, "keepalives": keepalives}))
    assert params["keepalives"] == expected


def test_conninfo_excludes_pool_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    params = _libpq_params(
        _build_pool(
            monkeypatch,
            _driver(
                {**_BASE, "pool_size": 5, "pool_timeout": 30, "max_idle": 300, "max_overflow": 4, "pool_recycle": 60}
            ),
        )
    )
    assert params["dbname"] == "mydb"
    assert not {"pool_size", "pool_timeout", "max_idle", "max_overflow", "pool_recycle", "database"} & set(params)
