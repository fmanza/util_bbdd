"""PostgreSQL: si falla la búsqueda de huérfanas, la carga se guarda (BK-03, 10.1.0)."""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine, text

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk.options import BatchOptions

pytestmark = [pytest.mark.integration]


@pytest.fixture
def child() -> Iterator[tuple[Engine, str]]:
    raw = os.environ.get("UTIL_BBDD_TEST_POSTGRESQL_URL")
    if not raw:
        pytest.skip("sin UTIL_BBDD_TEST_POSTGRESQL_URL")
    engine = create_engine(raw, connect_args={"options": "-c statement_timeout=800"})
    name = f"zz_orph_{uuid.uuid4().hex[:8]}"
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


@pytest.mark.parametrize("commit_every", [None, 1])
def test_load_survives(child: tuple[Engine, str], monkeypatch: pytest.MonkeyPatch, commit_every: int | None) -> None:
    engine, name = child
    monkeypatch.setattr("util_bbdd.bulk._execution.maintenance.orphan_check_sql", lambda *_: "SELECT pg_sleep(3)")
    crud = BulkCrud(engine, batch=BatchOptions(commit_every_n_chunks=commit_every))
    with crud.bulk_session(), crud.maintenance_scope(name) as scope:
        crud.bulk_insert_from_df(pd.DataFrame({"id": [1, 2], "p": [1, 1]}), name)
    assert [(r.constraint_name, r.status) for r in scope.constraint_results] == [(f"{name}_fk", "unverified")]
    with engine.connect() as conn:
        assert conn.execute(text(f"SELECT count(*) FROM {name}")).scalar() == 2
        disabled = text("SELECT count(*) FROM pg_trigger WHERE tgrelid = CAST(:t AS regclass) AND tgenabled = 'D'")
        assert conn.execute(disabled, {"t": name}).scalar() == 0


def test_orphans_are_found_in_autocommit(child: tuple[Engine, str]) -> None:
    """PostgreSQL rechaza ``SAVEPOINT`` fuera de una transacción: las huérfanas salían como ``unverified``."""
    engine, name = child
    crud = BulkCrud(engine.execution_options(isolation_level="AUTOCOMMIT"))
    with crud.bulk_session(), crud.maintenance_scope(name) as scope:
        crud.bulk_insert_from_df(pd.DataFrame({"id": [1], "p": [99]}), name)
    assert [(r.constraint_name, r.status) for r in scope.constraint_results] == [(f"{name}_fk", "failed")]
