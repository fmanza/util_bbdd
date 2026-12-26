"""Vistas que sqlglot genera sin error y daban otro resultado (sesión 2026-12-25)."""

from __future__ import annotations

import ast

from pathlib import Path

import pytest

pytest.importorskip("sqlglot")

from util_bbdd.migrate._warning_texts import translate  # noqa: E402
from util_bbdd.migrate.ir.models import CanonicalView  # noqa: E402
from util_bbdd.migrate.views import transpiler  # noqa: E402
from util_bbdd.migrate.views.transpiler import ViewTranspileContext, transpile_view, transpile_views  # noqa: E402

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
        (
            "postgresql",
            "sqlserver",
            "1::numeric / 3::numeric",
            "CAST(1 AS NUMERIC(38, 10)) / CAST(3 AS NUMERIC(38, 10))",
        ),
        ("sqlserver", "postgresql", "CAST(id AS FLOAT) / 3", "CAST(e.id AS DOUBLE PRECISION) / 3"),
        ("sqlserver", "oracle", "CONVERT(DATE, ini)", "TRUNC("),
        ("sqlserver", "mysql", "CONVERT(INT, sal)", "TRUNCATE("),
        ("mysql", "postgresql", "SECOND(ini)", "FLOOR(EXTRACT(SECOND FROM"),
        ("postgresql", "sqlserver", "EXTRACT(second FROM ini)", "DATEPART(MICROSECOND"),
        ("oracle", "mysql", "TRUNC(sal)", "TRUNCATE("),
        ("oracle", "sqlserver", "TRUNC(sal)", ", 0, 1)"),
        ("oracle", "postgresql", "TO_CHAR(id)", "CAST(E.ID AS TEXT)"),
        ("mysql", "sqlserver", "CONCAT('10', id)", "'10' + CAST(e.id AS VARCHAR(50))"),
        ("mysql", "sqlserver", "CONCAT('10', CAST(sal AS SIGNED))", "AS BIGINT) AS VARCHAR(50))"),
        ("postgresql", "sqlserver", "'10' || id::bigint", "'10' + CAST(CAST(e.id AS BIGINT) AS VARCHAR(50))"),
        ("postgresql", "mysql", "round(sal, 1) || '%'", "CONCAT(ROUND(e.sal, 1), '%')"),
        ("sqlserver", "postgresql", "CONVERT(VARCHAR, nombre)", "CAST(e.nombre AS VARCHAR(30))"),
        ("sqlserver", "postgresql", "CONVERT(NVARCHAR(MAX), nombre)", "CAST(e.nombre AS TEXT)"),
        ("sqlserver", "postgresql", "CAST(1 AS BIT)", "TRUE"),
        ("sqlserver", "oracle", "CAST(1 AS BIT)", "SELECT 1 AS"),
        ("sqlserver", "oracle", "CONVERT(DATETIME, alta)", "CAST(e.alta AS TIMESTAMP(3))"),
        ("sqlserver", "oracle", "CAST(ini AS DATETIME2(0))", "CAST(e.ini AS TIMESTAMP(0))"),
        ("mysql", "oracle", "CAST(ini AS DATETIME)", "CAST(e.ini AS TIMESTAMP(0))"),
        ("mysql", "postgresql", "CAST(ini AS DATETIME)", "CAST(e.ini AS TIMESTAMP(0))"),
        ("mysql", "sqlserver", "CAST(ini AS DATETIME)", "CAST(e.ini AS DATETIME2(0))"),
        ("sqlserver", "postgresql", "CAST(CASE WHEN id = 1 THEN 1 ELSE 0 END AS BIT)", "THEN TRUE ELSE FALSE END"),
        (
            "sqlserver",
            "postgresql",
            "CAST(CASE WHEN CAST(sal AS INT) = 0 THEN 1 ELSE 0 END AS BIT)",  # la conversión de dentro también cuenta
            "WHEN CAST(TRUNC(e.sal) AS INT) = 0 THEN TRUE",
        ),
        ("sqlserver", "postgresql", "CAST(CAST(1 AS BIT) AS VARCHAR(5))", "CAST(CAST(TRUE AS INT) AS VARCHAR(5))"),
        ("sqlserver", "postgresql", "CONCAT('x', CAST(1 AS BIT))", "CONCAT('x', CAST(TRUE AS INT))"),
        ("sqlserver", "postgresql", "CASE CAST(1 AS BIT) WHEN CAST(0 AS BIT) THEN 'a' END", "CASE TRUE WHEN FALSE"),
        ("postgresql", "oracle", "NULL::timestamp without time zone", "CAST(NULL AS TIMESTAMP)"),
        ("postgresql", "oracle", "NULL::date", "CAST(NULL AS DATE)"),
        ("postgresql", "oracle", "date_trunc('month', ini)::timestamp", "CAST(TRUNC(e.ini, 'MM') AS TIMESTAMP)"),
        ("postgresql", "oracle", "(now() AT TIME ZONE 'UTC')::timestamp(0)", "AS TIMESTAMP(0))"),
        ("postgresql", "sqlserver", "MAX(ini AT TIME ZONE 'UTC')", "MAX(e.ini AT TIME ZONE 'UTC')"),
        ("sqlserver", "postgresql", "CAST(ini AT TIME ZONE 'UTC' AS DATETIMEOFFSET)", "AS TIMESTAMPTZ)"),
        (
            "sqlserver",
            "postgresql",
            "CAST(CAST(ini AS DATETIMEOFFSET) AT TIME ZONE 'UTC' AS DATETIME2)",
            "AT TIME ZONE 'UTC' AS TIMESTAMP)",
        ),
        ("mysql", "oracle", "CAST(CAST(ini AS DATETIME) AS DATE)", "TRUNC(CAST(e.ini AS TIMESTAMP(0)))"),
        ("sqlserver", "mysql", "CAST(ini AS DATETIME)", "CAST(e.ini AS DATETIME(3))"),
        ("sqlserver", "mysql", "CAST(ini AS DATETIME2(7))", "CAST(e.ini AS DATETIME(6))"),
        ("postgresql", "mysql", "ini::timestamp without time zone", "CAST(e.ini AS DATETIME(6))"),
        ("mysql", "sqlserver", "CAST(ini AS DATETIME(3))", "CAST(e.ini AS DATETIME2(3))"),
        ("sqlserver", "postgresql", "CAST(FLOOR(id / 365.25) AS VARCHAR(3))", "CAST(FLOOR(e.id / 365.25) AS"),
        ("sqlserver", "oracle", "CAST(IIF(id = 1, 1, 0) AS BIT)", "THEN 1 ELSE 0 END AS"),
        ("sqlserver", "mysql", "CONVERT(NVARCHAR(50), id)", "CAST(e.id AS CHAR(50))"),
        ("postgresql", "sqlserver", "(EXTRACT(year FROM ini))::text || '-'::text", "AS VARCHAR(MAX)) + '-'"),
        ("postgresql", "oracle", "lpad((EXTRACT(month FROM ini))::text, 2, '0')", "LPAD(CAST("),
        ("mysql", "sqlserver", "CONCAT(FLOOR(id / 3), 'h')", "AS DECIMAL(38, 0)) AS VARCHAR(50)) + 'h'"),
        ("postgresql", "oracle", "EXTRACT(hour FROM ini - ini)", "EXTRACT(HOUR FROM e.ini - e.ini)"),
        ("postgresql", "oracle", "COALESCE(ini, '2024-01-01')", "TO_DATE('2024-01-01', 'YYYY-MM-DD')"),
        ("postgresql", "sqlserver", "date_trunc('month'::text, ini)", "DATETIME2FROMPARTS("),
        ("postgresql", "oracle", "date_trunc('year', alta::timestamp with time zone)", "TRUNC(e.alta, 'YYYY')"),
        ("oracle", "mysql", "TO_CHAR(ini, 'dd/mm/yyyy')", "'%d/%m/%Y'"),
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


def test_date_compared_with_a_text_does_not_depend_on_nls_date_format() -> None:
    query = _query("mysql", "oracle", "SELECT id FROM e WHERE ini BETWEEN '2024-01-01' AND '2024-02-01 10:00:00'")
    assert "BETWEEN TO_DATE('2024-01-01', 'YYYY-MM-DD') AND TIMESTAMP '2024-02-01 10:00:00'" in query
    assert "TO_DATE('2024-01-15'" in _query("sqlserver", "oracle", "SELECT id FROM e WHERE ini >= '20240115'")
    assert "= '2024-01-01'" in _query("mysql", "oracle", "SELECT id FROM e WHERE nombre = '2024-01-01'")
    reason = _reason("oracle", "mysql", "SELECT id FROM e WHERE ini >= '01-JAN-24'")
    assert "una fecha comparada con un texto" in reason


@pytest.mark.parametrize("source", ["mysql", "postgresql", "sqlserver", "oracle"])
@pytest.mark.parametrize("name", ["Order Details", "ventas-2024", "2024", "select", "a.b", 'con "comillas"', "[x]"])
def test_view_name_that_is_not_a_simple_identifier(source: str, name: str) -> None:
    """El nombre se analizaba como SQL y el error detenía ``plan()`` entero."""
    context = ViewTranspileContext(
        source, "mysql" if source != "mysql" else "oracle", "s", column_types={"e": {"id": "int"}}
    )
    [view] = transpile_views([CanonicalView(name, name, "s", "SELECT id FROM e", [], "", [])], context)
    assert view.warnings[0].code == "VIEW_REWRITTEN"


def test_decimal_cast_of_a_column_with_scale_is_removed() -> None:
    assert "CAST" not in _query("postgresql", "mysql", "SELECT sal::numeric AS r FROM e")


@pytest.mark.parametrize(
    ("source", "target", "expression", "reason"),
    [
        ("sqlserver", "mysql", "CONVERT(VARCHAR(10), ini, 103)", "CONVERT con estilo"),
        ("sqlserver", "mysql", "TRY_CONVERT(INT, nombre)", "valores no válidos"),
        ("mysql", "oracle", "CONCAT(nombre, alta)", "una fecha convertida a texto"),
        ("oracle", "mysql", "nombre || ' ' || ini", "una fecha convertida a texto"),
        ("oracle", "postgresql", "TO_CHAR(ini)", "una fecha convertida a texto"),
        ("mysql", "sqlserver", "CONCAT(ROUND(sal, 1), '%')", "un número con decimales convertido a texto"),
        ("mysql", "postgresql", "CONCAT(ROUND(sal, 6), '%')", "un número con decimales convertido a texto"),
        ("mysql", "postgresql", "CONCAT(sal / 3, '%')", "un número con decimales convertido a texto"),
        ("postgresql", "sqlserver", "'x' || f(id)", "una concatenación con un tipo desconocido"),
        ("sqlserver", "postgresql", "CONVERT(BIT, id)", "una conversión a BIT"),
        ("sqlserver", "postgresql", "ISNULL(CAST(1 AS BIT), 0)", "una conversión a BIT"),  # booleano y número
        ("sqlserver", "postgresql", "NULLIF(CAST(1 AS BIT), 0)", "una conversión a BIT"),
        (
            "sqlserver",
            "postgresql",
            "CAST(CASE CAST(1 AS BIT) WHEN 1 THEN 0 ELSE 1 END AS BIT)",
            "una conversión a BIT",
        ),
        ("postgresql", "sqlserver", "now() AT TIME ZONE 'UTC'", "la zona horaria de AT TIME ZONE"),
        ("postgresql", "sqlserver", "(now() - '7 days'::interval) AT TIME ZONE 'UTC'", "la zona horaria de AT TIME"),
        ("postgresql", "oracle", "ini AT TIME ZONE 'UTC'", "la zona horaria de AT TIME ZONE"),
        ("sqlserver", "postgresql", "YEAR(MAX(ini AT TIME ZONE 'UTC'))", "la zona horaria de AT TIME ZONE"),
        ("postgresql", "sqlserver", "(ini AT TIME ZONE 'UTC')::date", "la zona horaria de AT TIME ZONE"),
        ("sqlserver", "postgresql", "CAST(ini AT TIME ZONE 'UTC' AS DATETIME2)", "la zona horaria de AT TIME ZONE"),
        ("sqlserver", "postgresql", "CAST(FLOOR(PI() * id) AS VARCHAR(20))", "convertido a texto"),
        ("postgresql", "mysql", "(id = 1)::text", "un valor booleano convertido a texto"),
        ("sqlserver", "postgresql", "CAST(ini AS SMALLDATETIME)", "una conversión a SMALLDATETIME"),
        ("sqlserver", "postgresql", "CAST(FLOOR(CAST(id AS FLOAT)) AS VARCHAR(20))", "convertido a texto"),
        ("postgresql", "mysql", "(EXTRACT(second FROM ini))::text", "un número con decimales convertido a texto"),
        ("sqlserver", "oracle", "CONVERT(DATETIME, nombre)", "una conversión de texto a fecha y hora"),
        ("mysql", "oracle", "ini <> '0000-00-00'", "una fecha comparada con un texto"),
        ("oracle", "postgresql", "TO_CHAR(sal)", "un número con decimales convertido a texto"),
        ("postgresql", "oracle", "to_char(ini, 'TMMonth')", "un formato de fecha"),
        ("postgresql", "oracle", "to_char(ini, 'MS')", "un formato de fecha"),
        ("sqlserver", "mysql", "TRY_CAST(nombre AS INT)", "valores no válidos"),
        ("sqlserver", "postgresql", "CAST(ini AS VARCHAR(30))", "una fecha convertida a texto"),
        ("sqlserver", "oracle", "RIGHT(nombre, 2)", "RIGHT"),
        ("postgresql", "oracle", "LEFT(nombre, -2)", "LEFT con una longitud que puede ser negativa"),
        ("postgresql", "oracle", "LEFT(nombre, id)", "LEFT con una longitud que puede ser negativa"),
        ("mysql", "oracle", "LEFT(ini, 10)", "una fecha convertida a texto"),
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
