"""DDL que el destino rechazaba o que perdía datos sin avisar (10.8.0): nombres de FK, fechas, tipos y vistas.

El mismo DDL se crea en los motores reales en ``tests/integration/test_migrate_ddl_accepted_e2e.py``.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.migrate import MigrationPlan, MigrationPlanner
from util_bbdd.migrate._warning_texts import translate
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable, CanonicalView

from ._gate import plan_without_db
from ._snapshot_source import col, fake_manager, fk, index, pk, table


def _plan(source: str, target: str, *objects: Any, **options: Any) -> MigrationPlan:
    planner = MigrationPlanner(source_engine=source, target_engine=target, **options)
    return planner.plan(fake_manager(source, *objects), "s")


def _column_plan(source: str, target: str, source_type: str, *, options: Any = None, **column: Any) -> MigrationPlan:
    """Plan de la tabla ``T`` con una columna ``C1``."""
    return _view_plan(source, target, source_type, options=options, **column)


def _view_plan(
    source: str,
    target: str,
    source_type: str = "INT",
    query: str | None = None,
    columns: tuple[str, ...] = (),
    options: Any = None,
    **column: Any,
) -> MigrationPlan:
    meta = CanonicalColumn(
        name="C1",
        original_name="C1",
        source_type=source_type,
        target_type="",
        nullable=True,
        default=None,
        comment="",
        ordinal=1,
        **column,
    )
    tables = [CanonicalTable("T", "T", "S", [meta], [], [], [], "", [])]
    views = [CanonicalView("V", "V", "S", query, list(columns), "", [])] if query else []
    planner = MigrationPlanner(source_engine=source, target_engine=target, **(options or {}))
    return plan_without_db(planner, "S", lambda: tables, lambda: views)


# ── nombres de FK ────────────────────────────────────────────────────────────


def _children(*names: str) -> list[Any]:
    children = [
        item
        for name in names
        for item in (table(name), col(name, "p_id", 1, "integer"), fk(name, "fk_p", ("p_id",), "p", ("id",)))
    ]
    return [table("p"), col("p", "id", 1, "integer", nullable=False), pk("p", "id"), *children]


@pytest.mark.parametrize("target", ["mysql", "mariadb", "oracle", "sqlserver"])
def test_repeated_foreign_key_name_is_renamed_with_a_warning(target: str) -> None:
    plan = _plan("postgresql", target, *_children("h1", "h2", "h3"))

    names = [key.name for item in plan.tables for key in item.foreign_keys]
    assert [name.lower() for name in names] == ["fk_p", "h2_fk_p", "h3_fk_p"]
    ddl = "\n".join(plan.emit_statements()).lower()
    assert all(ddl.count(f"constraint {quote}") == 1 for quote in _quoted(target, names))
    renamed = [w for w in plan.warnings if w.code == "FK_RENAMED"]
    assert [(w.table.lower(), w.severity) for w in renamed] == [("h2", "WARNING"), ("h3", "WARNING")]


def _quoted(target: str, names: list[str]) -> list[str]:
    left, right = {"oracle": '""', "sqlserver": "[]"}.get(target, "``")
    return [f"{left}{name.lower()}{right}" for name in names]


def test_postgresql_keeps_the_repeated_name() -> None:
    plan = _plan("mysql", "postgresql", *_children("h1", "h2"))
    assert [key.name for item in plan.tables for key in item.foreign_keys] == ["fk_p", "fk_p"]
    assert not [w for w in plan.warnings if w.code == "FK_RENAMED"]


def test_new_name_does_not_collide_with_another_constraint() -> None:
    objects = _children("h1", "h2")
    objects += [table("h2_fk_p"), col("h2_fk_p", "p_id", 1, "integer"), index("h2", "h2_fk_p_2", "p_id")]
    plan = _plan("postgresql", "sqlserver", *objects)
    names = {item.name: [key.name for key in item.foreign_keys] for item in plan.tables}
    assert names["h1"] == ["fk_p"]
    assert names["h2"] == ["h2_fk_p_2"]  # ``h2_fk_p`` es una tabla


def test_names_that_differ_only_in_case_are_the_same_name() -> None:
    objects = _children("h1")
    objects += [table("h2"), col("h2", "p_id", 1, "integer"), fk("h2", "FK_P", ("p_id",), "p", ("id",))]
    plan = _plan("postgresql", "mysql", *objects)
    assert [key.name for item in plan.tables for key in item.foreign_keys] == ["fk_p", "h2_FK_P"]


def test_new_warnings_have_an_english_text() -> None:
    plans = [
        _plan("postgresql", "mysql", *_children("h1", "h2")),
        _column_plan("mysql", "oracle", "DECIMAL", precision=65, scale=30),
        _column_plan("postgresql", "oracle", "NUMERIC", precision=50, scale=10),
    ]
    spanish = [
        w.message for plan in plans for w in plan.warnings if "renombrada" in w.message or "ajustado" in w.message
    ]
    english = [translate(message, "en") for message in spanish]
    assert [text.split(": ")[-1] for text in english] == [
        "on the target the name is unique in the schema and another object already uses it",
        "decimals that do not fit are rounded",
        "values with more digits are rejected",
    ]


# ── fecha actual en columnas de solo fecha ───────────────────────────────────


@pytest.mark.parametrize(
    ("target", "default", "expected"),
    [
        ("oracle", "now()", "DEFAULT TRUNC(SYSDATE)"),
        ("oracle", "CURRENT_TIMESTAMP(3)", "DEFAULT TRUNC(SYSTIMESTAMP)"),
        ("mysql", "now()", "DEFAULT (CURRENT_DATE)"),
        ("mariadb", "now()", "DEFAULT CURRENT_TIMESTAMP"),
    ],
)
def test_current_time_default_of_a_date_column(target: str, default: str, expected: str) -> None:
    plan = _plan("postgresql", target, table("t"), col("t", "alta", 1, "date", default=default))
    lines = [line for statement in plan.emit_statements() for line in statement.splitlines()]
    assert next(line for line in lines if "DEFAULT" in line).endswith(expected)


@pytest.mark.parametrize(
    ("target", "expected"), [("oracle", "DEFAULT SYSDATE"), ("mysql", "DEFAULT CURRENT_TIMESTAMP(6)")]
)
def test_current_time_default_of_a_timestamp_keeps_the_time(target: str, expected: str) -> None:
    objects = [table("t"), col("t", "alta", 1, "timestamp without time zone", default="now()")]
    lines = [line for s in _plan("postgresql", target, *objects).emit_statements() for line in s.splitlines()]
    line = next(line for line in lines if "DEFAULT" in line)
    assert expected in line and "TRUNC" not in line and "CURRENT_DATE" not in line


# ── decimales por encima del máximo ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("source", "target", "source_type", "precision", "scale", "expected"),
    [
        ("mysql", "oracle", "DECIMAL", 65, 30, "NUMBER(38,3)"),
        ("mysql", "sqlserver", "DECIMAL", 65, 30, "DECIMAL(38,3)"),
        ("postgresql", "oracle", "NUMERIC", 50, 10, "NUMBER(38,0)"),
        ("postgresql", "mysql", "NUMERIC", 100, 50, "DECIMAL(65,15)"),
        ("postgresql", "mariadb", "NUMERIC", 60, 45, "DECIMAL(53,38)"),
        ("postgresql", "mysql", "NUMERIC", 60, 45, "DECIMAL(45,30)"),
        ("oracle", "mysql", "NUMBER", 38, 35, "DECIMAL(33,30)"),
    ],
)
def test_decimal_over_the_maximum_keeps_the_integer_digits_and_warns(
    source: str, target: str, source_type: str, precision: int, scale: int, expected: str
) -> None:
    plan = _column_plan(source, target, source_type, precision=precision, scale=scale)
    assert plan.tables[0].columns[0].target_type == expected
    [warning] = [w for w in plan.warnings if w.code != "TYPE_CHOICE_AVAILABLE"]
    assert (warning.severity, warning.category, warning.target_type) == ("WARNING", "TYPE", expected)
    assert f"ajustado a {expected}" in warning.message


@pytest.mark.parametrize(
    ("target", "precision", "scale", "expected"),
    [
        ("sqlserver", 5, 10, "NUMERIC(10,10)"),
        ("mysql", 5, 10, "DECIMAL(10,10)"),
        ("postgresql", 5, 10, "NUMERIC(10,10)"),
        ("sqlserver", 4, -2, "INT"),
        ("mysql", 4, -2, "INT(11)"),
        ("postgresql", 4, -2, "INTEGER"),
        ("sqlserver", 38, -10, "NUMERIC(38,0)"),
        ("mysql", 38, -10, "DECIMAL(48,0)"),
        ("sqlserver", 10, 2, "NUMERIC(10,2)"),
    ],
)
def test_oracle_scale_outside_the_precision_keeps_every_value(
    target: str, precision: int, scale: int, expected: str
) -> None:
    plan = _column_plan("oracle", target, "NUMBER", precision=precision, scale=scale)
    assert plan.tables[0].columns[0].target_type == expected


def test_oracle_number_beyond_the_maximum_warns_even_without_decimals() -> None:
    plan = _column_plan("oracle", "sqlserver", "NUMBER", precision=38, scale=-10)
    assert [w.severity for w in plan.warnings if "supera los decimales" in w.message] == ["WARNING"]


# ── BIT VARYING sin longitud ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("target", "expected"),
    [("mysql", "LONGTEXT"), ("mariadb", "LONGTEXT"), ("oracle", "CLOB"), ("sqlserver", "VARCHAR(MAX)")],
)
def test_unlimited_bit_varying_is_unlimited_text(target: str, expected: str) -> None:
    plan = _column_plan("postgresql", target, "BIT VARYING")
    assert plan.tables[0].columns[0].target_type == expected
    limited = _column_plan("postgresql", target, "BIT VARYING", char_length=12)
    assert "12" in limited.tables[0].columns[0].target_type


# ── alternativas que solo se distinguen por sus parámetros ───────────────────


@pytest.mark.parametrize("chosen", ["NUMBER(3,0)", "number( 3 , 0 )", "NUMBER(1,0)"])
def test_type_override_keeps_its_parameters(chosen: str) -> None:
    options = {"type_overrides": {"TINYINT(1)": chosen}}
    plan = _column_plan("mysql", "oracle", "TINYINT", options=options, precision=3, display_width=1)
    assert plan.tables[0].columns[0].target_type == "".join(chosen.upper().split())


# ── vistas ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("target", ["postgresql", "mysql", "mariadb", "sqlserver"])
def test_view_header_names_become_aliases(target: str) -> None:
    query = _view_plan("oracle", target, "NUMBER", "SELECT C1 FROM T", ("CODIGO",), precision=9).views[0].query
    assert " AS " in query and "CODIGO" in query.upper()


def test_view_whose_query_already_gives_the_names_is_unchanged() -> None:
    def query(*columns: str) -> str:
        sql = "SELECT C1 AS A, C1 AS B FROM T ORDER BY A"
        return _view_plan("oracle", "postgresql", "NUMBER", sql, columns, precision=9).views[0].query

    assert query("A", "B") == query() == query("a", "b")


def test_header_names_reach_the_order_by_and_the_first_branch_of_a_union() -> None:
    ordered = "SELECT C1 + 1 AS X FROM T ORDER BY X"
    query = _view_plan("oracle", "postgresql", "NUMBER", ordered, ("TOTAL",), precision=9).views[0].query
    assert query.upper().count("TOTAL") == 2 and " X" not in query.upper()

    union = "(SELECT C1 FROM T) UNION ALL SELECT C1 FROM T"
    query = _view_plan("oracle", "postgresql", "NUMBER", union, ("TOTAL",), precision=9).views[0].query
    assert query.upper().count("TOTAL") == 1
    assert query.upper().index("TOTAL") < query.upper().index("UNION")


@pytest.mark.parametrize(
    ("source", "target", "sql", "expected"),
    [
        ("sqlserver", "oracle", "SELECT C1 AS [Order] FROM T", '"ORDER"'),
        ("sqlserver", "postgresql", "SELECT C1 AS [User] FROM T", '"user"'),
        ("postgresql", "mysql", 'SELECT C1 AS "rank" FROM T', "`rank`"),
        ("postgresql", "mariadb", 'SELECT C1 AS "rows" FROM T', "`rows`"),
        ("postgresql", "sqlserver", 'SELECT C1 AS "user" FROM T', "[user]"),
    ],
)
def test_reserved_word_as_a_column_name_keeps_its_quotes(source: str, target: str, sql: str, expected: str) -> None:
    assert f"AS {expected}" in _view_plan(source, target, "INT", sql).views[0].query


def test_reserved_word_is_quoted_wherever_it_is_used() -> None:
    sql = 'WITH "rows" AS (SELECT C1 AS "rank" FROM T) SELECT r."rank" FROM "rows" r ORDER BY "rank"'
    query = _view_plan("postgresql", "mysql", "INT", sql).views[0].query
    assert query.lower().count("`rank`") == query.lower().count("rank")
    assert query.lower().count("`rows`") == query.lower().count("rows") >= 2


def test_function_without_parentheses_is_not_quoted() -> None:
    query = _view_plan("oracle", "postgresql", "NUMBER", "SELECT USER AS QUIEN FROM T", precision=9).views[0].query
    assert '"user"' not in query.lower()


# ── coste de los avisos ──────────────────────────────────────────────────────


def test_emitted_warnings_are_added_once() -> None:
    plan = _plan("mysql", "postgresql", table("t"), col("t", "c", 1, "varchar(9)", default="otra_cosa(1)"))
    plan.emit_statements()
    first = list(plan.warnings)
    plan.emit_statements()
    assert first and plan.warnings == first


# ── revisión: ORDER BY con expresiones, palabras reservadas, CTE, MariaDB → MySQL y claves ────────────────────


@pytest.mark.parametrize("target", ["postgresql", "sqlserver", "mysql"])
def test_order_by_with_an_expression_uses_the_column_and_not_the_new_name(target: str) -> None:
    query = "SELECT C1 FROM T ORDER BY UPPER(C1) FETCH FIRST 5 ROWS ONLY"
    sql = _view_plan("oracle", target, "VARCHAR2(10)", query, ("X",)).views[0].query or ""
    order = sql[sql.index("ORDER BY") :]
    assert "C1" in order and "UPPER(X" not in order and 'UPPER("X' not in order, sql


def test_order_by_an_expression_of_sql_server_is_about_the_column_and_not_the_alias() -> None:
    query = "SELECT TOP 5 -C1 AS C1 FROM T ORDER BY 1 + C1"
    sql = _view_plan("sqlserver", "postgresql", "int", query, ("X",)).views[0].query
    assert "-" not in sql[sql.index("ORDER BY") :] and "C1" in sql[sql.index("ORDER BY") :], sql


def test_order_by_the_plain_column_uses_the_new_name() -> None:
    sql = _view_plan("oracle", "postgresql", "INT", "SELECT C1 FROM T ORDER BY C1", ("X",)).views[0].query or ""
    assert sql.rstrip().endswith(('ORDER BY "X"', "ORDER BY X")), sql


@pytest.mark.parametrize("name", ["Column", "Row", "File", "Session"])
def test_oracle_words_missing_from_sqlalchemy_are_quoted(name: str) -> None:
    sql = _view_plan("sqlserver", "oracle", "int", f"SELECT C1 AS [{name}] FROM T").views[0].query or ""
    assert f'AS "{name.upper()}"' in sql, sql


@pytest.mark.parametrize(("target", "quoted"), [("sqlserver", "[user]"), ("oracle", '"USER"')])
def test_cte_with_a_reserved_name_is_quoted_in_both_places(target: str, quoted: str) -> None:
    sql = _view_plan("mysql", target, "int", "WITH `user` AS (SELECT C1 FROM T) SELECT C1 FROM `user`").views[0]
    assert f"WITH {quoted}" in (sql.query or "") and f"FROM {quoted}" in (sql.query or ""), sql.query


@pytest.mark.parametrize(
    ("source_type", "expected"),
    [
        ("decimal(50,38)", "decimal(42,30)"),
        ("decimal(38,35) unsigned", "decimal(33,30) unsigned"),
        ("decimal(65,30)", "decimal(65,30)"),
    ],
)
def test_mariadb_decimals_over_the_mysql_maximum(source_type: str, expected: str) -> None:
    plan = _column_plan("mariadb", "mysql", source_type)
    assert plan.tables[0].columns[0].target_type.lower() == expected
    assert bool([w for w in plan.warnings if w.category == "TYPE"]) == (source_type != expected)
    back = _column_plan("mysql", "mariadb", source_type)
    assert back.tables[0].columns[0].target_type == source_type


def test_foreign_key_named_like_the_primary_key_that_the_table_does_not_have() -> None:
    objects = [table("p"), col("p", "id", 1, "integer", nullable=False), pk("p", "id"), table("h1")]
    plan = _plan("postgresql", "oracle", *objects, col("h1", "p_id", 1, "integer"),
                 fk("h1", "pk_h1", ("p_id",), "p", ("id",)))  # fmt: skip
    assert not [w for w in plan.warnings if w.code == "FK_RENAMED"]


def test_key_that_undo_could_not_restore_has_an_english_text() -> None:
    text = "se quitó de la tabla h1 y no se ha podido reponer: sin permiso"
    assert translate(text, "en").startswith("it was removed from table h1")
