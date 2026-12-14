"""``CatalogReadinessFacts`` (8.0.0, U-14.4): hechos del catálogo para el readiness."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from util_bbdd.metadata.readiness_facts import CatalogReadinessFacts


def _conn(dialect: str, row: tuple[Any, ...] | None = None, *, fail: bool = False) -> MagicMock:
    conn = MagicMock()
    conn.dialect.name = dialect
    if fail:
        conn.execute.side_effect = OperationalError("sql", {}, Exception("sin permiso"))
    else:
        conn.execute.return_value.fetchone.return_value = row
    return conn


def test_sqlite_has_no_facts() -> None:
    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        facts = CatalogReadinessFacts(conn)
        assert (facts.temp_tables_privilege(), facts.compatibility_level(), facts.log_space()) == (None, None, None)
        assert facts.tablespace_quota() is None


def test_sqlserver_log_space() -> None:
    log = CatalogReadinessFacts(_conn("mssql", (42.5, 1))).log_space()
    assert log is not None
    assert (log.used_percent, log.percent_growth) == (42.5, True)


def test_sqlserver_log_space_without_permission() -> None:
    assert CatalogReadinessFacts(_conn("mssql", fail=True)).log_space() is None


def test_oracle_quota_unlimited_by_privilege() -> None:
    quota = CatalogReadinessFacts(_conn("oracle", ("USERS", 1, None, None))).tablespace_quota()
    assert quota is not None
    assert (quota.unlimited, quota.max_bytes, quota.used_bytes) == (True, None, 0)


def test_oracle_quota_minus_one_is_unlimited() -> None:
    quota = CatalogReadinessFacts(_conn("oracle", ("USERS", 0, -1, 100))).tablespace_quota()
    assert quota is not None and quota.unlimited


def test_oracle_without_quota() -> None:
    quota = CatalogReadinessFacts(_conn("oracle", ("USERS", 0, None, None))).tablespace_quota()
    assert quota is not None
    assert (quota.unlimited, quota.max_bytes) == (False, None)


def test_compatibility_level_failure_is_none() -> None:
    assert CatalogReadinessFacts(_conn("mssql", fail=True)).compatibility_level() is None
