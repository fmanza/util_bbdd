"""PostgreSQL: la carga paralela sin FK avisa de las filas huérfanas (BK-06, 10.6.0)."""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine, text

from util_bbdd.bulk import ParallelBulkLoader
from util_bbdd.bulk.options import ParallelOptions

pytestmark = [pytest.mark.integration]


@pytest.fixture
def child() -> Iterator[tuple[Engine, str]]:
    raw = os.environ.get("UTIL_BBDD_TEST_POSTGRESQL_URL")
    if not raw:
        pytest.skip("sin UTIL_BBDD_TEST_POSTGRESQL_URL")
    engine = create_engine(raw)
    name = f"zz_porph_{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(text(f"CREATE TABLE {name}_p (id INT PRIMARY KEY)"))
        conn.execute(text(f"INSERT INTO {name}_p VALUES (1)"))
        conn.execute(text(f"CREATE TABLE {name} (id INT PRIMARY KEY, p INT CONSTRAINT {name}_fk REFERENCES {name}_p)"))
    try:
        yield engine, name
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DROP TABLE {name}, {name}_p"))
        engine.dispose()


@pytest.mark.parametrize(("parent", "status"), [(99, "failed"), (1, "enabled")])
def test_orphans_are_reported_after_a_parallel_load(child: tuple[Engine, str], parent: int, status: str) -> None:
    engine, name = child
    loader = ParallelBulkLoader(engine, parallel=ParallelOptions(max_workers=2, disable_constraints=True))

    result = loader.load(
        name,
        [
            lambda: iter([pd.DataFrame({"id": [1, 2], "p": [1, 1]})]),
            lambda: iter([pd.DataFrame({"id": [3], "p": [parent]})]),
        ],
    )

    assert (result.total_rows, result.partition_errors) == (3, [])
    assert [(r.constraint_name, r.status) for r in result.constraint_results] == [(f"{name}_fk", status)]
    with engine.connect() as conn:
        assert conn.execute(text(f"SELECT count(*) FROM {name}")).scalar() == 3
        disabled = text("SELECT count(*) FROM pg_trigger WHERE tgrelid = CAST(:t AS regclass) AND tgenabled = 'D'")
        assert conn.execute(disabled, {"t": name}).scalar() == 0
