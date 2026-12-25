"""El DELETE encuentra las claves binarias que guardó el INSERT (BK-05, 10.6.0).

Antes, con ``UUID`` en una clave ``BINARY(16)``, MySQL y MariaDB borraban 0 filas sin error.
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Callable, Iterator
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine, text

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk.options import ParallelOptions

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]

KEY_TYPES = {
    "postgresql": ("bytea", "uuid", "varchar(36)"),
    "mysql": ("binary(16)", "char(36)"),
    "mariadb": ("binary(16)", "uuid", "char(36)"),
    "mssql": ("binary(16)", "uniqueidentifier", "varchar(36)"),
    "oracle": ("raw(16)", "varchar2(36)"),
}


@pytest.fixture(params=[(name, key) for name, keys in KEY_TYPES.items() for key in keys], ids="-".join)
def table(request: pytest.FixtureRequest) -> Iterator[tuple[Engine, str]]:
    db_type, key_type = request.param
    raw = os.environ.get(f"UTIL_BBDD_TEST_{db_type.upper()}_URL")
    if not raw:
        pytest.skip(f"sin UTIL_BBDD_TEST_{db_type.upper()}_URL")
    engine = create_engine(raw)
    name = f"zz_uuid_{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(text(f"CREATE TABLE {name} (id {key_type} NOT NULL PRIMARY KEY, v varchar(5))"))
    try:
        yield engine, name
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DROP TABLE {name}"))
        engine.dispose()


@pytest.mark.parametrize("workers", [1, 2])
@pytest.mark.parametrize("form", [lambda u: u, str], ids=["uuid", "texto"])
def test_delete_and_preview_find_the_keys(
    table: tuple[Engine, str], form: Callable[[uuid.UUID], Any], workers: int
) -> None:
    engine, name = table
    ids = [form(uuid.uuid4()) for _ in range(4)]
    crud = BulkCrud(engine, parallel=ParallelOptions(mode="manual", max_workers=workers))
    crud.bulk_insert_from_df(pd.DataFrame({"id": ids, "v": "a"}), name)

    assert crud.preview(pd.DataFrame({"id": ids[:3]}), name, operation="delete").matches == 3
    crud.bulk_delete_from_df(pd.DataFrame({"id": ids[:3]}), name)
    assert (crud.last_parallel_result is not None) == (workers == 2)

    with engine.connect() as conn:
        assert conn.execute(text(f"SELECT count(*) FROM {name}")).scalar() == 1
