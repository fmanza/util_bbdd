"""COR-06: un LOB que Oracle no puede leer es un error, no un texto vacío (sync y async).

El caso es un ``BFILE`` cuyo fichero no existe en el servidor. Requiere ``UTIL_BBDD_TEST_ORACLE_ADMIN_URL`` (crea y borra un
``DIRECTORY`` propio).
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator
from typing import Any

import pytest

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.exceptions import DatabaseOperationError

ENV = "UTIL_BBDD_TEST_ORACLE_ADMIN_URL"
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.environ.get(ENV), reason=f"{ENV} no definida"),
]

DIRECTORY = f"ZZ_DIR_{uuid.uuid4().hex[:8].upper()}"
UNREADABLE = f"SELECT 1, BFILENAME('{DIRECTORY}', 'no_existe.txt') FROM dual"
READABLE = "SELECT 1, TO_CLOB('texto'), EMPTY_CLOB(), TO_CLOB(NULL) FROM dual"


@pytest.fixture(scope="module")
def params() -> Iterator[dict[str, Any]]:
    url = make_url(os.environ[ENV])
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.exec_driver_sql(f"CREATE DIRECTORY {DIRECTORY} AS '/tmp'")
    try:
        yield {
            "host": url.host,
            "port": url.port,
            "user": url.username,
            "password": url.password,
            "service_name": url.query.get("service_name") or url.database,
        }
    finally:
        with engine.begin() as conn:
            conn.exec_driver_sql(f"DROP DIRECTORY {DIRECTORY}")
        engine.dispose()


def _check(rows: list[Any]) -> None:
    ((number, text, empty, null),) = rows
    assert (number, text, empty or "", null) == (1, "texto", "", None)


def test_sync_unreadable_lob_is_an_error(params: dict[str, Any]) -> None:
    with SyncDatabaseManager("oracle", params, use_pool=False) as manager:
        with pytest.raises(DatabaseOperationError):
            manager.execute_custom_many(UNREADABLE)
        _check(manager.execute_custom_many(READABLE))  # la conexión sigue sirviendo


@pytest.mark.asyncio
async def test_async_unreadable_lob_is_an_error(params: dict[str, Any]) -> None:
    async with AsyncDatabaseManager("oracle", params) as manager:
        with pytest.raises(DatabaseOperationError):
            await manager.execute_custom_many(UNREADABLE)
        _check(await manager.execute_custom_many(READABLE))
