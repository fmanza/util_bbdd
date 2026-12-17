"""El reintento con cursor binario avisa si no puede restaurar el juego de caracteres (tech-debt 2026-12-17, QW2)."""

import logging

from typing import Any

import pytest

from util_bbdd.executors.sync_query_executor import SyncQueryExecutor


class _FakeCursor:
    def __init__(self, conn: _FakeConn) -> None:
        self._conn = conn
        self._rows: list[tuple[Any, ...]] = []

    def execute(self, sql: str, params: dict[str, Any] | None = None) -> None:
        self._conn.executed.append(sql)
        if sql.startswith("SET NAMES") and sql != "SET NAMES 'binary'" and self._conn.fail_restore:
            raise RuntimeError("conexión caída")
        if not sql.startswith("SET NAMES"):
            self._rows = [(b"valor",)]

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows.pop(0) if self._rows else None

    def close(self) -> None:
        pass


class _FakeConn:
    character_set = "utf8mb4"

    def __init__(self, *, fail_restore: bool) -> None:
        self.fail_restore = fail_restore
        self.executed: list[str] = []

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)


def _retry(conn: _FakeConn) -> Any:
    executor = SyncQueryExecutor(connection_provider=lambda: conn, connection_releaser=lambda _c: None)
    return executor._retry_fetch_with_binary_cursor(
        conn=conn, sql="SELECT 1", params={}, expect_one=True, deadline=None, timeout_msg="timeout"
    )


def test_restaura_el_juego_de_caracteres_sin_avisar(caplog: pytest.LogCaptureFixture) -> None:
    conn = _FakeConn(fail_restore=False)
    with caplog.at_level(logging.WARNING):
        _retry(conn)
    assert conn.executed[-1] == "SET NAMES 'utf8mb4'"
    assert not [r for r in caplog.records if "No se pudo restaurar" in r.getMessage()]


def test_avisa_si_no_puede_restaurar_el_juego_de_caracteres(caplog: pytest.LogCaptureFixture) -> None:
    conn = _FakeConn(fail_restore=True)
    with caplog.at_level(logging.WARNING):
        result = _retry(conn)
    assert result is not None  # el fallo al restaurar no tapa el resultado ya leído
    avisos = [r for r in caplog.records if "No se pudo restaurar SET NAMES 'utf8mb4'" in r.getMessage()]
    assert len(avisos) == 1
    assert avisos[0].levelno == logging.WARNING
    assert avisos[0].exc_info is not None
