"""Conexión sync directa de PostgreSQL (psycopg3): kwargs válidos para libpq (H2)."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from util_bbdd.connection.postgresql.connection_postgresql import PostgreSQLConnection

psycopg = pytest.importorskip("psycopg")

BASE: dict[str, Any] = {"host": "db", "user": "app", "password": "pw", "database": "ventas"}


def _connect_validating_conninfo(**kwargs: Any) -> dict[str, Any]:
    """Sustituto de psycopg.connect que valida los kwargs como libpq (sin red) y los devuelve."""
    psycopg.conninfo.make_conninfo(**kwargs)
    return kwargs


def test_database_is_passed_as_dbname() -> None:
    """``database`` no es una opción de libpq: psycopg.connect la rechazaba en toda conexión directa."""
    with patch("psycopg.connect", side_effect=_connect_validating_conninfo):
        kwargs = PostgreSQLConnection.connect(dict(BASE))
    assert kwargs["dbname"] == "ventas"
    assert "database" not in kwargs


def test_database_goes_as_dbname() -> None:
    with patch("psycopg.connect", side_effect=_connect_validating_conninfo):
        kwargs = PostgreSQLConnection.connect(BASE)
    assert kwargs["dbname"] == "ventas"
    assert "database" not in kwargs


def test_tls_files_go_with_libpq_names() -> None:
    with patch("psycopg.connect", side_effect=_connect_validating_conninfo):
        kwargs = PostgreSQLConnection.connect(
            {**BASE, "tls_mode": "verify-full", "tls_ca": "/ca.pem", "tls_cert": "/c.pem", "tls_key": "/k.pem"}
        )
    assert (kwargs["sslmode"], kwargs["sslrootcert"], kwargs["sslcert"], kwargs["sslkey"]) == (
        "verify-full",
        "/ca.pem",
        "/c.pem",
        "/k.pem",
    )


def test_schema_still_goes_to_options() -> None:
    with patch("psycopg.connect", side_effect=_connect_validating_conninfo):
        kwargs = PostgreSQLConnection.connect({**BASE, "schema": "ventas_s"})
    assert kwargs["options"] == "-c search_path=ventas_s"


@pytest.mark.parametrize(("keepalives", "expected"), [(True, 1), (False, 0)])
def test_boolean_options_are_sent_as_integers(keepalives: bool, expected: int) -> None:
    """libpq rechaza ``keepalives="True"`` en el servidor ("invalid integer value"); make_conninfo no lo detecta."""
    with patch("psycopg.connect", side_effect=_connect_validating_conninfo):
        kwargs = PostgreSQLConnection.connect({**BASE, "keepalives": keepalives})
    assert kwargs["keepalives"] == expected
    assert type(kwargs["keepalives"]) is int


def test_query_and_lock_timeouts_go_to_options_in_ms() -> None:
    """8.0.0: ``query_timeout``/``lock_timeout`` (s) → ``statement_timeout``/``lock_timeout`` (ms) de la sesión."""
    with patch("psycopg.connect", side_effect=_connect_validating_conninfo):
        kwargs = PostgreSQLConnection.connect({**BASE, "query_timeout": 30, "lock_timeout": 5})
    assert kwargs["options"] == "-c search_path=public -c statement_timeout=30000 -c lock_timeout=5000"
