"""Vistas que sqlglot genera sin error y daban otro resultado (sesión 2026-12-25)."""

from __future__ import annotations

import ast

from pathlib import Path

import pytest

pytest.importorskip("sqlglot")

from util_bbdd.migrate._warning_texts import translate  # noqa: E402
from util_bbdd.migrate.ir.models import CanonicalView  # noqa: E402
from util_bbdd.migrate.views import transpiler  # noqa: E402
from util_bbdd.migrate.views.transpiler import ViewTranspileContext, transpile_view  # noqa: E402

pytestmark = pytest.mark.unit

TYPES = {
    "mysql": {"id": "int", "nombre": "varchar(50)", "ini": "datetime", "alta": "date", "sal": "decimal(10,2)"},
    "sqlserver": {"id": "int", "nombre": "varchar(50)", "ini": "datetime2(6)", "alta": "date", "sal": "decimal(10,2)"},
    "postgresql": {"id": "integer", "nombre": "character varying(50)", "ini": "timestamp without time zone",
                   "alta": "date", "sal": "numeric(10,2)", "libre": "numeric"},
    "oracle": {"ID": "NUMBER(10,0)", "NOMBRE": "VARCHAR2(50)", "INI": "DATE", "SAL": "NUMBER(10,2)"},
}  # fmt: skip


def _transpile(source: str, target: str, sql: str, types: dict[str, str] | None = None) -> CanonicalView:
    table = "E" if source == "oracle" else "e"
    context = ViewTranspileContext(
        source_engine=source,
        target_engine=target,
        source_schema="s",
        object_names={"e": table},
        column_types={table: types or TYPES[source]},
        integer_columns={table: frozenset({"ID", "id"})},
    )
    return transpile_view(CanonicalView("v", "v", "s", sql, [], "", []), context)


def _query(source: str, target: str, sql: str) -> str:
    view = _transpile(source, target, sql)
    assert view.warnings[0].code == "VIEW_REWRITTEN", view.warnings[0].message
    return view.query


def _reason(source: str, target: str, sql: str) -> str:
    view = _transpile(source, target, sql)
    assert [w.code for w in view.warnings] == ["VIEW_NOT_REWRITTEN"], view.query
    return view.warnings[0].message


@pytest.mark.parametrize("target", ["mysql", "postgresql", "sqlserver"])
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(*) AS n FROM e WHERE ROWNUM <= 1",
        "SELECT id FROM e WHERE ROWNUM <= 1 GROUP BY id",
        "SELECT DISTINCT id FROM e WHERE ROWNUM <= 2",
        "SELECT ROW_NUMBER() OVER (ORDER BY id) AS n FROM e WHERE ROWNUM <= 2",
    ],
)
def test_rownum_with_aggregates_is_not_a_limit(target: str, sql: str) -> None:
    assert "ROWNUM" in _reason("oracle", target, sql)


def test_top_n_with_aggregate_over_ordered_subquery_is_kept() -> None:
    query = _query("oracle", "mysql", "SELECT COUNT(*) AS n FROM (SELECT id FROM e ORDER BY id) x WHERE ROWNUM <= 3")
    assert query.endswith("LIMIT 3) AS X")


def test_row_limits() -> None:
    assert "TOP" not in _query("sqlserver", "mysql", "SELECT TOP 100 PERCENT id FROM e ORDER BY id")
    assert "PERCENT" in _reason("sqlserver", "oracle", "SELECT TOP 40 PERCENT id FROM e ORDER BY id")
    ties = "SELECT id FROM e ORDER BY sal FETCH FIRST 2 ROWS WITH TIES"
    assert "WITH TIES" in _reason("postgresql", "mysql", ties)
    assert "WITH TIES" in _query("postgresql", "oracle", ties)


@pytest.mark.parametrize(
    ("source", "target", "expression", "expected"),
    [
        ("sqlserver", "oracle", "CAST(sal AS DECIMAL)", "NUMBER(18, 0)"),
        ("postgresql", "mysql", "libre::numeric", "DECIMAL(38, 10)"),
        ("sqlserver", "mysql", "CAST(sal AS INT)", "TRUNCATE("),
        ("sqlserver", "postgresql", "CAST(sal AS INT)", "TRUNC("),
        ("mysql", "sqlserver", "CAST(sal AS SIGNED)", "ROUND("),
        ("mysql", "oracle", "CAST(ini AS DATE)", "TRUNC("),
        ("mysql", "postgresql", "CAST(nombre AS CHAR(3) CHARSET utf8mb4)", "VARCHAR(3)"),
        ("sqlserver", "oracle", "LEFT(nombre, 2)", "SUBSTR("),
        ("postgresql", "oracle", "'2024-01-15'::date", "TO_DATE('2024-01-15', 'YYYY-MM-DD')"),
        ("postgresql", "oracle", "'2024-01-15 10:30:00'::timestamp", "TIMESTAMP '2024-01-15 10:30:00'"),
        ("sqlserver", "postgresql", "RIGHT(nombre, 2) + LEFT(nombre, 1)", "||"),
        ("postgresql", "mysql", "to_char(ini, 'YYYY-MM'::text)", "'%Y-%m'"),
        ("postgresql", "sqlserver", "to_char(ini, 'YYYY-MM'::text)", "'yyyy-MM'"),
        ("oracle", "mysql", "TO_CHAR(ini, 'DD/MM/YYYY HH24:MI')", "'%d/%m/%Y %H:%i'"),
    ],
)
def test_value_is_kept(source: str, target: str, expression: str, expected: str) -> None:
    assert expected in _query(source, target, f"SELECT {expression} AS r FROM e")


def test_decimal_cast_of_a_column_with_scale_is_removed() -> None:
    assert "CAST" not in _query("postgresql", "mysql", "SELECT sal::numeric AS r FROM e")


@pytest.mark.parametrize(
    ("source", "target", "expression", "reason"),
    [
        ("sqlserver", "mysql", "CONVERT(VARCHAR(10), ini, 103)", "CONVERT con estilo"),
        ("sqlserver", "mysql", "TRY_CAST(nombre AS INT)", "valores no válidos"),
        ("sqlserver", "postgresql", "CAST(ini AS VARCHAR(30))", "una fecha convertida a texto"),
        ("sqlserver", "oracle", "RIGHT(nombre, 2)", "RIGHT"),
        ("sqlserver", "mysql", "nombre + 1", "una suma de texto y número"),
        ("oracle", "postgresql", "CAST(ini AS DATE)", "conserva la hora"),
        ("oracle", "postgresql", "TO_DATE(nombre, 'YYYY-MM-DD HH24:MI')", "TO_DATE con hora"),
        ("oracle", "mysql", "TO_CHAR(ini, 'DAY')", "un formato de fecha"),
        ("postgresql", "mysql", "to_char(sal, '999.99')", "un número o un valor de tipo desconocido"),
        ("postgresql", "mysql", "EXTRACT(week FROM ini)", "EXTRACT(WEEK)"),
        ("postgresql", "mysql", "count(*) FILTER (WHERE id > 1)", "FILTER"),
        ("postgresql", "sqlserver", "to_date(nombre, 'YYYY-MM-DD')", "un texto convertido a fecha"),
    ],
)
def test_without_equivalent_is_not_rewritten(source: str, target: str, expression: str, reason: str) -> None:
    assert reason in _reason(source, target, f"SELECT {expression} AS r FROM e")


def test_weekday_does_not_depend_on_the_target_settings() -> None:
    assert "DATEDIFF(DAY, '17000103'," in _query("mysql", "sqlserver", "SELECT DAYOFWEEK(ini) AS r FROM e")
    assert "DATE '1700-01-03'" in _query("postgresql", "oracle", "SELECT EXTRACT(dow FROM ini) AS r FROM e")


def test_star_keeps_a_column_of_unknown_type() -> None:
    """``SELECT *`` se expandía sin las columnas de un tipo que sqlglot no conoce (hierarchyid, tipos propios)."""
    query = _transpile("sqlserver", "mysql", "SELECT * FROM e", {"id": "int", "nodo": "hierarchyid"}).query
    assert "id" in query and "nodo" in query


def test_mixed_case_names_have_their_type() -> None:
    context = ViewTranspileContext(
        source_engine="postgresql",
        target_engine="mysql",
        source_schema="s",
        object_names={"mitabla": "MiTabla"},
        column_types={"MiTabla": {"Alta": "date"}},
    )
    view = transpile_view(CanonicalView("v", "v", "s", 'SELECT "Alta" + 1 AS r FROM "MiTabla"', [], "", []), context)
    assert "DATE_ADD(" in view.query


def test_every_reason_is_in_the_catalog() -> None:
    """Los motivos se traducen dentro del aviso de vista sin reescribir."""
    reasons = set()
    for path in Path(transpiler.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "NotTranslatable":
                value = node.args[0]
                parts = value.values if isinstance(value, ast.JoinedStr) else [value]
                reasons.add("".join(str(p.value) if isinstance(p, ast.Constant) else "7" for p in parts))
    assert len(reasons) >= 20
    message = (
        "Vista emitida sin reescribir el SQL (contiene {}, sin traducción automática fiable); revisar manualmente su "
        "compatibilidad con el destino"
    )
    same = {reason for reason in reasons if reason in translate(message.format(reason), "en")}
    assert same == {"DISTINCT ON"}
