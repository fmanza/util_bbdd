"""Columnas que solo difieren en mayúsculas en un volcado (DP-4, 10.6.0).

Antes se emparejaban en minúsculas: con ``"Nombre"`` y ``nombre`` en los dos lados, un valor se perdía y el otro iba a la
columna equivocada, con ``success``. SQLite no admite dos columnas así en una tabla: aquí el catálogo se simula, y el caso
completo está en ``tests/integration/test_dump_exact_column_names.py`` (PostgreSQL).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import Date, Integer, String, create_engine, text

from util_bbdd.dump import DumpConfig, DumpOrchestrator
from util_bbdd.dump._catalog import common_columns, generated_target_columns
from util_bbdd.dump._column_match import match_columns
from util_bbdd.dump._read_plans import build_read_plans
from util_bbdd.dump._source_reader import _sqlite_temporal_parsers
from util_bbdd.exceptions import DumpError

pytestmark = pytest.mark.unit


class _Meta:
    """``TableMetadata`` con columnas fijas por tabla."""

    def __init__(self, **tables: list[dict[str, Any]]) -> None:
        self._tables = tables

    def get(self, _kind: str, table: str) -> list[dict[str, Any]]:
        return self._tables[table]


def _cols(*names: str, **extra: Any) -> list[dict[str, Any]]:
    return [{"name": name, "type": Integer(), "nullable": True, **extra} for name in names]


@pytest.mark.parametrize(
    ("source", "target", "expected"),
    [
        (["id", "Nombre", "nombre"], ["id", "Nombre", "nombre"], {"id": "id", "Nombre": "Nombre", "nombre": "nombre"}),
        (["UserID"], ["userid"], {"UserID": "userid"}),
        (["Nombre", "nombre"], ["nombre"], {"nombre": "nombre"}),  # la otra no tiene pareja: columna omitida
        (["nombre"], ["Nombre", "nombre"], {"nombre": "nombre"}),
        (["Nombre", "nombre"], ["NOMBRE", "nombre"], {"Nombre": "NOMBRE", "nombre": "nombre"}),
        (["otra"], ["id"], {}),
    ],
)
def test_match_columns(source: list[str], target: list[str], expected: dict[str, str]) -> None:
    assert match_columns(source, target, "t") == expected


@pytest.mark.parametrize(("source", "target"), [(["nombre"], ["Nombre", "NOMBRE"]), (["Nombre", "NOMBRE"], ["nombre"])])
def test_match_columns_ambiguous(source: list[str], target: list[str]) -> None:
    with pytest.raises(DumpError) as info:
        match_columns(source, target, "t")

    assert info.value.code == "DUMP_COLUMN_COLLISION"
    assert info.value.params["table"] == "t"
    assert info.value.params["source_columns"] == source
    assert sorted(info.value.params["target_columns"]) == sorted(target)


@pytest.mark.parametrize(
    ("source", "target", "side"),
    [
        (["id", "nombre", "nombre"], ["id", "nombre", "nombre"], "origen"),
        (["id", "nombre", "nombre"], ["id", "Nombre"], "origen"),
        (["id", "Nombre"], ["id", "nombre", "nombre"], "destino"),
    ],
)
def test_match_columns_with_the_same_name_twice(source: list[str], target: list[str], side: str) -> None:
    """10.7.0: SQLAlchemy llama ``nombre`` a ``NOMBRE`` y a ``"nombre"`` de Oracle; no se sabe cuál es cuál."""
    with pytest.raises(DumpError, match=f"en el {side} hay columnas") as info:
        match_columns(source, target, "t")

    assert info.value.code == "DUMP_COLUMN_COLLISION"
    assert info.value.params == {"table": "t", "source_columns": source[1:], "target_columns": target[1:]}


def test_the_same_name_twice_without_a_pair_is_only_skipped() -> None:
    assert match_columns(["id", "extra", "extra"], ["id"], "t") == {"id": "id"}


def test_common_and_generated_columns_use_the_exact_name() -> None:
    target = [*_cols("id", "total"), *_cols("Total", computed={"sqltext": "1"})]
    source, meta = _Meta(t=_cols("id", "total", "Total")), _Meta(t=target)

    assert common_columns(source, meta, "t", "t") == (["id", "total"], [], {"id": "id", "total": "total"})  # type: ignore[arg-type]
    assert generated_target_columns(source, meta, "t", "t") == ["Total"]  # type: ignore[arg-type]


def test_sqlite_dates_look_at_their_own_target_column() -> None:
    source = [{"name": "Dia", "type": Date()}, {"name": "dia", "type": Date()}]
    target = [{"name": "Dia", "type": Date()}, {"name": "dia", "type": String()}]

    assert list(_sqlite_temporal_parsers(source, target)) == ["Dia"]


def _config(tmp_path: Path, source: str, target: str, **options: Any) -> DumpConfig:
    engines = []
    for name, ddl in (("src", source), ("dst", target)):
        engine = create_engine(f"sqlite:///{tmp_path / name}.db")
        with engine.begin() as conn:
            conn.execute(text(ddl))
            conn.execute(text("INSERT INTO t VALUES (1, 10)"))
        engines.append(engine)
    return DumpConfig(source_engine=engines[0], target_engine=engines[1], tables=["t"], output_dir=tmp_path, **options)


def test_read_plan_projects_by_the_exact_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config(tmp_path, "CREATE TABLE t (id INTEGER, v INTEGER)", "CREATE TABLE t (id INTEGER, v INTEGER)")
    seen: dict[str, Any] = {}

    def projection(_dialect: str, _quoted: str, column: Any, *_args: Any, target: Any, **_kwargs: Any) -> None:
        seen[column["name"]] = None if target is None else target["name"]

    monkeypatch.setattr("util_bbdd.dump._read_plans.projection", projection)
    build_read_plans(config, _Meta(t=_cols("Foo", "foo", "solo")), _Meta(t=_cols("foo", "Foo")), {"t": "t"}, ["t"])  # type: ignore[arg-type]

    assert seen == {"Foo": "Foo", "foo": "foo", "solo": None}


@pytest.mark.parametrize("call", ["run", "plan"])
@pytest.mark.parametrize(
    ("source", "target"),
    [(("id", "vA"), ("id", "VA", "va")), (("id", "v", "v"), ("id", "v", "v"))],  # la segunda, 10.7.0
)
def test_collision_stops_before_emptying_the_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, call: str, source: tuple[str, ...], target: tuple[str, ...]
) -> None:
    ddl = "CREATE TABLE t (id INTEGER, v INTEGER)"
    config = _config(tmp_path, ddl, ddl, truncate_target=True)
    orchestrator = DumpOrchestrator(config)
    monkeypatch.setattr(
        orchestrator,
        "_side_meta",
        lambda side: _Meta(t=_cols(*(source if side == "src" else target))),
    )

    with pytest.raises(DumpError) as info:
        getattr(orchestrator, call)()

    assert info.value.code == "DUMP_COLUMN_COLLISION"
    with config.target_engine.connect() as conn:
        assert conn.execute(text("SELECT id, v FROM t")).all() == [(1, 10)]


def test_different_case_between_engines_still_loads(tmp_path: Path) -> None:
    config = _config(
        tmp_path,
        "CREATE TABLE t (id INTEGER, Valor INTEGER)",
        "CREATE TABLE t (id INTEGER, valor INTEGER)",
        truncate_target=True,
    )
    with config.source_engine.begin() as conn:
        conn.execute(text("UPDATE t SET Valor = 77"))

    assert [r.status for r in DumpOrchestrator(config).run().table_results] == ["success"]

    with config.target_engine.connect() as conn:
        assert conn.execute(text("SELECT id, valor FROM t")).all() == [(1, 77)]
