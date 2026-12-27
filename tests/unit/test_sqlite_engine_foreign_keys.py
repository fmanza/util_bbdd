"""El Engine de SQLite comprueba las claves foráneas, como el manager (M-1, 11.0.0)."""

from __future__ import annotations

import sqlite3

from collections.abc import Iterator
from pathlib import Path

import pandas as pd
import pytest

from sqlalchemy import Engine, event, text
from sqlalchemy.exc import IntegrityError

from util_bbdd import AsyncDatabaseManager, BulkCrud, DumpOrchestrator, SyncDatabaseManager
from util_bbdd.dump import DumpConfig
from util_bbdd.factory import AsyncSQLAlchemyEngineFactory, SQLAlchemyEngineFactory

pytestmark = pytest.mark.unit

DDL = """
CREATE TABLE padre (id INTEGER PRIMARY KEY, v TEXT);
CREATE TABLE hija (id INTEGER PRIMARY KEY, padre_id INTEGER REFERENCES padre(id) ON DELETE CASCADE);
INSERT INTO padre VALUES (1, 'a'), (2, 'b');
INSERT INTO hija VALUES (1, 1), (2, 1), (3, 2);
"""


@pytest.fixture
def database(tmp_path: Path) -> str:
    path = tmp_path / "datos.db"
    connection = sqlite3.connect(path)
    connection.executescript(DDL)
    connection.close()
    return str(path)


@pytest.fixture
def engine(database: str) -> Iterator[Engine]:
    created = SQLAlchemyEngineFactory.create_engine("sqlite", {"database": database}, database)
    yield created
    created.dispose()


def _children(engine: Engine) -> list[int]:
    with engine.connect() as conn:
        return list(conn.execute(text("SELECT id FROM hija ORDER BY id")).scalars())


def test_an_orphan_row_is_rejected(engine: Engine) -> None:
    with pytest.raises(IntegrityError):
        BulkCrud(engine).bulk_insert_from_df(pd.DataFrame({"id": [9], "padre_id": [99]}), "hija")
    assert _children(engine) == [1, 2, 3]


def test_deleting_a_parent_deletes_its_children(engine: Engine) -> None:
    BulkCrud(engine).bulk_delete_from_df(pd.DataFrame({"id": [1]}), "padre")
    assert _children(engine) == [3]


def test_every_connection_enforces_them(engine: Engine) -> None:
    opened = [engine.connect() for _ in range(4)]
    try:
        assert {conn.execute(text("PRAGMA foreign_keys")).scalar_one() for conn in opened} == {1}
    finally:
        for conn in opened:
            conn.close()


def test_in_memory() -> None:
    engine = SQLAlchemyEngineFactory.create_engine("sqlite", {"database": ":memory:"}, ":memory:")
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
    engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("use_pool", [True, False])
async def test_the_async_engine_enforces_them(database: str, use_pool: bool) -> None:
    engine = await AsyncSQLAlchemyEngineFactory.create_engine(
        "sqlite", {"database": database}, database, use_pool=use_pool
    )
    try:
        with pytest.raises(IntegrityError):
            async with engine.begin() as conn:
                await conn.execute(text("INSERT INTO hija VALUES (9, 99)"))
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_the_engine_of_both_managers(database: str) -> None:
    with SyncDatabaseManager("sqlite", {"database": database}) as manager:
        with manager.get_sqlalchemy_engine().connect() as conn:
            assert conn.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
    async with AsyncDatabaseManager("sqlite", {"database": database}) as async_manager:
        async_engine = await async_manager.get_sqlalchemy_engine()
        async with async_engine.connect() as async_conn:
            assert (await async_conn.execute(text("PRAGMA foreign_keys"))).scalar_one() == 1


def test_they_can_be_turned_off(engine: Engine) -> None:
    """El evento de la guía de conexión, con ``OFF``."""
    event.listen(engine, "connect", lambda raw, _record: raw.execute("PRAGMA foreign_keys = OFF"))
    engine.dispose()
    BulkCrud(engine).bulk_insert_from_df(pd.DataFrame({"id": [9], "padre_id": [99]}), "hija")
    assert _children(engine) == [1, 2, 3, 9]


@pytest.mark.parametrize("truncate", [False, True])
def test_a_dump_with_the_library_engine(tmp_path: Path, database: str, engine: Engine, truncate: bool) -> None:
    """Una autorreferencia fuera de orden se carga, y el Engine sigue comprobando las claves después."""
    source = SQLAlchemyEngineFactory.create_engine("sqlite", {"database": ":memory:"}, ":memory:")
    ddl = "CREATE TABLE emp (id INTEGER PRIMARY KEY, jefe INTEGER REFERENCES emp(id))"
    for current in (source, engine):
        with current.begin() as conn:
            conn.execute(text(ddl))
    with source.begin() as conn:
        conn.execute(text("INSERT INTO emp VALUES (1, 3), (2, 1), (3, NULL)"))
    config = DumpConfig(
        source_engine=source, target_engine=engine, tables=["emp"], truncate_target=truncate, output_dir=tmp_path
    )
    result = DumpOrchestrator(config).run()
    source.dispose()
    assert [t.status for t in result.table_results] == ["success"]
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text("INSERT INTO emp VALUES (9, 99)"))
