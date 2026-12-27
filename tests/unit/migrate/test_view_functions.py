"""Funciones con el mismo nombre y otro resultado, ``BIT``, booleanos y zonas horarias (sesión 2026-12-26).

El SQL esperado se comprobó en los cinco motores reales: ``tests/integration/test_migrate_views_e2e.py``.
"""

from __future__ import annotations

import pytest

pytest.importorskip("sqlglot")

from util_bbdd.migrate.ir.models import CanonicalView  # noqa: E402
from util_bbdd.migrate.views._nodes import source_column_type  # noqa: E402
from util_bbdd.migrate.views.transpiler import ViewTranspileContext, transpile_view, transpile_views  # noqa: E402

pytestmark = pytest.mark.unit

TYPES = {
    "mysql": {"id": "int", "ch": "char(10)", "b1": "bit(1)", "b8": "bit(8)", "pos": "int", "nul": "int", "txt": "varchar(50)", "sal": "decimal(10,3)", "dbl": "double",
              "flag": "tinyint(1)", "ini": "datetime"},
    "sqlserver": {"id": "int", "pos": "int", "nul": "int", "txt": "varchar(50)", "nt": "nvarchar(50)", "flag": "bit",
                  "sal": "decimal(10,3)", "dbl": "float", "ini": "datetime2(6)", "tz": "datetimeoffset(6)",
                  "gr": "bigint", "ch": "char(10)", "ti": "tinyint"},
    "postgresql": {"id": "integer", "pos": "integer", "nul": "integer", "txt": "character varying(50)",
                   "sal": "numeric(10,3)", "dbl": "double precision", "flag": "boolean",
                   "ini": "timestamp without time zone", "tz": "timestamp with time zone", "ch": "character(10)"},
    "oracle": {"ID": "NUMBER(10,0)", "POS": "NUMBER(10,0)", "NUL": "NUMBER(10,0)", "TXT": "VARCHAR2(50)",
               "SAL": "NUMBER(10,3)", "DBL": "BINARY_DOUBLE", "INI": "DATE", "TZ": "TIMESTAMP(6) WITH TIME ZONE",
               "CH": "CHAR(10)", "NN": "NUMBER"},
}  # fmt: skip


TYPES["mariadb"] = TYPES["mysql"]


def _view(source: str, target: str, sql: str) -> CanonicalView:
    table = "E" if source == "oracle" else "e"
    whole = frozenset({"ID", "POS", "NUL"}) if source == "oracle" else frozenset({"id", "pos", "nul"})
    context = ViewTranspileContext(
        source_engine=source,
        target_engine=target,
        source_schema="s",
        object_names={"e": table},
        column_types={table: TYPES[source]},
        integer_columns={table: whole},
    )
    return transpile_view(CanonicalView("v", "v", "s", sql, [], "", []), context)


def _expression(source: str, target: str, expression: str) -> str:
    """Traducción de ``expression``, sin alias de tabla ni comillas."""
    view = _view(source, target, f"SELECT {expression} AS r FROM e")
    assert view.warnings[0].code == "VIEW_REWRITTEN", view.warnings[0].message
    query = view.query
    for quote in ('"', "`", "[", "]", "e.", "E."):
        query = query.replace(quote, "")
    return " ".join(query.split()).removeprefix("SELECT ").rsplit(" AS ", 1 if target == "oracle" else 2)[0].lower()


def _where(source: str, target: str, condition: str) -> str:
    view = _view(source, target, f"SELECT id FROM e WHERE {condition}")
    assert view.warnings[0].code == "VIEW_REWRITTEN", view.warnings[0].message
    return view.query.split(" WHERE ")[1].replace('"', "").replace("[", "").replace("]", "").replace("e.", "").lower()


@pytest.mark.parametrize(
    ("source", "target", "expression", "expected"),
    [
        # AVG de un entero: SQL Server da un entero
        ("sqlserver", "mysql", "AVG(id)", "truncate(avg(id), 0)"),
        ("sqlserver", "oracle", "AVG(DISTINCT id)", "trunc(avg(distinct id))"),
        ("sqlserver", "postgresql", "AVG(id) / 2", "cast(trunc(avg(id)) as bigint) / 2"),
        (
            "sqlserver",
            "postgresql",
            "AVG(id) OVER (PARTITION BY pos)",
            "cast(trunc(avg(id) over (partition by pos)) as",
        ),
        ("mysql", "sqlserver", "AVG(id)", "avg(cast(id as numeric(38, 10)))"),
        ("oracle", "sqlserver", "AVG(sal)", "avg(sal)"),
        # ROUND y SUM
        ("sqlserver", "mysql", "ROUND(sal, 1, 1)", "truncate(sal, 1)"),
        ("sqlserver", "postgresql", "ROUND(sal, 0, 1)", "trunc(sal)"),
        ("sqlserver", "oracle", "ROUND(sal, 1, 0)", "round(sal, 1)"),
        ("sqlserver", "postgresql", "ROUND(id, 0) / 2", "cast(round(id, 0) as bigint) / 2"),
        ("sqlserver", "postgresql", "SUM(gr) / 2", "cast(sum(gr) as bigint) / 2"),
        ("sqlserver", "postgresql", "SUM(id) / 2", "sum(id) / 2"),
        ("oracle", "sqlserver", "ROUND(sal)", "round(sal, 0)"),
        ("postgresql", "sqlserver", "round(id::double precision)", "round(cast(id as numeric(38, 0)), 0)"),
        # GREATEST y LEAST con NULL
        ("mysql", "postgresql", "GREATEST(id, 1)", "case when not id is null then greatest(id, 1) end"),
        ("postgresql", "mysql", "GREATEST(id, nul)", "coalesce(greatest(id, nul), id, nul)"),
        ("sqlserver", "oracle", "LEAST(nul, 1, 2)", "coalesce(least(nul, 1, 2), least(1, 2))"),
        ("mysql", "mariadb", "GREATEST(id, nul)", "greatest(id, nul)"),
        # Longitudes
        ("mysql", "postgresql", "LENGTH(txt)", "octet_length(txt)"),
        ("mysql", "oracle", "LENGTH(txt)", "lengthb(txt)"),
        ("mariadb", "postgresql", "octet_length(id)", "length(cast(id as varchar(50)))"),
        ("mysql", "sqlserver", "CHAR_LENGTH(txt)", "cast(datalength(cast(txt as nvarchar(max))) / 2 as int)"),
        ("sqlserver", "postgresql", "LEN(txt)", "length(rtrim(txt))"),
        ("sqlserver", "oracle", "LEN(txt)", "case when txt is not null then nvl(length(rtrim(txt)), 0) end"),
        # SUBSTR, LEFT e INSTR
        ("mysql", "sqlserver", "SUBSTR(txt, 2)", "substring(txt, 2, 2147483647)"),
        ("mysql", "postgresql", "SUBSTR(txt, 0, 3)", "case when txt is not null then '' end"),
        ("oracle", "mysql", "SUBSTR(txt, 0, 3)", "substring(txt, 1, 3)"),
        ("sqlserver", "mysql", "SUBSTRING(txt, -1, 4)", "substring(txt, 1, 2)"),
        ("oracle", "postgresql", "SUBSTR(txt, -3, 2)", "case when length(txt) < 3 then '' else substring(txt, length("),
        ("mysql", "oracle", "SUBSTR(txt, -3, 2)", "substr(txt, -3, 2)"),
        ("mysql", "postgresql", "LEFT(txt, -1)", "case when txt is not null then '' end"),
        ("postgresql", "mysql", "left(txt, -1)", "left(txt, case when char_length(txt) > 1 then char_length(txt) - 1"),
        ("mysql", "sqlserver", "LEFT(txt, LOCATE(' ', txt) - 1)", "< 0 then 0 else"),
        ("oracle", "mysql", "INSTR(txt, 'a', 1, 1)", "locate('a', txt)"),
        ("sqlserver", "oracle", "CHARINDEX('a', txt, 0)", "instr(txt, 'a')"),
        # Concatenar con NULL
        ("mysql", "oracle", "CONCAT(txt, '-')", "case when not txt is null then txt || '-' end"),
        ("oracle", "mysql", "txt || '-'", "concat(coalesce(txt, ''), '-')"),
        ("oracle", "postgresql", "txt || txt", "nullif(coalesce(txt, '') || coalesce(txt, ''), '')"),
        ("oracle", "mysql", "txt || txt", "case when txt is not null or txt is not null then concat("),
        ("mysql", "postgresql", "ROUND(sal / (SELECT SUM(sal) FROM e x), 2)", "as decimal), 2)"),
        ("oracle", "sqlserver", "txt || '-'", "coalesce(txt, '') + '-'"),
        ("sqlserver", "oracle", "CONCAT(txt, '-', nt)", "txt || '-' || nt"),
        ("sqlserver", "oracle", "ISNULL(nt, '?')", "coalesce(nt, n'?')"),
        ("sqlserver", "oracle", "ISNULL(REPLACE(nt, 'a', 'b'), '?')", "coalesce(replace(nt, 'a', 'b'), n'?')"),
        ("sqlserver", "oracle", "CASE WHEN nt = 'x' THEN 'a' ELSE 'b' END", "then 'a' else 'b' end"),
    ],
)
def test_function_keeps_its_value(source: str, target: str, expression: str, expected: str) -> None:
    assert expected in _expression(source, target, expression)


@pytest.mark.parametrize(
    ("source", "target", "expression", "expected"),
    [
        ("sqlserver", "postgresql", "ISNULL(flag, 0)", "coalesce(flag, false)"),
        ("sqlserver", "postgresql", "ISNULL(CAST(1 AS BIT), 0)", "coalesce(true, false)"),
        ("sqlserver", "postgresql", "flag * id", "cast(flag as int) * id"),
        ("sqlserver", "postgresql", "CASE WHEN id > 0 THEN flag ELSE id END", "then cast(flag as int) else id end"),
        ("sqlserver", "postgresql", "CASE flag WHEN 1 THEN 'S' END", "case flag when true then 's' end"),
        ("postgresql", "sqlserver", "CASE WHEN flag THEN 'S' END", "case when flag = 1 then 's' end"),
        ("postgresql", "oracle", "COALESCE(flag, false)", "coalesce(flag, 0)"),
        ("postgresql", "sqlserver", "id > 0", "case when id > 0 then 1 when not (id > 0) then 0 end"),
        ("postgresql", "sqlserver", "bool_or(flag)", "max(cast(flag as int))"),
        ("mysql", "postgresql", "SUM(id > 0)", "sum(cast((id > 0) as int))"),
        ("mysql", "postgresql", "txt IS NULL", "cast((txt is null) as int)"),
        ("mysql", "mariadb", "SUM(id > 0)", "sum(id > 0)"),
        ("mysql", "sqlserver", "SUM(id > 0)", "sum(case when id > 0 then 1 when not (id > 0) then 0 end)"),
        ("mysql", "sqlserver", "NOT EXISTS (SELECT 1 FROM e x)", "then 1 else 0 end"),
        ("mysql", "postgresql", "IFNULL(id > 0, FALSE)", "coalesce(cast((id > 0) as int), 0)"),
        ("postgresql", "mysql", "id::boolean", "id <> 0"),
        ("sqlserver", "oracle", "id & 4", "bitand(id, 4)"),
        ("mysql", "oracle", "id & 4", "bitand(id, 4)"),
        ("oracle", "postgresql", "BITAND(id, 4)", "(id) & (4)"),
        ("sqlserver", "mysql", "id | 1", "cast(id | 1 as signed)"),
        ("mysql", "mariadb", "txt REGEXP 'b'", "(txt regexp 'b')"),
        ("sqlserver", "postgresql", "LAG(flag, 1, 0) OVER (ORDER BY id)", "lag(flag, 1, false)"),
        ("sqlserver", "postgresql", "SUM(CASE WHEN id = 1 THEN flag ELSE 0 END)", "then cast(flag as int) else 0 end"),
    ],
)
def test_boolean_value(source: str, target: str, expression: str, expected: str) -> None:
    assert expected in _expression(source, target, expression)


@pytest.mark.parametrize(
    ("source", "target", "condition", "expected"),
    [
        ("sqlserver", "postgresql", "flag = 1", "flag = true"),
        ("sqlserver", "postgresql", "flag IN (0, 1)", "flag in (false, true)"),
        ("sqlserver", "postgresql", "flag = 'true'", "flag = true"),
        ("sqlserver", "postgresql", "flag = id", "cast(flag as int) = id"),
        ("sqlserver", "mysql", "flag = 'true'", "flag = 1"),
        ("postgresql", "sqlserver", "flag", "flag = 1"),
        ("postgresql", "oracle", "NOT flag AND id > 0", "not flag = 1 and id > 0"),
        ("postgresql", "sqlserver", "flag IS TRUE", "coalesce(flag, 0) = 1"),
        ("postgresql", "sqlserver", "flag IS FALSE", "coalesce(flag, 1) = 0"),
        ("mysql", "sqlserver", "flag", "flag <> 0"),
        ("mysql", "postgresql", "txt LIKE 'a!%' ESCAPE '!'", "txt like 'a!%' escape '!'"),
        ("mysql", "sqlserver", "txt NOT LIKE 'a!%' ESCAPE '!'", "txt not like 'a!%' escape '!'"),
        ("mysql", "postgresql", "COALESCE(id > 0, FALSE)", "coalesce(cast((id > 0) as int), 0) <> 0"),
        ("mysql", "postgresql", "(id = pos) IS TRUE", "case when id = pos then 1 else 0 end = 1"),
        ("sqlserver", "postgresql", "flag IN (SELECT x.id FROM e x)", "cast(flag as int) in (select x.id"),
        ("sqlserver", "postgresql", "id IN (SELECT x.flag FROM e x)", "id in (select cast(x.flag as int)"),
        ("mysql", "postgresql", "flag IS TRUE", "coalesce(flag, 0) <> 0"),
        ("mysql", "postgresql", "(id = 1) = TRUE", "(cast((id = 1) as int)) = 1"),
        ("mysql", "postgresql", "(id > 0) XOR (pos > 0)", "(((id > 0)) and not ((pos > 0))) or"),
        ("mysql", "sqlserver", "flag XOR pos", "((flag <> 0) and not (pos <> 0)) or (not (flag <> 0) and (pos <> 0))"),
        ("mysql", "sqlserver", "id > ALL (SELECT pos FROM e x)", "id > all (select"),
        ("postgresql", "sqlserver", "(id > 0) IS NOT TRUE", "not case when id > 0 then 1 else 0 end = 1"),
        ("postgresql", "oracle", "txt ~~ like_escape('a!%', '!')", "txt like 'a!%' escape '!'"),
        ("postgresql", "mysql", "txt !~~ like_escape('a!%', '!')", "txt not like 'a!%' escape '!'"),
        ("postgresql", "sqlserver", "id = ANY (ARRAY[1, 2])", "id in (1, 2)"),
        ("postgresql", "mysql", "txt::text <> ALL ((ARRAY['a'::character varying])::text[])", "not txt in ("),
    ],
)
def test_boolean_condition(source: str, target: str, condition: str, expected: str) -> None:
    assert expected in _where(source, target, condition)


@pytest.mark.parametrize(
    ("source", "sql", "expected"),
    [
        ("sqlserver", "SELECT x.a FROM (SELECT CASE WHEN id = 1 THEN flag ELSE 5 END AS a FROM e) x WHERE x.a = 1",
         'WHERE x."a" = 1'),
        ("sqlserver", "SELECT x.a FROM (SELECT ISNULL(flag, 0) AS a FROM e) x WHERE x.a = 1", 'WHERE x."a" = TRUE'),
        ("sqlserver", "SELECT x.a FROM (SELECT flag AS a FROM e UNION ALL SELECT id FROM e) x WHERE x.a = 1",
         'WHERE x."a" = 1'),
        ("mysql", "SELECT x.a FROM (SELECT id > 0 AS a FROM e) x WHERE x.a", 'WHERE x."a" <> 0'),
    ],
)  # fmt: skip
def test_kind_of_a_derived_column(source: str, sql: str, expected: str) -> None:
    """La consulta de fuera compara con el tipo que ha quedado dentro."""
    query = _view(source, "postgresql", sql).query
    assert expected.replace('"', "").lower() in query.replace('"', "").lower()


def test_kind_of_a_column_of_another_view() -> None:
    context = ViewTranspileContext(
        source_engine="mysql",
        target_engine="postgresql",
        source_schema="s",
        object_names={"e": "e", "v1": "v1", "v2": "v2"},
        column_types={"e": TYPES["mysql"]},
    )
    views = [
        CanonicalView("v2", "v2", "s", "SELECT id FROM v1 WHERE a", [], "", []),
        CanonicalView("v1", "v1", "s", "SELECT id, id > 0 AS a FROM e", [], "", []),
    ]
    assert transpile_views(views, context)[0].query.replace('"', "").endswith("WHERE v1.a <> 0")


def test_bit_in_a_union() -> None:
    query = _view("sqlserver", "postgresql", "SELECT flag AS r FROM e UNION ALL SELECT 1").query
    assert "SELECT CAST(" in query and "UNION ALL SELECT 1" in query  # allí la unión es un entero
    query = _view("sqlserver", "postgresql", "SELECT flag AS r FROM e UNION ALL SELECT id FROM e").query
    assert "CAST(" in query.split("UNION")[0]


@pytest.mark.parametrize(
    ("source", "target", "expression", "expected"),
    [
        ("postgresql", "oracle", "ini AT TIME ZONE 'UTC'", "from_tz(cast(ini as timestamp), 'utc')"),
        ("postgresql", "oracle", "tz AT TIME ZONE 'Europe/Madrid'", "cast(tz at time zone 'europe/madrid' as timestamp(6))"),
        ("postgresql", "sqlserver", "tz AT TIME ZONE 'UTC'", "cast(tz at time zone 'utc' as datetime2(6))"),
        ("oracle", "postgresql", "FROM_TZ(CAST(ini AS TIMESTAMP), 'UTC')", "at time zone 'utc'"),
        ("oracle", "postgresql", "EXTRACT(HOUR FROM tz)", "extract(hour from tz at time zone 'utc')"),
    ],
)  # fmt: skip
def test_time_zone(source: str, target: str, expression: str, expected: str) -> None:
    assert expected in _expression(source, target, expression)


@pytest.mark.parametrize(
    ("source", "target", "expression", "reason"),
    [
        ("mysql", "sqlserver", "ROUND(dbl, 1)", "ROUND de un número en coma flotante"),
        ("sqlserver", "mysql", "ROUND(sal, 1, id)", "ROUND con un modo variable"),
        ("sqlserver", "mysql", "AVG(dbo.f(id))", "AVG de un tipo desconocido"),
        ("postgresql", "mysql", "GREATEST(id, pos, nul)", "más de dos valores que pueden ser NULL"),
        ("mysql", "postgresql", "GREATEST(RAND(), id)", "habría que calcular varias veces"),
        ("mysql", "sqlserver", "LENGTH(txt)", "la longitud en bytes de un texto"),
        ("sqlserver", "mysql", "DATALENGTH(id)", "la longitud en bytes de un texto"),
        ("sqlserver", "oracle", "id | pos", "una operación de bits"),
        ("mysql", "oracle", "id & pos", "una operación de bits"),
        ("mysql", "postgresql", "id | 1", "una operación de bits"),
        ("postgresql", "mariadb", "LAG(id, 1, 0) OVER (ORDER BY id)", "LAG o LEAD con un valor por defecto"),
        ("postgresql", "mysql", "txt::boolean", "una conversión a BIT"),
        ("mysql", "oracle", "CONCAT_WS('-', txt, txt)", "la función CONCAT_WS, que no existe en Oracle"),
        ("sqlserver", "mysql", "DATALENGTH(txt)", "la longitud en bytes de un texto"),
        ("mysql", "postgresql", "SUBSTR(txt, pos, 2)", "SUBSTR con una posición que puede ser 0 o negativa"),
        ("mysql", "postgresql", "SUBSTR(txt, sal)", "puede no ser un entero"),
        ("oracle", "mysql", "INSTR(txt, 'a', 1, 2)", "INSTR con una ocurrencia"),
        ("oracle", "mysql", "INSTR(txt, 'a', -1)", "INSTR con un inicio"),
        ("sqlserver", "oracle", "ISNULL(nt, txt)", "una mezcla de VARCHAR y NVARCHAR"),
        ("sqlserver", "mysql", "~flag", "una operación de bits sobre un BIT"),
        ("postgresql", "sqlserver", "tz AT TIME ZONE 'Europe/Madrid'", "no se llama igual en SQL Server"),
        ("postgresql", "sqlserver", "tz::date", "convertida a la de la sesión"),
        ("postgresql", "oracle", "CASE WHEN tz > ini THEN 1 END", "comparada con otra sin ella"),
        ("oracle", "postgresql", "SYS_CONTEXT('USERENV', 'DB_NAME')", "SYS_CONTEXT, que no existe en PostgreSQL"),
        ("mysql", "sqlserver", "LPAD(txt, 5, '0')", "la función LPAD, que no existe en SQL Server"),
        ("oracle", "mysql", "REGEXP_COUNT(txt, 'a')", "la función REGEXP_COUNT, que no existe en MySQL"),
    ],
)
def test_without_equivalent_is_not_rewritten(source: str, target: str, expression: str, reason: str) -> None:
    view = _view(source, target, f"SELECT {expression} AS r FROM e")
    assert [warning.code for warning in view.warnings] == ["VIEW_NOT_REWRITTEN"], view.query
    assert reason in view.warnings[0].message


def test_user_function_named_like_a_missing_one() -> None:
    """Con su schema delante no es la función del motor."""
    view = _view("postgresql", "sqlserver", "SELECT otro.lpad(id) AS r FROM e")
    assert view.warnings[0].code != "VIEW_NOT_REWRITTEN", view.warnings[0].message


@pytest.mark.parametrize(
    ("source", "target", "expression", "expected"),
    [
        # IF en el ELSE de un CASE: no es una rama WHEN
        ("mysql", "postgresql", "case pos when 1 then 'a' else if((id > 0),'b','c') end", "case when (id > 0) then"),
        ("mysql", "sqlserver", "case pos when 1 then 'a' else if(id,'b','c') end", "iif(id <> 0, 'b', 'c')"),
        ("sqlserver", "postgresql", "CASE WHEN pos = 1 THEN flag ELSE IIF(id = 1, flag, 0) END", "then cast(flag as int) else case when id = 1 then cast(flag as int) else 0"),
        # CHAR(n): solo SQL Server y Oracle lo completan con espacios
        ("postgresql", "sqlserver", "length(ch)", "datalength(cast(rtrim(ch) as nvarcharmax))".replace("max", "(max)")),
        ("postgresql", "oracle", "ch::text || 'x'", "rtrim(ch) || 'x'"),
        ("sqlserver", "postgresql", "ch + 'x'", "rpad(ch, 10, ' ') || 'x'"),
        ("sqlserver", "oracle", "LEN(ch)", "nvl(length(rtrim(ch)), 0)"),
        ("mysql", "postgresql", "cast(id as char)", "cast(id as text)"),
        ("sqlserver", "oracle", "CAST(id AS NVARCHAR(5))", "cast(id as nvarchar2(5))"),
        ("mysql", "oracle", "cast(id as char(5))", "cast(id as varchar2(5 char))"),
        ("sqlserver", "postgresql", "CAST(txt AS VARCHAR)", "cast(txt as varchar(30))"),
        # Textos de cualquier alfabeto en SQL Server
        ("postgresql", "sqlserver", "txt || '日本'", "n'日本'"),
        ("mysql", "sqlserver", "cast(txt as char(5))", "cast(txt as nvarchar(5))"),
        # Desviación y varianza
        ("mysql", "sqlserver", "std(id)", "stdevp(id)"),
        ("sqlserver", "postgresql", "VARP(id)", "var_pop(id)"),
        ("oracle", "postgresql", "STDDEV(ID)", "case when count(id) = 1 then 0 else stddev_samp(id) end"),
        ("oracle", "sqlserver", "VARIANCE(ID) OVER (PARTITION BY POS)", "else var(id) over (partition by pos) end"),
        # BIT hacia un número que no es INT
        ("sqlserver", "postgresql", "AVG(CAST(flag AS FLOAT))", "avg(cast(cast(flag as int) as double precision))"),
        ("sqlserver", "postgresql", "ABS(flag)", "abs(cast(flag as int))"),
        ("sqlserver", "postgresql", "NULLIF(1, flag)", "nullif(1, cast(flag as int))"),
        ("sqlserver", "oracle", "CAST(id AS TINYINT)", "cast(id as number(3, 0))"),
        ("mysql", "postgresql", "sum(b1)", "sum(cast(b1 as int))"),
        ("mysql", "oracle", "sum(b1)", "sum(b1)"),
        ("mariadb", "oracle", "octet_length(ch)", "lengthb(rtrim(ch))"),
        ("mysql", "postgresql", "length(ch)", "octet_length(cast(ch as text))"),
        ("postgresql", "oracle", "bool_or(flag) FILTER (WHERE id > 1)", "max(case when id > 1 then cast(flag as int) end)"),
        # BITAND de un número con decimales
        ("oracle", "postgresql", "BITAND(NN, 4)", "cast(trunc(nn) as bigint) & (4)"),
        ("postgresql", "sqlserver", "count(CASE WHEN id > 1 THEN 1 ELSE NULL::integer END)", "else cast(null as integer) end"),
    ],
)  # fmt: skip
def test_second_review(source: str, target: str, expression: str, expected: str) -> None:
    assert expected in _expression(source, target, expression)


@pytest.mark.parametrize(
    ("source", "target", "condition", "expected"),
    [
        ("postgresql", "mysql", "flag = id::boolean", "flag = (id <> 0)"),
        ("mysql", "sqlserver", "(flag & 1)", "(flag & 1 <> 0)"),
        ("mysql", "sqlserver", "not((flag))", "not ((flag <> 0))"),
        ("mysql", "sqlserver", "(flag) and (pos)", "(flag <> 0) and (pos <> 0)"),
        ("mysql", "postgresql", "0 <> b1", "0 <> cast(b1 as int)"),
        ("sqlserver", "postgresql", "flag = N'true'", "flag = true"),
    ],
)
def test_second_review_conditions(source: str, target: str, condition: str, expected: str) -> None:
    assert _where(source, target, condition) == expected


@pytest.mark.parametrize(
    ("source", "target", "condition", "expected"),
    [
        ("postgresql", "sqlserver", r"txt LIKE 'a\_%'", r"LIKE 'a\_%' ESCAPE '\'"),
        ("mysql", "oracle", r"txt not like 'a\_%'", r"NOT LIKE 'a\_%' ESCAPE '\'"),
        ("sqlserver", "postgresql", "txt LIKE '%[_]%'", r"LIKE '%\_%'"),
        ("sqlserver", "oracle", "txt LIKE '%[%]%'", r"LIKE '%\%%' ESCAPE '\'"),
        ("sqlserver", "postgresql", r"txt LIKE 'a\b%'", r"LIKE 'a\\b%'"),
        ("oracle", "sqlserver", "TXT LIKE '[1]%'", r"LIKE '\[1]%' ESCAPE '\'"),
        ("oracle", "postgresql", "TXT LIKE 'a!_%' ESCAPE '!'", "LIKE 'a!_%' ESCAPE '!'"),
        ("postgresql", "mysql", r"txt LIKE 'a\_%'", r"LIKE 'a\\_%'"),
    ],
)
def test_like_patterns(source: str, target: str, condition: str, expected: str) -> None:
    view = _view(source, target, f"SELECT id FROM e WHERE {condition}")
    assert view.warnings[0].code == "VIEW_REWRITTEN", view.warnings[0].message
    assert view.query.endswith(expected), view.query


@pytest.mark.parametrize(
    ("source", "target", "expression", "reason"),
    [
        ("sqlserver", "oracle", "CASE WHEN pos = 1 THEN 'x' ELSE IIF(id = 1, nt, txt) END", "VARCHAR y NVARCHAR"),
        ("mysql", "sqlserver", "round(std(id), 2)", "ROUND de un número en coma flotante"),
        ("mysql", "postgresql", "cast(id as unsigned)", "un entero sin signo"),
        ("postgresql", "mysql", "stddev(DISTINCT id)", "una desviación o varianza de valores distintos"),
        ("sqlserver", "mysql", "ISNULL(flag, 5)", "una conversión a BIT"),
        ("sqlserver", "mysql", "id & 4 + 1", "una operación de bits"),
        ("sqlserver", "mysql", "~ti", "una operación de bits"),
        ("postgresql", "mysql", "id >> 1", "una operación de bits"),
        ("mysql", "oracle", "sum(b8)", "una columna BIT usada como número"),
        ("mysql", "postgresql", "if(txt, 1, 0)", "un texto usado como condición"),
        ("mysql", "postgresql", "if(match (txt) against ('a'), 1, 0)", "un texto usado como condición"),
        ("postgresql", "sqlserver", "CASE WHEN id = ANY ('{1,2}'::integer[]) THEN 1 END", "una comparación con una matriz"),
        ("postgresql", "oracle", "CASE WHEN txt ~~ ANY (ARRAY['a%'::text]) THEN 1 END", "una comparación con una matriz"),
        ("sqlserver", "postgresql", "CASE WHEN txt LIKE '[0-9]%' THEN 1 END", "un patrón de LIKE"),
        ("sqlserver", "postgresql", "CASE WHEN txt LIKE '%[%]' + txt THEN 1 END", "un patrón de LIKE"),
    ],
)  # fmt: skip
def test_second_review_without_equivalent(source: str, target: str, expression: str, reason: str) -> None:
    view = _view(source, target, f"SELECT {expression} AS r FROM e")
    assert [warning.code for warning in view.warnings] == ["VIEW_NOT_REWRITTEN"], view.query
    assert reason in view.warnings[0].message


def test_fixed_chars_from_a_subquery() -> None:
    query = _view("postgresql", "sqlserver", "SELECT q.c || 'x' AS r FROM (SELECT ch AS c FROM e) q").query
    assert "RTRIM(q.c) + 'x'" in query


_JOINED = "SELECT concat(a.ch, '|') AS r FROM (e a JOIN (SELECT e.id AS id, e.ch AS x FROM e) q ON ((q.id = a.id)))"


@pytest.mark.parametrize(
    ("source", "target", "sql", "expected"),
    [
        # MySQL quita los espacios también en una subconsulta, una CTE, una unión o un JOIN entre paréntesis
        ("mysql", "sqlserver", "SELECT concat(q.x, '|') AS r FROM (SELECT ch AS x FROM e) q", "rtrim(q.x) + '|'"),
        ("mysql", "sqlserver", "WITH q AS (SELECT ch AS x FROM e) SELECT concat(q.x, '|') AS r FROM q", "rtrim(q.x) + '|'"),
        ("mysql", "sqlserver", "SELECT concat(q.x, '|') AS r FROM (SELECT txt AS x FROM e UNION ALL SELECT ch FROM e) q", "rtrim(q.x) + '|'"),
        ("mysql", "sqlserver", _JOINED, "rtrim(a.ch) + '|'"),
        # Una comparación con un texto variable, solo en Oracle
        ("mysql", "oracle", "SELECT id FROM e WHERE ch = txt", "rtrim(e.ch) = e.txt"),
        ("sqlserver", "oracle", "SELECT id FROM e WHERE ch IN (SELECT txt FROM e)", "rtrim(e.ch) in (select"),
        ("mysql", "oracle", "SELECT id FROM e WHERE txt IN (SELECT ch FROM e)", "select rtrim(e.ch) as"),
        ("sqlserver", "oracle", "SELECT id FROM e WHERE COALESCE(ch, '-') = 'abc'", "coalesce(rtrim(e.ch), '-') = 'abc'"),
        ("postgresql", "oracle", "SELECT id FROM e WHERE ch LIKE '_'::text", "e.ch like '_'"),
        ("sqlserver", "postgresql", "SELECT id FROM e WHERE ch LIKE '%c'", "rtrim(e.ch) like '%c'"),
        ("oracle", "mysql", "SELECT ID FROM E WHERE CH LIKE '%c'", "rpad(e.ch, 10, ' ') like '%c'"),
        # Lo que da una subconsulta en los motores que los completan
        ("oracle", "postgresql", "SELECT Q.U || '|' AS R FROM (SELECT UPPER(CH) AS U FROM E) Q", "rpad(q.u, 10, ' ')"),
        ("sqlserver", "postgresql", "SELECT q.c + '|' AS r FROM (SELECT CAST(txt AS CHAR(5)) AS c FROM e) q", "rpad(q.c, 5, ' ') || '|'"),
    ],
)  # fmt: skip
def test_fixed_chars_through_queries(source: str, target: str, sql: str, expected: str) -> None:
    view = _view(source, target, sql)
    assert view.warnings[0].code == "VIEW_REWRITTEN", view.warnings[0].message
    query = view.query
    for quote in ('"', "`", "[", "]"):
        query = query.replace(quote, "")
    assert expected in " ".join(query.split()).lower()


@pytest.mark.parametrize(
    ("source", "target", "expression", "expected"),
    [
        ("mysql", "sqlserver", "concat(upper(ch), '|')", "upper(rtrim(ch)) + '|'"),
        ("mysql", "oracle", "coalesce(ch, '-')", "coalesce(rtrim(ch), '-')"),
        ("postgresql", "sqlserver", "concat(ch, '|')", "concat(ch, '|')"),
        ("postgresql", "mysql", "concat(ch, '|')", "rpad(ch, 10, ' ')"),
        ("mysql", "postgresql", "concat_ws('-', ch, txt)", "concat_ws('-', rtrim(ch), txt)"),
        ("oracle", "postgresql", "UPPER(CH) || '|'", "upper(rpad(ch, 10, ' '))"),
        ("mysql", "sqlserver", "concat(rtrim(ch), '|')", "rtrim(ch) + '|'"),
        ("sqlserver", "postgresql", "NULLIF(ch, 'x') + '|'", "rpad(nullif(ch, 'x'), 10, ' ') || '|'"),
        ("sqlserver", "postgresql", "SUBSTRING(ch, 2, 4) + '|'", "substring(rpad(ch, 10, ' ') from 2 for 4) || '|'"),
        ("sqlserver", "postgresql", "CASE WHEN id > 2 THEN ch ELSE '-' END + '|'", "then rpad(ch, 10, ' ') else '-' end"),
    ],
)  # fmt: skip
def test_fixed_chars_inside_functions(source: str, target: str, expression: str, expected: str) -> None:
    assert expected in _expression(source, target, expression)


@pytest.mark.parametrize(
    ("source", "target", "sql"),
    [
        ("mysql", "oracle", "SELECT ch, max(ch) AS m, count(ch) AS n FROM e WHERE ch = 'abc' AND ch LIKE 'a%' GROUP BY ch ORDER BY ch"),
        ("mysql", "oracle", "SELECT a.id FROM e a JOIN e b ON a.ch = b.ch"),
        ("mysql", "sqlserver", "SELECT id FROM e WHERE ch = txt"),
        ("oracle", "postgresql", "SELECT UPPER(CH) AS R FROM E WHERE UPPER(CH) = 'ABC' AND CH = TXT"),
        ("sqlserver", "postgresql", "SELECT SUBSTRING(ch, 1, 3) AS r FROM e WHERE SUBSTRING(ch, 1, 3) = 'x'"),
    ],
)  # fmt: skip
def test_fixed_chars_untouched_where_spaces_do_not_count(source: str, target: str, sql: str) -> None:
    query = _view(source, target, sql).query.upper()
    assert "RTRIM" not in query and "RPAD" not in query


def test_mixed_fixed_chars_are_not_padded() -> None:
    """``COALESCE(ch, '-')`` da textos de 10 y de 1: desde fuera de la subconsulta no se sabe cuánto rellenar."""
    view = _view("oracle", "postgresql", "SELECT Q.C || '|' AS R FROM (SELECT COALESCE(CH, '-') AS C FROM E) Q")
    assert [warning.code for warning in view.warnings] == ["VIEW_NOT_REWRITTEN"]
    assert "mezcla textos CHAR(n)" in view.warnings[0].message


def test_byte_length_of_a_padded_char_is_not_rewritten() -> None:
    view = _view("postgresql", "oracle", "SELECT octet_length(ch) AS r FROM e")
    assert "la longitud en bytes" in view.warnings[0].message


def test_hierarchy_path_is_not_padded() -> None:
    """La ruta de una jerarquía es ``CAST(… AS CHAR(4000))``: en MySQL no se completa con espacios."""
    sql = "SELECT SYS_CONNECT_BY_PATH(TXT, '/') AS R FROM E START WITH NUL IS NULL CONNECT BY PRIOR ID = NUL"
    assert "RPAD" not in _view("oracle", "mariadb", sql).query


@pytest.mark.parametrize(
    ("type_name", "length", "precision", "expected"),
    [("CHAR", 10, None, "CHAR(10)"), ("bit", None, 8, "bit(8)"), ("BIT", None, None, "BIT"), ("VARCHAR", 10, None, "VARCHAR"), ("char(3)", 3, None, "char(3)")],
)  # fmt: skip
def test_source_type_with_its_length(type_name: str, length: int | None, precision: int | None, expected: str) -> None:
    """El catálogo da ``CHAR`` y su longitud por separado."""
    assert source_column_type(type_name, length, precision) == expected


def test_useless_escape_for_oracle() -> None:
    query = _view("postgresql", "oracle", "SELECT id FROM e WHERE txt LIKE '%![%' ESCAPE '!'").query
    assert query.endswith("LIKE '%[%'")
