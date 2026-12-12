"""P1 Q1 de drivers-connections-audit (FASE 1, 2026-10-08): cifrado de SQL Server.

- Con pymssql (driver por defecto) ``_connect_pymssql`` descartaba ``encryption``: ``encryption="mandatory"`` no tenía
  efecto. pymssql (FreeTDS) acepta ``off`` / ``request`` / ``require``, pero hay builds de FreeTDS (wheel de Windows,
  FreeTDS 1.4.27, comprobado contra el banco) que aceptan ``require`` y no cifran: con ``mandatory`` se verifica la
  sesión con ``sys.dm_exec_connections.encrypt_option`` y se falla si no va cifrada (sin ``VIEW SERVER STATE``
  solo se avisa).
- pyodbc / aioodbc: la cadena ODBC llevaba ``Server={host},puerto`` (el puerto fuera de las llaves del escapado
  CNX-02), que el Driver Manager rechaza (``01S00``): ninguna conexión pyodbc/aioodbc de la librería conectaba.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from util_bbdd._core.exceptions import ConnectionError
from util_bbdd.connection.sqlserver.async_connection_sqlserver import AsyncSQLServerConnection
from util_bbdd.connection.sqlserver.connection_sqlserver import SQLServerConnection

BASE: dict[str, Any] = {"host": "h", "user": "u", "password": "p", "database": "d"}


class _Cursor:
    def __init__(self, conn: _Connection) -> None:
        self._conn = conn

    def execute(self, sql: str) -> None:
        if self._conn.permission_error:
            raise PermissionError("VIEW SERVER STATE permission was denied")
        self._conn.executed.append(sql)

    def fetchone(self) -> tuple[Any, ...]:
        return (self._conn.encrypt_option,)

    def close(self) -> None:
        return None


class _Connection:
    def __init__(self, encrypt_option: str) -> None:
        self.encrypt_option = encrypt_option
        self.executed: list[str] = []
        self.closed = False
        self.permission_error = False

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def close(self) -> None:
        self.closed = True


def _fake_pymssql(monkeypatch: pytest.MonkeyPatch, encrypt_option: str = "TRUE") -> tuple[dict[str, Any], _Connection]:
    pymssql = pytest.importorskip("pymssql")
    received: dict[str, Any] = {}
    conn = _Connection(encrypt_option)

    def _connect(**kwargs: Any) -> _Connection:
        received.update(kwargs)
        return conn

    monkeypatch.setattr(pymssql, "connect", _connect)
    return received, conn


@pytest.mark.parametrize(("tls_mode", "expected"), [("require", "require"), ("disable", "off")])
def test_pymssql_receives_explicit_encryption(monkeypatch: pytest.MonkeyPatch, tls_mode: str, expected: str) -> None:
    received, _conn = _fake_pymssql(monkeypatch, encrypt_option="TRUE")

    SQLServerConnection.connect({**BASE, "tls_mode": tls_mode}, driver="pymssql")

    assert received["encryption"] == expected


def test_pymssql_optional_encryption_keeps_freetds_default(monkeypatch: pytest.MonkeyPatch) -> None:
    received, conn = _fake_pymssql(monkeypatch)

    SQLServerConnection.connect({**BASE, "tls_mode": "prefer"}, driver="pymssql")

    assert "encryption" not in received
    assert conn.executed == []  # sin verificación extra fuera de "mandatory"


def test_pymssql_never_receives_odbc_only_options(monkeypatch: pytest.MonkeyPatch) -> None:
    received, _conn = _fake_pymssql(monkeypatch)

    SQLServerConnection.connect({**BASE, "tls_mode": "prefer", "use_mars": True}, driver="pymssql")

    assert not {"trust_cert", "use_mars", "driver_name", "sql_server_driver"} & set(received)


def test_pymssql_mandatory_encryption_accepts_encrypted_session(monkeypatch: pytest.MonkeyPatch) -> None:
    _received, conn = _fake_pymssql(monkeypatch, encrypt_option="TRUE")

    assert SQLServerConnection.connect({**BASE, "tls_mode": "require"}, driver="pymssql") is conn
    assert conn.executed == [SQLServerConnection._ENCRYPT_OPTION_SQL]


def test_pymssql_mandatory_encryption_fails_closed_on_plain_session(monkeypatch: pytest.MonkeyPatch) -> None:
    _received, conn = _fake_pymssql(monkeypatch, encrypt_option="FALSE")

    with pytest.raises(ConnectionError, match="mandatory"):
        SQLServerConnection.connect({**BASE, "tls_mode": "require"}, driver="pymssql")
    assert conn.closed is True


def test_pyodbc_connection_string_keeps_port_inside_server_braces(monkeypatch: pytest.MonkeyPatch) -> None:
    pyodbc = pytest.importorskip("pyodbc")
    received: dict[str, Any] = {}
    monkeypatch.setattr(pyodbc, "connect", lambda conn_str, **_kwargs: received.update(conn_str=conn_str) or "conn")

    SQLServerConnection.connect({**BASE, "port": 51433}, driver="pyodbc")

    assert "Server={h,51433};" in received["conn_str"]


def test_aioodbc_dsn_keeps_port_inside_server_braces() -> None:
    dsn = AsyncSQLServerConnection._build_dsn({**BASE, "port": 51433})

    assert "Server={h,51433};" in dsn


@pytest.mark.parametrize(
    ("tls_mode", "encryption", "odbc_value"),
    [("verify-full", "mandatory", "yes"), ("prefer", "optional", "no"), ("disable", "off", "no")],
)
def test_odbc_encrypt_uses_values_valid_in_driver_17_and_18(
    monkeypatch: pytest.MonkeyPatch, tls_mode: str, encryption: str, odbc_value: str
) -> None:
    """ODBC Driver 18 rechaza ``Encrypt=off`` y Driver 17 solo admite yes/no (comprobado contra el banco)."""
    pyodbc = pytest.importorskip("pyodbc")
    received: dict[str, Any] = {}
    monkeypatch.setattr(pyodbc, "connect", lambda conn_str, **_kwargs: received.update(conn_str=conn_str) or "conn")

    SQLServerConnection.connect({**BASE, "tls_mode": tls_mode}, driver="pyodbc")

    assert f"Encrypt={odbc_value};" in received["conn_str"]
    assert f"Encrypt={odbc_value};" in AsyncSQLServerConnection._build_dsn({**BASE, "encryption": encryption})


def test_pymssql_mandatory_encryption_only_warns_without_view_server_state(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _received, conn = _fake_pymssql(monkeypatch, encrypt_option="FALSE")
    conn.permission_error = True

    assert SQLServerConnection.connect({**BASE, "tls_mode": "require"}, driver="pymssql") is conn
    assert conn.closed is False
    assert "VIEW SERVER STATE" in caplog.text


@pytest.mark.parametrize(("tls_mode", "encrypt", "trust"), [("require", "yes", "yes"), ("verify-full", "yes", "no")])
def test_pyodbc_tls_mode(monkeypatch: pytest.MonkeyPatch, tls_mode: str, encrypt: str, trust: str) -> None:
    """8.0.0: ``require`` cifra sin validar (TrustServerCertificate=yes); ``verify-full`` valida."""
    pyodbc = pytest.importorskip("pyodbc")
    received: dict[str, Any] = {}
    monkeypatch.setattr(pyodbc, "connect", lambda conn_str, **_kwargs: received.update(conn_str=conn_str) or "conn")

    SQLServerConnection.connect({**BASE, "tls_mode": tls_mode}, driver="pyodbc")

    assert f"Encrypt={encrypt};TrustServerCertificate={trust};" in received["conn_str"]


def test_pyodbc_connect_and_query_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    """``timeout`` de ``pyodbc.connect`` es el de login; el de consulta es ``Connection.timeout`` (8.0.0)."""
    pyodbc = pytest.importorskip("pyodbc")
    conn = MagicMock()
    received: dict[str, Any] = {}

    def _connect(conn_str: str, **kwargs: Any) -> Any:
        received.update(kwargs)
        return conn

    monkeypatch.setattr(pyodbc, "connect", _connect)

    SQLServerConnection.connect({**BASE, "connect_timeout": 7, "query_timeout": 30}, driver="pyodbc")

    assert received["timeout"] == 7
    assert conn.timeout == 30


def test_pymssql_rejects_verify_full() -> None:
    from util_bbdd.exceptions import InvalidArgumentError

    with pytest.raises(InvalidArgumentError) as info:
        SQLServerConnection.connect({**BASE, "tls_mode": "verify-full"}, driver="pymssql")
    assert info.value.code == "CONNECTION_TLS_MODE_UNSUPPORTED"


def test_pymssql_connect_and_query_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    received, _conn = _fake_pymssql(monkeypatch)

    SQLServerConnection.connect({**BASE, "connect_timeout": 7, "query_timeout": 30}, driver="pymssql")

    assert (received["login_timeout"], received["timeout"]) == (7, 30)


@pytest.mark.asyncio
async def test_aioodbc_query_timeout_hook() -> None:
    raw = MagicMock()
    hook = AsyncSQLServerConnection.query_timeout_hook({"timeout": 30})
    assert hook is not None
    await hook(raw)
    assert raw.timeout == 30
    assert AsyncSQLServerConnection.query_timeout_hook({"timeout": 0}) is None
