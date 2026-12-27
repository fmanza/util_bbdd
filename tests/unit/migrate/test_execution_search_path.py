"""``execute`` con un ``Engine`` recibido devuelve la conexión al pool con su ``search_path`` (sesión 2026-12-25)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from util_bbdd.exceptions import OperationCancelledError
from util_bbdd.migrate.ir.models import MigrationPlan
from util_bbdd.progress import CancellationToken, ProgressEvent

pytestmark = pytest.mark.unit

SET = 'SET search_path = "hr"'
RESTORE = "SELECT set_config('search_path', '\"$user\", o''brien', false)"


class _Connection:
    """Conexión de prueba: guarda lo ejecutado y falla en las sentencias que contengan ``fails``."""

    def __init__(self, fails: str | None = None) -> None:
        self.executed: list[str] = []
        self.fails = fails
        self.invalidated = False
        self.closed = False

    def cursor(self) -> _Connection:
        return self

    def execute(self, statement: str) -> None:
        self.executed.append(statement)
        if self.fails is not None and self.fails in statement:
            raise RuntimeError("fallo")

    def fetchone(self) -> tuple[str]:
        return ('"$user", o\'brien',)

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def close(self) -> None:
        self.closed = True

    def invalidate(self) -> None:
        self.invalidated = True


def _plan(*statements: str) -> MigrationPlan:
    emitter = MagicMock()
    emitter.emit_statements.return_value = list(statements)
    return MigrationPlan(
        tables=[], warnings=[], source_schema="s", source_engine="mysql", target_engine="postgresql", emitter=emitter
    )


def _engine(connection: _Connection) -> Any:
    engine = MagicMock(spec=["raw_connection", "dispose"])
    engine.raw_connection.return_value = connection
    return engine


def test_previous_search_path_is_restored() -> None:
    connection = _Connection()
    _plan(SET, "CREATE TABLE a (x INT)").execute(_engine(connection))
    assert connection.executed[-1] == RESTORE
    assert connection.closed and not connection.invalidated


def test_restored_after_a_failure() -> None:
    connection = _Connection(fails="CREATE TABLE")
    with pytest.raises(Exception, match="CREATE TABLE"):
        _plan(SET, "CREATE TABLE a (x INT)").execute(_engine(connection))
    assert connection.executed[-1] == RESTORE


def test_restored_after_a_cancellation() -> None:
    connection, token = _Connection(), CancellationToken()

    def cancel(event: ProgressEvent) -> None:
        if event.current == 1:
            token.cancel()

    with pytest.raises(OperationCancelledError):
        _plan(SET, "CREATE TABLE a (x INT)").execute(_engine(connection), on_progress=cancel, cancel_token=token)
    assert "CREATE TABLE a (x INT)" not in connection.executed
    assert connection.executed[-1] == RESTORE


@pytest.mark.parametrize("fails", ["current_setting", "set_config"])
def test_connection_is_discarded_if_it_cannot_be_restored(fails: str) -> None:
    connection = _Connection(fails=fails)
    _plan(SET, "CREATE TABLE a (x INT)").execute(_engine(connection))
    assert connection.invalidated and connection.closed


def test_nothing_extra_without_search_path_or_with_a_manager() -> None:
    connection = _Connection()
    _plan("CREATE TABLE a (x INT)").execute(_engine(connection))
    assert connection.executed == ["CREATE TABLE a (x INT)"]

    owned, manager = _Connection(), MagicMock()
    manager.get_sqlalchemy_engine.return_value.raw_connection.return_value = owned
    _plan(SET).execute(manager)
    assert owned.executed == [SET]
