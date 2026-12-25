"""COR-01: en async, el catálogo de Oracle da el texto de los LOB, como en sync.

``get_table_ddl()`` lee ``DBMS_METADATA.GET_DDL``, que devuelve un ``CLOB``. Requiere ``UTIL_BBDD_TEST_ORACLE_URL``; crea
y borra una tabla propia.
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator
from typing import Any

import pytest
import sqlalchemy as sa

from sqlalchemy.engine import make_url

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager

ENV = "UTIL_BBDD_TEST_ORACLE_URL"
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.environ.get(ENV), reason=f"{ENV} no definida"),
]

TABLE = f"ZZ_LOB_{uuid.uuid4().hex[:8].upper()}"


@pytest.fixture(scope="module")
def params() -> Iterator[dict[str, Any]]:
    url = make_url(os.environ[ENV])
    engine = sa.create_engine(url, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        conn.execute(sa.text(f"CREATE TABLE {TABLE} (id INTEGER PRIMARY KEY, nombre VARCHAR2(20) DEFAULT 'x')"))
    try:
        yield {
            "host": url.host,
            "port": url.port,
            "user": url.username,
            "password": url.password,
            "service_name": url.query.get("service_name") or url.database,
        }
    finally:
        with engine.connect() as conn:
            conn.execute(sa.text(f"DROP TABLE {TABLE} PURGE"))
        engine.dispose()


@pytest.mark.asyncio
async def test_async_table_ddl_is_the_sync_one(params: dict[str, Any]) -> None:
    with SyncDatabaseManager("oracle", params) as manager:
        expected = manager.get_ddl(TABLE)
    async with AsyncDatabaseManager("oracle", params) as manager:
        found = await manager.get_ddl(TABLE)

    assert "CREATE TABLE" in found
    assert found == expected
