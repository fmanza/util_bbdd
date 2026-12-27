"""El DDL que el destino rechazaba, creado en los motores reales (10.8.0).

Usa las fixtures y las variables de ``test_migrate_target_failures_e2e.py``. Los nombres empiezan por ``ZZMIGD``.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd import SyncDatabaseManager
from util_bbdd.metadata.model import ColumnMeta, ForeignKeyMeta, PrimaryKeyMeta, TableMeta
from util_bbdd.migrate import CanonicalColumn, CanonicalTable, CanonicalView, MigrationPlan, MigrationPlanner

from .test_migrate_target_failures_e2e import (
    DST,
    MemorySource,
    manager,  # noqa: F401 - fixture
    quoted,
    run_sql,
    tables_of,
    target,  # noqa: F401 - fixture
)
from .test_migrate_undo_e2e import _gate

pytestmark = pytest.mark.integration


def _source(target: str) -> str:  # noqa: F811
    return "mysql" if target == "postgresql" else "postgresql"


def _options(target: str) -> dict[str, Any]:  # noqa: F811
    return {"pg_schema": DST} if target == "postgresql" else {}


def _ir_plan(
    source: str,
    target: str,  # noqa: F811
    columns: list[dict[str, Any]],
    views: list[tuple[str, str, list[str]]] | None = None,
) -> MigrationPlan:
    """Plan de la tabla ``ZZMIGD_T`` con ``columns`` y ``views`` (nombre, consulta y columnas del catálogo)."""

    def tables() -> list[CanonicalTable]:
        metas = [
            CanonicalColumn(
                **{"name": f"C{n}", "original_name": f"C{n}", "target_type": "", "nullable": True, "default": None}
                | {"comment": "", "ordinal": n}
                | column
            )
            for n, column in enumerate(columns, start=1)
        ]
        return [CanonicalTable("ZZMIGD_T", "ZZMIGD_T", "APP", metas, [], [], [], "", [])]

    def canonical_views() -> list[CanonicalView]:
        return [CanonicalView(name, name, "APP", sql, names, "", []) for name, sql, names in views or []]

    planner = MigrationPlanner(source_engine=source, target_engine=target, **_options(target))
    plan: MigrationPlan = _gate.plan_without_db(planner, "APP", tables, canonical_views)
    return plan


def test_repeated_foreign_key_names_are_created_and_undone(
    target: str,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    source = _source(target)
    integer = "int" if source == "mysql" else "integer"
    parent, children = "ZZMIGD_P", ("ZZMIGD_H1", "ZZMIGD_H2")
    objects: list[Any] = [
        TableMeta(parent),
        ColumnMeta(parent, "ID", 1, integer, integer, nullable=False),
        PrimaryKeyMeta(parent, "PK_P", ("ID",)),
    ]
    for name in children:
        objects += [
            TableMeta(name),
            ColumnMeta(name, "P_ID", 1, integer, integer, nullable=True),
            ForeignKeyMeta(name, "ZZMIGD_FK", ("P_ID",), "APP", parent, ("ID",)),
        ]
    before = tables_of(target)
    planner = MigrationPlanner(source_engine=source, target_engine=target, **_options(target))
    plan = planner.plan(MemorySource(source, objects), "APP")

    applied = plan.execute(manager)
    assert applied.ok
    assert {parent, *children} <= tables_of(target)

    result = plan.undo(manager, applied.applied_positions)
    assert result.complete
    assert result.kept == ()
    assert tables_of(target) == before


def test_types_over_the_maximum_and_dates_are_created(
    target: str,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    if target == "postgresql":
        source = "oracle"
        columns = [
            {"source_type": "NUMBER", "precision": 5, "scale": 10},
            {"source_type": "NUMBER", "precision": 38, "scale": -10},
        ]
    else:
        source = "postgresql"
        columns = [
            {"source_type": "NUMERIC", "precision": 100, "scale": 50},
            {"source_type": "NUMERIC", "precision": 60, "scale": 45},
            {"source_type": "BIT VARYING"},
            {"source_type": "DATE", "default": "now()"},
        ]
    assert _ir_plan(source, target, columns).execute(manager).ok
    if target == "postgresql":
        return

    name = quoted(target, "ZZMIGD_T")
    bits = "0101" * 40
    run_sql(target, DST, f"INSERT INTO {name} ({quoted(target, 'C3')}) VALUES ('{bits}')")
    [(stored, day)] = run_sql(target, DST, f"SELECT {quoted(target, 'C3')}, {quoted(target, 'C4')} FROM {name}")
    assert stored == bits
    assert getattr(day, "hour", 0) == getattr(day, "minute", 0) == getattr(day, "second", 0) == 0


@pytest.mark.parametrize("target", ["mysql", "mariadb", "postgresql", "sqlserver"], indirect=True)
def test_oracle_numbers_keep_every_value(
    target: str,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    columns = [
        {"source_type": "NUMBER", "precision": 5, "scale": 10},
        {"source_type": "NUMBER", "precision": 4, "scale": -2},
    ]
    assert _ir_plan("oracle", target, columns).execute(manager).ok
    name, first, second = (quoted(target, item) for item in ("ZZMIGD_T", "C1", "C2"))
    run_sql(target, DST, f"INSERT INTO {name} ({first}, {second}) VALUES (0.0000099999, 999900)")
    [(small, large)] = run_sql(target, DST, f"SELECT {first}, {second} FROM {name}")
    assert float(small) == pytest.approx(0.0000099999, abs=1e-12)
    assert int(large) == 999900


def test_views_with_header_names_and_reserved_words_are_created(
    target: str,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    source = "sqlserver" if target == "oracle" else "oracle"
    kind = {"source_type": "INT"} if source == "sqlserver" else {"source_type": "NUMBER", "precision": 9, "scale": 0}
    views = [
        ("ZZMIGD_V1", "SELECT C1 FROM ZZMIGD_T", ["CODIGO"]),
        ("ZZMIGD_V2", 'SELECT C1 AS "ORDER", C1 AS "USER", C1 AS "ROWS" FROM ZZMIGD_T', ["ORDER", "USER", "ROWS"]),
        (
            "ZZMIGD_V3",
            'WITH "RANK" AS (SELECT C1 AS "GROUP" FROM ZZMIGD_T) SELECT r."GROUP" FROM "RANK" r',
            ["GROUP"],
        ),
        ("ZZMIGD_V4", "SELECT C1 FROM ZZMIGD_T UNION ALL SELECT C1 FROM ZZMIGD_T", ["TOTAL"]),
    ]
    plan = _ir_plan(source, target, [kind], views)
    result = plan.execute(manager, stop_on_error=False)
    assert result.ok, [(failure.statement, failure.message) for failure in result.failures]

    run_sql(target, DST, f"INSERT INTO {quoted(target, 'ZZMIGD_T')} ({quoted(target, 'C1')}) VALUES (7)")
    real = {name.upper(): name for name in tables_of(target)}
    expected = {"ZZMIGD_V1": [(7,)], "ZZMIGD_V2": [(7, 7, 7)], "ZZMIGD_V3": [(7,)], "ZZMIGD_V4": [(7,), (7,)]}
    for view, rows in expected.items():
        assert run_sql(target, DST, f"SELECT * FROM {quoted(target, real[view])}") == rows
