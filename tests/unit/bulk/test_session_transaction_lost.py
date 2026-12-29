"""``bulk_session()`` en SQL Server cuando un error deshace la transacción entera y quien llama sigue (11.2.6)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from sqlalchemy.exc import DataError, DBAPIError

from util_bbdd.bulk._execution.session import SessionScope
from util_bbdd.exceptions import DatabaseOperationError

pytestmark = pytest.mark.unit


class _Connection:
    """Conexión con la transacción que diga ``current``; ``old``: servidor sin ``CURRENT_TRANSACTION_ID()``."""

    def __init__(self, dialect: str = "mssql", *, old: bool = False) -> None:
        self.dialect = SimpleNamespace(name=dialect)
        self.current: tuple[int, int] = (1, 100)
        self.old = old
        self.queries = 0

    def exec_driver_sql(self, sql: str) -> Any:
        self.queries += 1
        if self.old and "CURRENT_TRANSACTION_ID" in sql:
            raise DBAPIError(sql, None, Exception("195"))
        row = (self.current[0], 0) if self.old else self.current
        return SimpleNamespace(one=lambda: row)


def _fail(session: SessionScope, connection: _Connection, after: tuple[int, int], **kwargs: Any) -> DataError:
    error = DataError("INSERT", None, Exception("245"), **kwargs)
    with pytest.raises(DataError), session.guard():
        connection.current = after
        raise error
    return error


@pytest.mark.parametrize("after", [(1, 200), (0, 200)], ids=["otra", "ninguna"])
def test_the_session_stops_if_it_lost_rows(after: tuple[int, int]) -> None:
    session, connection = SessionScope(), _Connection()
    with session.bind(connection):
        with session.guard():
            session.rows.add(2)
        error = _fail(session, connection, after)

        assert "ha deshecho la transacción entera" in error.__notes__[0]
        for enter in (session.require_transaction, session.guard().__enter__):
            with pytest.raises(DatabaseOperationError) as info:
                enter()
            assert info.value.code == "BULK_SESSION_TRANSACTION_LOST"
            assert info.value.__cause__ is error
    with session.bind(_Connection()):
        session.require_transaction()  # la siguiente sesión empieza limpia


def test_it_can_go_on_if_there_was_nothing_to_lose() -> None:
    session, connection = SessionScope(), _Connection()
    with session.bind(connection):
        assert not hasattr(_fail(session, connection, (1, 200)), "__notes__")
        with session.guard():
            session.rows.add(1)
        _fail(session, connection, (1, 300))  # ahora sí: la transacción nueva también se vigila
        with pytest.raises(DatabaseOperationError):
            session.require_transaction()


def test_without_a_transaction_it_stops_even_with_nothing_loaded() -> None:
    session, connection = SessionScope(), _Connection()
    with session.bind(connection):
        _fail(session, connection, (0, 200))
        with pytest.raises(DatabaseOperationError):
            session.require_transaction()


def test_an_error_that_keeps_the_transaction_changes_nothing() -> None:
    session, connection = SessionScope(), _Connection()
    with session.bind(connection):
        session.rows.add(2)
        _fail(session, connection, (1, 100))
        _fail(session, connection, (1, 200), connection_invalidated=True)  # SQLAlchemy ya no deja usarla
        session.require_transaction()


def test_a_periodic_commit_starts_another_transaction() -> None:
    session, connection = SessionScope(), _Connection()
    with session.bind(connection):
        with session.guard():
            connection.current = (1, 200)
            session.transaction_started()
            session.rows.add(2)
        _fail(session, connection, (1, 200))
        session.require_transaction()


def test_autocommit_has_nothing_to_lose() -> None:
    session, connection = SessionScope(), _Connection()
    connection.current = (0, 100)
    with session.bind(connection):
        session.rows.add(2)
        _fail(session, connection, (0, 200))
        session.require_transaction()


def test_an_old_server_only_notices_that_there_is_no_transaction() -> None:
    session, connection = SessionScope(), _Connection(old=True)
    with session.bind(connection):
        session.rows.add(2)
        _fail(session, connection, (1, 200))
        session.require_transaction()
        _fail(session, connection, (0, 300))
        with pytest.raises(DatabaseOperationError):
            session.require_transaction()


def test_one_query_per_session_and_none_in_other_engines() -> None:
    for dialect, queries in (("mssql", 1), ("postgresql", 0)):
        session, connection = SessionScope(), _Connection(dialect)
        with session.bind(connection):
            for _ in range(3):
                with session.guard():
                    session.rows.add(1)
        assert connection.queries == queries
