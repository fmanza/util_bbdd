"""FAC-1: el Engine de SQLite espera por un bloqueo lo que dice ``lock_timeout``, como la conexión del manager."""

from __future__ import annotations

import asyncio

from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import text

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.exceptions import ConnectionError
from util_bbdd.factory import SQLAlchemyEngineFactory

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("extra", "milliseconds"), [({"lock_timeout": 1}, 1000), ({"lock_timeout": "0.25"}, 250), ({}, 5000)]
)
def test_sync_engine(tmp_path: Path, extra: dict[str, Any], milliseconds: int) -> None:
    with SyncDatabaseManager("sqlite", {"database": str(tmp_path / "a.db"), **extra}) as manager:
        with manager.get_sqlalchemy_engine().connect() as connection:
            assert connection.execute(text("PRAGMA busy_timeout")).scalar() == milliseconds
        assert manager.execute_custom_one("PRAGMA busy_timeout") == (milliseconds,)


@pytest.mark.parametrize("use_pool", [True, False])
def test_async_engine(tmp_path: Path, use_pool: bool) -> None:
    async def _scenario() -> Any:
        params = {"database": str(tmp_path / "a.db"), "lock_timeout": 1}
        async with AsyncDatabaseManager("sqlite", params, use_pool=use_pool) as manager:
            engine = await manager.get_sqlalchemy_engine()
            async with engine.connect() as connection:
                return (await connection.execute(text("PRAGMA busy_timeout"))).scalar()

    assert asyncio.run(_scenario()) == 1000


def test_the_engine_can_still_roll_back(tmp_path: Path) -> None:
    """La conexión del manager va en autocommit: el Engine no puede usarla, o ``rollback()`` no desharía nada."""
    engine = SQLAlchemyEngineFactory.create_engine("sqlite", {"database": str(tmp_path / "a.db")}, "")
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE t (id INTEGER)"))
        with engine.connect() as connection:
            connection.execute(text("INSERT INTO t VALUES (1)"))
            connection.rollback()
            assert connection.execute(text("SELECT COUNT(*) FROM t")).scalar() == 0
    finally:
        engine.dispose()


def test_an_invalid_lock_timeout_is_reported() -> None:
    with pytest.raises(ConnectionError, match="lock_timeout"):
        SQLAlchemyEngineFactory.create_engine("sqlite", {"database": ":memory:", "lock_timeout": "mucho"}, "")
