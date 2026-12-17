"""``AsyncDatabaseManager(queries_file=...)`` (9.0.0): consultas con nombre en async, como en el manager sync."""

from __future__ import annotations

import json
import sqlite3

from pathlib import Path

import pytest

from util_bbdd import AsyncDatabaseManager
from util_bbdd.exceptions import DatabaseConfigurationError, QueryNotFoundError, ValidationError

QUERIES = {
    "sqlite": {
        "contar_items": "SELECT COUNT(*) AS total FROM items",
        "item_por_id": "SELECT id, nombre FROM items WHERE id = {item_id}",
    }
}


def _write_queries(tmp_path: Path) -> Path:
    path = tmp_path / "queries.json"
    path.write_text(json.dumps(QUERIES), encoding="utf-8")
    return path


@pytest.mark.asyncio
async def test_async_manager_runs_named_queries_from_queries_file(tmp_path: Path) -> None:
    db = str(tmp_path / "a.db")
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, nombre TEXT)")
        conn.execute("INSERT INTO items (id, nombre) VALUES (1, 'a'), (2, 'b')")
    async with AsyncDatabaseManager("sqlite", {"database": db}, queries_file=_write_queries(tmp_path)) as manager:
        total = await manager.execute_query_one("contar_items")
        rows = await manager.execute_query_many("item_por_id", item_id=2)

    # Las consultas con nombre en async devuelven tuplas del driver (igual que en el manager sync).
    assert total is not None and total[0] == 2
    assert [tuple(r) for r in rows] == [(2, "b")]


@pytest.mark.asyncio
async def test_async_manager_named_queries_survive_reinit(tmp_path: Path) -> None:
    """``init()`` recrea el executor tras ``close()``: el catálogo cargado se conserva."""
    db = str(tmp_path / "a.db")
    manager = AsyncDatabaseManager("sqlite", {"database": db}, queries_file=_write_queries(tmp_path))
    await manager.init()
    await manager.close()
    await manager.init()
    try:
        assert "contar_items" in await manager.get_available_queries()
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_async_manager_without_queries_file_has_no_named_queries(tmp_path: Path) -> None:
    async with AsyncDatabaseManager("sqlite", {"database": str(tmp_path / "a.db")}) as manager:
        with pytest.raises(QueryNotFoundError):
            await manager.execute_query_many("contar_items")


def test_async_manager_missing_queries_file_fails_in_constructor(tmp_path: Path) -> None:
    with pytest.raises(DatabaseConfigurationError):
        AsyncDatabaseManager("sqlite", {"database": ":memory:"}, queries_file=tmp_path / "no_existe.json")


def test_async_manager_invalid_queries_file_is_a_validation_error(tmp_path: Path) -> None:
    path = tmp_path / "mal.json"
    path.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(ValidationError):
        AsyncDatabaseManager("sqlite", {"database": ":memory:"}, queries_file=path)
