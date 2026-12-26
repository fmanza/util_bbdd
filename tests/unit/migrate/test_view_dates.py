"""Aritmética de fechas de las vistas (sesión 2026-12-25): unidad, cantidad y tipo del motor origen.

El SQL esperado es el que dio las mismas filas que el origen en motores reales; lo que no tiene equivalente comprobado
se queda sin reescribir.
"""

from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("sqlglot")

from util_bbdd.migrate.ir.models import CanonicalView  # noqa: E402
from util_bbdd.migrate.views.transpiler import ViewTranspileContext, transpile_view, transpile_views  # noqa: E402

pytestmark = pytest.mark.unit

TYPES = {
    "mysql": {"id": "int", "alta": "date", "ini": "datetime", "fin": "datetime", "ts": "timestamp"},
    "sqlserver": {"id": "int", "alta": "date", "ini": "datetime2(6)", "fin": "datetime", "ts": "datetimeoffset(7)"},
    "postgresql": {
        "id": "integer",
        "alta": "date",
        "ini": "timestamp without time zone",
        "fin": "timestamp without time zone",
        "ts": "timestamp with time zone",
    },
    "oracle": {"id": "NUMBER(10,0)", "alta": "DATE", "ini": "DATE", "fin": "DATE", "ts": "TIMESTAMP(6)", "n": "NUMBER"},
}
TYPES["mariadb"] = TYPES["mysql"]


def _ctx(source: str, target: str, *views: str) -> ViewTranspileContext:
    upper = source == "oracle"
    names = {name: name.upper() if upper else name for name in ("e", *views)}
    columns = {name.upper() if upper else name: kind for name, kind in TYPES[source].items()}
    return ViewTranspileContext(
        source_engine=source,
        target_engine=target,
        source_schema="s",
        object_names=names,
        column_types={names["e"]: columns},
        integer_columns={names["e"]: frozenset({"ID"} if upper else {"id"})},
    )


def _view(sql: str, name: str = "v") -> CanonicalView:
    return CanonicalView(name, name, "s", sql, [], "", [])


def _expression(source: str, target: str, expression: str) -> str:
    """SQL del destino de ``expression``, sin alias de tabla ni comillas."""
    view = transpile_view(_view(f"SELECT {expression} AS r FROM e"), _ctx(source, target))
    assert [w.code for w in view.warnings][0] == "VIEW_REWRITTEN", view.warnings[0].message
    sql = view.query.removeprefix("SELECT ").split(" AS r FROM")[0].split(" AS R FROM")[0]
    for text in ("e.", "E.", "`", '"', "[", "]"):
        sql = sql.replace(text, "")
    return sql.lower()


def _reason(source: str, target: str, expression: str) -> str:
    query = f"SELECT {expression} AS r FROM e"
    view = transpile_view(_view(query), _ctx(source, target))
    assert [w.code for w in view.warnings] == ["VIEW_NOT_REWRITTEN"], view.query
    assert view.query == query
    return view.warnings[0].message


@pytest.mark.parametrize(
    ("source", "target", "expression", "expected"),
    [
        ("mysql", "oracle", "ini + interval 2 hour", "(ini + numtodsinterval(2, 'hour'))"),
        ("sqlserver", "oracle", "DATEADD(hh, 2, ini)", "(ini + numtodsinterval(2, 'hour'))"),
        ("mysql", "oracle", "ini - interval 2 week", "(ini - numtodsinterval(2 * 7, 'day'))"),
        ("mysql", "oracle", "alta + interval 2 day", "(alta + 2)"),
        ("mysql", "postgresql", "alta + interval 2 day", "cast((alta + interval '2 day') as date)"),
        ("mysql", "postgresql", "alta + interval 1 quarter", "cast((alta + interval '3 month') as date)"),
        ("mysql", "sqlserver", "alta + interval 2 hour", "dateadd(hour, 2, cast(alta as datetime2))"),
        ("mysql", "sqlserver", "ini - interval 30 day", "dateadd(day, -30, ini)"),
        ("mysql", "postgresql", "ini + interval `id` day", "(ini + id * interval '1 day')"),
        ("mysql", "postgresql", "ts + interval -3 minute", "(ts + (-3) * interval '1 minute')"),
        ("postgresql", "mysql", "ini + '1 day'::interval", "date_add(ini, interval 1 day)"),
        ("postgresql", "mysql", "ts - '02:00:00'::interval", "date_sub(ts, interval 2 hour)"),
        ("postgresql", "sqlserver", "ini + '00:01:30'::interval", "dateadd(second, 90, ini)"),
        ("postgresql", "mysql", "alta + 1", "date_add(alta, interval 1 day)"),
        ("oracle", "mysql", "ini - 1 + 1", "date_add(date_sub(ini, interval 1 day), interval 1 day)"),
        ("oracle", "mysql", "ini + 0.5", "date_add(ini, interval 43200 second)"),
        ("sqlserver", "postgresql", "fin + 0.5", "(fin + interval '43200 second')"),
    ],
)
def test_shift(source: str, target: str, expression: str, expected: str) -> None:
    assert _expression(source, target, expression) == expected


@pytest.mark.parametrize(
    ("source", "target", "expression", "expected"),
    [
        ("mysql", "sqlserver", "curdate()", "cast(getdate() as date)"),
        ("mysql", "oracle", "alta >= curdate() - interval 7 day", "alta >= (trunc(current_date) - 7)"),
        ("postgresql", "oracle", "CURRENT_DATE - alta", "(trunc(current_date) - alta)"),
        ("oracle", "mysql", "CURRENT_DATE", "current_timestamp()"),  # en Oracle lleva la hora
    ],
)
def test_today(source: str, target: str, expression: str, expected: str) -> None:
    assert _expression(source, target, expression) == expected


@pytest.mark.parametrize("expression", ["NVL2(ini, fin, ini) + 1", "DECODE(id, 1, ini, fin) + 1"])
def test_oracle_conditional_functions_know_their_type(expression: str) -> None:
    assert _expression("oracle", "mysql", expression).startswith("date_add(case when")


def test_operand_of_unknown_type_is_not_taken_as_a_number() -> None:
    """La columna de una tabla fuera del plan podría ser una fecha (o un texto en SQL Server)."""
    for source, sql in (
        ("oracle", "SELECT x.f + 1 AS r FROM otra x"),
        ("sqlserver", "SELECT x.a + x.b AS r FROM otra x"),
    ):
        view = transpile_view(_view(sql), _ctx(source, "mysql"))
        assert "una suma o resta sobre un tipo desconocido" in view.warnings[0].message
    assert _expression("sqlserver", "mysql", "FLOOR(id) + CEILING(id)") == "floor(id) + ceil(id)"


@pytest.mark.parametrize(
    ("source", "expression"),
    [
        ("sqlserver", "ISNULL(CEILING(id), 0) - 1"),
        ("sqlserver", "SUM(FLOOR(id)) + 1"),
        ("sqlserver", "ABS(FLOOR(id)) + 1"),
        ("sqlserver", "CASE WHEN id = 1 THEN FLOOR(id) END - 1"),
        ("oracle", "NVL(TRUNC(id, 1), 0) + 1"),
        ("oracle", "BITAND(id, 1) + 1"),
    ],
)
def test_numeric_functions_inside_others_keep_their_type(source: str, expression: str) -> None:
    view = transpile_view(_view(f"SELECT {expression} AS r FROM e"), _ctx(source, "postgresql"))
    assert view.warnings[0].code == "VIEW_REWRITTEN"


@pytest.mark.parametrize("source", ["sqlserver", "oracle"])
def test_recursive_cte_with_unqualified_columns(source: str) -> None:
    columns = "(id, nivel)" if source == "oracle" else ""  # Oracle la exige en una CTE recursiva
    sql = (
        f"WITH t{columns} AS (SELECT id, 0 AS nivel FROM e WHERE id = 1 "
        "UNION ALL SELECT h.id, nivel + 1 FROM e h JOIN t p ON h.id = p.id) SELECT id, nivel FROM t"
    )
    view = transpile_view(_view(sql), _ctx(source, "postgresql"))
    assert view.warnings[0].code == "VIEW_REWRITTEN"
    assert view.query.startswith("WITH RECURSIVE")
    assert "nivel + 1" in view.query.lower()


def test_recursive_keyword_and_column_list_by_target() -> None:
    sql = "WITH {}t AS (SELECT id, 0 AS n FROM e UNION ALL SELECT id, n + 1 FROM t WHERE n < 3) SELECT id, n FROM t"
    assert transpile_view(_view(sql.format("")), _ctx("sqlserver", "mysql")).query.startswith("WITH RECURSIVE t AS (")
    oracle = transpile_view(_view(sql.format("RECURSIVE ")), _ctx("postgresql", "oracle")).query
    assert oracle.upper().startswith("WITH T(ID, N) AS (")
    assert transpile_view(_view(sql.format("RECURSIVE ")), _ctx("mysql", "sqlserver")).query.startswith("WITH t AS (")
    plain = "WITH t AS (SELECT id FROM e) SELECT id FROM t"
    assert transpile_view(_view(plain), _ctx("sqlserver", "mysql")).query.startswith("WITH t AS (")


@pytest.mark.parametrize(
    ("source", "target", "expression", "expected"),
    [
        ("mysql", "postgresql", "round(ceil(id / 3) / 2, 2)", " as decimal), 2)"),  # allí no hay round(double, n)
        ("oracle", "postgresql", "REGEXP_COUNT(nombre, 'a') / 2", "cast(regexp_count("),  # si no, división entera
        ("oracle", "sqlserver", "LENGTHB(nombre) / 2", "cast(lengthb("),
        ("postgresql", "mysql", "floor(id) / 2", "floor(id) / 2"),
        ("sqlserver", "postgresql", "FLOOR(id) / 2", "id / 2"),  # allí floor(integer) es double
        ("oracle", "postgresql", "FLOOR(id) / 2", "cast(id as double precision) / 2"),
        ("sqlserver", "oracle", "FLOOR(id) / 2", "trunc(floor(id) / 2)"),
    ],
)
def test_division_of_numeric_functions(source: str, target: str, expression: str, expected: str) -> None:
    assert expected in _expression(source, target, expression)


def test_cte_named_like_a_table() -> None:
    """Dentro de la CTE, ``e`` es la tabla; fuera, la CTE. Con comillas, PostgreSQL leería la tabla en los dos."""
    sql = "WITH e AS (SELECT id FROM e GROUP BY id HAVING SUM(id) - 1 > 1) SELECT id FROM e"
    context = dataclasses.replace(_ctx("oracle", "postgresql"), object_names={"e": "E"})
    query = transpile_view(_view(sql), context).query
    assert query.startswith("WITH E AS (SELECT")
    assert query.count('FROM "E" AS E') == 1 and query.endswith("FROM E AS E")


def test_oracle_union_that_reads_the_table_of_its_own_name() -> None:
    """Sin lista de columnas no es recursiva: Oracle la exige (ORA-32039)."""
    sql = "WITH e AS (SELECT id FROM e UNION ALL SELECT id + 10 FROM e) SELECT id FROM e"
    assert transpile_view(_view(sql), _ctx("oracle", "mysql")).query.startswith("WITH E AS (")


@pytest.mark.parametrize("sql", ["SELECT x.id FROM bd..e x", "WITH c AS (SELECT id FROM e) SELECT x.id FROM bd..c x"])
def test_table_of_the_default_schema_of_another_database(sql: str) -> None:
    result = transpile_view(_view(sql), _ctx("sqlserver", "postgresql"))
    assert "VIEW_EXTERNAL_REFERENCE" in {w.code for w in result.warnings}


@pytest.mark.parametrize("target", ["sqlserver", "mysql", "oracle"])
def test_cte_named_like_a_table_of_another_schema(target: str) -> None:
    """La tabla conserva su schema: no se confunde con la CTE."""
    sql = "WITH c AS (SELECT x.id FROM otro.c x) SELECT c.id FROM c JOIN otro.c y ON y.id = c.id"
    result = transpile_view(_view(sql), _ctx("postgresql", target))
    assert "VIEW_REWRITTEN" in {w.code for w in result.warnings}


@pytest.mark.parametrize(
    ("source", "target", "sql"),
    [
        ("oracle", "sqlserver", "WITH e AS (SELECT id FROM e) SELECT id FROM e"),  # allí sería recursiva
        ("mysql", "oracle", "WITH e AS (SELECT id FROM e) SELECT id FROM e"),  # también (ORA-32039)
        ("oracle", "sqlserver", "SELECT id FROM e WHERE id IN (WITH e AS (SELECT 1 AS id FROM dual) SELECT id FROM e)"),
        ("mysql", "postgresql", "WITH e AS (SELECT 1 AS id) SELECT x.id FROM s.e x"),  # sin el schema sería la CTE
    ],
)
def test_cte_and_table_that_the_target_would_confuse(source: str, target: str, sql: str) -> None:
    assert "una CTE con el nombre de una tabla" in transpile_view(_view(sql), _ctx(source, target)).warnings[0].message


@pytest.mark.parametrize(
    ("source", "sql", "reason"),
    [
        (
            "postgresql",
            "WITH RECURSIVE t AS (SELECT 1 AS n UNION SELECT n + 1 FROM t WHERE n < 3) SELECT n FROM t",
            "una CTE recursiva con UNION sin ALL",
        ),
        (
            "oracle",
            "WITH t(n) AS (SELECT 1 FROM DUAL UNION ALL SELECT n + 1 FROM t WHERE n < 5) "
            "SEARCH DEPTH FIRST BY n SET o SELECT n FROM t",
            "SEARCH o CYCLE en una CTE recursiva",
        ),
    ],
)
def test_recursive_ctes_without_equivalent(source: str, sql: str, reason: str) -> None:
    assert reason in transpile_view(_view(sql), _ctx(source, "sqlserver")).warnings[0].message


def test_having_over_a_cte() -> None:
    sql = "WITH t AS (SELECT id, ini FROM e) SELECT id FROM t GROUP BY id HAVING {}"
    context = _ctx("oracle", "mysql")
    assert transpile_view(_view(sql.format("SUM(id) - 1 > 1")), context).warnings[0].code == "VIEW_REWRITTEN"
    dates = transpile_view(_view(sql.format("MAX(ini) >= '01-JAN-24'")), context)
    assert "una fecha comparada con un texto" in dates.warnings[0].message


def test_having_columns_have_a_type() -> None:
    context = _ctx("oracle", "mysql")
    numbers = transpile_view(_view("SELECT id FROM e GROUP BY id HAVING SUM(id) - MAX(id) > 0"), context)
    assert numbers.warnings[0].code == "VIEW_REWRITTEN"
    dates = transpile_view(_view("SELECT id FROM e GROUP BY id HAVING MAX(ini) >= '01-JAN-24'"), context)
    assert "una fecha comparada con un texto" in dates.warnings[0].message


def test_recursive_cte_columns_have_the_type_of_the_first_query() -> None:
    sql = (
        "WITH c AS (SELECT id, 1 AS n, ini AS f FROM e "
        "UNION ALL SELECT e.id, c.n + 1, DATEADD(DAY, 1, c.f) FROM e JOIN c ON c.id = e.id) SELECT id, n, f FROM c"
    )
    query = transpile_view(_view(sql), _ctx("sqlserver", "mysql")).query
    assert "c.n + 1" in query and "DATE_ADD(c.f, INTERVAL 1 DAY)" in query


def test_fraction_of_a_day_is_rounded_to_seconds() -> None:
    assert _expression("oracle", "mysql", "ini + 1/24") == ("date_add(ini, interval round((1 / 24) * 86400, 0) second)")


def test_months_to_oracle_do_not_jump_to_the_end_of_the_month() -> None:
    """ADD_MONTHS('29-02', 1) es el 31-03; en los demás motores, el 29-03."""
    assert _expression("mysql", "oracle", "alta + interval 1 month") == (
        "least(add_months(alta, 1), add_months(trunc(alta, 'mm'), 1) + (alta - trunc(alta, 'mm')))"
    )
    assert "numtodsinterval(least(add_months(trunc(ini), -1)," in _expression(
        "mysql", "oracle", "ini - interval 1 month"
    )


@pytest.mark.parametrize(
    ("source", "target", "expression", "expected"),
    [
        ("sqlserver", "mysql", "DATEDIFF(day, alta, ini)", "datediff(ini, alta)"),
        ("sqlserver", "postgresql", "DATEDIFF(day, ini, fin)", "(cast(fin as date) - cast(ini as date))"),
        ("sqlserver", "oracle", "DATEDIFF(day, ini, fin)", "(trunc(fin) - trunc(ini))"),
        ("sqlserver", "oracle", "DATEDIFF(day, '20240101', alta)", "(alta - to_date('2024-01-01', 'yyyy-mm-dd'))"),
        ("sqlserver", "mysql", "DATEDIFF(year, ini, fin)", "(extract(year from fin) - extract(year from ini))"),
        ("sqlserver", "mysql", "DATEDIFF(hour, ini, fin)",
         "(datediff(fin, ini) * 24 + extract(hour from fin) - extract(hour from ini))"),
        ("sqlserver", "mysql", "DATEDIFF(hour, alta, fin)", "(datediff(fin, alta) * 24 + extract(hour from fin) - 0)"),
        ("mysql", "sqlserver", "to_days(`fin`) - to_days(`ini`)", "datediff(day, ini, fin)"),
        ("postgresql", "sqlserver", "alta - alta", "datediff(day, alta, alta)"),
        ("oracle", "mysql", "(fin - ini) * 24", "((timestampdiff(second, ini, fin) / 86400e0)) * 24"),
        ("oracle", "sqlserver", "fin - ini", "(datediff_big(second, ini, fin) / 86400e0)"),
        ("oracle", "postgresql", "NVL(fin, SYSDATE) - ini",
         "(extract(epoch from (coalesce(fin, current_timestamp) - ini)) / 86400)"),
    ],
)  # fmt: skip
def test_difference(source: str, target: str, expression: str, expected: str) -> None:
    assert _expression(source, target, expression) == expected


@pytest.mark.parametrize(
    ("source", "expression", "reason"),
    [
        ("mysql", "alta + 1", "una fecha usada como número"),
        ("mysql", "ini + interval '1:30' hour_minute", "HOUR_MINUTE"),
        ("mysql", "timestampdiff(hour, ini, fin)", "TIMESTAMPDIFF"),
        ("sqlserver", "DATEDIFF(week, ini, fin)", "DATEDIFF en semanas"),
        ("sqlserver", "DATEADD(ms, 5, ini)", "la unidad de fecha"),
        ("postgresql", "fin - ini", "la resta de fechas con hora"),
        ("postgresql", "ini + id * '1 day'::interval", "operaciones con intervalos"),
        ("sqlserver", "fin + '1'", "una suma de fecha y texto"),
        ("postgresql", "ini + '1 mon 2 days'::interval", "intervalos que no son una cantidad y una unidad"),
        ("oracle", "ts + 1", "TIMESTAMP ± número"),
        ("oracle", "ts - ini", "la resta de fechas con hora"),
        ("oracle", "ADD_MONTHS(ini, 1)", "ADD_MONTHS"),
        ("oracle", "TRUNC(ini)", "TRUNC"),
    ],
)
def test_without_equivalent_is_not_rewritten(source: str, expression: str, reason: str) -> None:
    target = "mariadb" if source == "oracle" else "oracle" if source != "postgresql" else "mysql"
    assert reason in _reason(source, target, expression)


def test_number_from_a_date_difference_is_not_taken_as_a_date() -> None:
    """``NVL(fin - ini, 0) + 1`` suma 1 a un número: sqlglot daba a la resta el tipo de sus operandos."""
    sql = _expression("oracle", "mysql", "NVL(fin - ini, 0) + 1")
    assert sql.endswith(", 0) + 1") and "date_add" not in sql

    outer = transpile_view(
        _view("SELECT x.d + 1 AS r FROM (SELECT fin - ini AS d FROM e) x"), _ctx("oracle", "mysql")
    ).query
    assert "DATE_ADD" not in outer


def test_view_over_view_knows_its_column_types_in_any_order() -> None:
    views = [_view("SELECT id, d + INTERVAL 1 HOUR AS r FROM base", "v"), _view("SELECT id, ini AS d FROM e", "base")]
    top, base = transpile_views(views, _ctx("mysql", "oracle", "v", "base"))
    assert (top.name, base.name) == ("v", "base")
    assert "NUMTODSINTERVAL(1, 'HOUR')" in top.query


def test_between_mysql_and_mariadb_nothing_is_checked() -> None:
    view = transpile_view(_view("SELECT timestampdiff(hour, ini, fin) AS r FROM e"), _ctx("mysql", "mariadb"))
    assert view.warnings[0].code == "VIEW_REWRITTEN"
