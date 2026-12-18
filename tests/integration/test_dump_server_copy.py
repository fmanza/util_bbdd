"""Copia en el servidor del volcado contra PostgreSQL (L2.1 de la ola 15, P-00).

Con ``UTIL_BBDD_TEST_POSTGRESQL_URL``: dos esquemas del mismo servidor. ``server_side_copy="auto"`` deja el destino igual
que la vía normal (con una identidad ``GENERATED ALWAYS``, que necesita ``OVERRIDING SYSTEM VALUE``), y una tabla cuyo
``INSERT … SELECT`` falla no deja nada escrito por la copia y va por la vía normal, que da el error de siempre.
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from util_bbdd.dump import DumpConfig, DumpOrchestrator, _server_copy

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]


@pytest.fixture
def engine() -> Iterator[Engine]:
    raw = os.environ.get("UTIL_BBDD_TEST_POSTGRESQL_URL")
    if not raw:
        pytest.skip("sin UTIL_BBDD_TEST_POSTGRESQL_URL")
    eng = create_engine(make_url(raw).set(drivername="postgresql+psycopg"))
    yield eng
    eng.dispose()


@pytest.fixture
def schemas(engine: Engine) -> Iterator[tuple[str, str]]:
    suffix = uuid.uuid4().hex[:8]
    src, dst = f"zz_sc_src_{suffix}", f"zz_sc_dst_{suffix}"
    with engine.begin() as conn:
        for schema in (src, dst):
            conn.execute(text(f"CREATE SCHEMA {schema}"))
            conn.execute(
                text(
                    f"CREATE TABLE {schema}.cliente (id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, "
                    "nombre VARCHAR(20) NOT NULL, importe NUMERIC(10,2), alta TIMESTAMP, ratio FLOAT8)"
                )
            )
        conn.execute(
            text(
                f"INSERT INTO {src}.cliente (id, nombre, importe, alta, ratio) OVERRIDING SYSTEM VALUE VALUES "
                "(1, 'ana', 1.50, '2026-01-01 10:00:00.123456', 0.5), (7, 'ñandú', NULL, NULL, NULL)"
            )
        )
    try:
        yield src, dst
    finally:
        with engine.begin() as conn:
            for schema in (src, dst):
                conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))


def _dump(engine: Engine, src: str, dst: str, tmp_path: Path, **kw: Any) -> Any:
    out = tmp_path / uuid.uuid4().hex[:6]
    out.mkdir()
    config = DumpConfig(
        source_engine=engine,
        target_engine=engine,
        source_schema=src,
        target_schema=dst,
        output_dir=out,
        truncate_target=True,
        **kw,
    )
    return DumpOrchestrator(config).run()


def _rows(engine: Engine, schema: str) -> list[tuple[Any, ...]]:
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(f"SELECT * FROM {schema}.cliente ORDER BY id"))]


def test_server_copy_leaves_the_same_rows_as_the_normal_path(
    engine: Engine, schemas: tuple[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src, dst = schemas
    calls: list[int | None] = []
    original = _server_copy.copy_table

    def spy(*args: Any) -> int | None:
        calls.append(original(*args))
        return calls[-1]

    monkeypatch.setattr("util_bbdd.dump.orchestrator.copy_table", spy)
    result = _dump(engine, src, dst, tmp_path, server_side_copy="auto")

    assert calls == [2]
    assert [(t.status, t.target_rows_after) for t in result.table_results] == [("success", 2)]
    assert _rows(engine, dst) == _rows(engine, src)
    # La secuencia de la identidad queda sincronizada como en la vía normal: un INSERT sin id no choca.
    with engine.begin() as conn:
        conn.execute(text(f"INSERT INTO {dst}.cliente (nombre) VALUES ('nuevo')"))


def test_a_failing_insert_select_writes_nothing_and_goes_by_the_normal_path(
    engine: Engine, schemas: tuple[str, str], tmp_path: Path
) -> None:
    src, dst = schemas
    with engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE {dst}.cliente ADD CONSTRAINT solo_ana CHECK (nombre = 'ana')"))

    result = _dump(engine, src, dst, tmp_path, server_side_copy="auto")

    assert [t.status for t in result.table_results] == ["error"]
    assert "solo_ana" in result.table_results[0].error_msg
    assert _rows(engine, dst) == []
