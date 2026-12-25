"""Lo que el plan traduce o avisa en lugar de perderlo en silencio (9.7.0): plan completo desde un catálogo simulado.

Contra motores reales: ``tests/integration/test_migrate_losses_e2e.py``.
"""

from __future__ import annotations

import dataclasses

from typing import Any

import pytest

from util_bbdd.metadata.model import UNKNOWN_EXPRESSION, CheckMeta, IdentityMeta, IndexMeta
from util_bbdd.migrate import MigrationPlan, MigrationPlanner
from util_bbdd.migrate.emitters._default_functions import function_default

from ._snapshot_source import FakeSource, col, fk, pk, table, view

pytestmark = pytest.mark.unit
ENGINES = ("postgresql", "sqlserver", "mariadb", "mysql", "oracle")


def _plan(source: str, target: str, *objects: Any, **options: Any) -> MigrationPlan:
    return MigrationPlanner(source_engine=source, target_engine=target, **options).plan(
        FakeSource(source, [table("t"), *objects]), "s"
    )


def _warnings(plan: MigrationPlan) -> dict[str, tuple[str, ...]]:
    return {w.code: w.proposals for w in plan.warnings if w.code}


def _index(plan: MigrationPlan) -> str:
    return next(s for s in plan.emit_statements() if "INDEX" in s)


ID = (col("t", "id", 1, "integer", nullable=False), pk("t", "id"))


# ── índices ──────────────────────────────────────────────────────────────────


def _partial(unique: bool, predicate: str = "(n > 0)") -> tuple[Any, ...]:
    return (*ID, col("t", "n", 2, "integer"), IndexMeta("t", "ix", ("n",), unique, False, "btree", predicate))


def test_partial_index_is_translated_to_sqlserver() -> None:
    pytest.importorskip("sqlglot")
    plan = _plan("postgresql", "sqlserver", *_partial(True))
    assert _index(plan) == "CREATE UNIQUE INDEX [ix] ON [t] ([n]) WHERE [n] > 0"
    (warning,) = (w for w in plan.warnings if w.code == "INDEX_PREDICATE_TRANSLATED")
    assert warning.severity == "INFO"


@pytest.mark.parametrize("target", ["mariadb", "oracle"])
def test_unique_partial_index_without_equivalent_is_commented_out(target: str) -> None:
    """M-D1: sin la condición rechazaría filas válidas; ``execute`` no envía una sentencia que solo es comentario."""
    plan = _plan("postgresql", target, *_partial(True))
    lines = _index(plan).splitlines()
    assert all(line.startswith("--") for line in lines)
    assert "CREATE UNIQUE INDEX" in lines[-1]
    assert "INDEX_PREDICATE_LOST" in _warnings(plan)


def test_non_unique_partial_index_is_created_whole() -> None:
    plan = _plan("postgresql", "mariadb", *_partial(False))
    assert _index(plan) == "CREATE INDEX `ix` ON `t` (`n`)"
    assert "INDEX_PREDICATE_LOST" in _warnings(plan)


def test_commented_out_index_cannot_break_the_comment() -> None:
    """La condición del origen no puede salir de la línea de comentario."""
    plan = _plan("postgresql", "mariadb", *_partial(True, "(n > 0)\nDROP TABLE t"))
    assert all(line.startswith("--") for line in _index(plan).splitlines())


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("sqlserver", "CREATE INDEX [ix] ON [t] ([n] DESC, [m]) INCLUDE ([id])"),
        ("mariadb", "CREATE INDEX `ix` ON `t` (`n` DESC, `m`)"),
        ("oracle", 'CREATE INDEX "IX" ON "T" ("N" DESC, "M")'),
    ],
)
def test_order_and_include(target: str, expected: str) -> None:
    index = IndexMeta("t", "ix", ("n", "m"), False, include=("id",), descending=(True, False))
    plan = _plan("postgresql", target, *ID, col("t", "n", 2, "integer"), col("t", "m", 3, "integer"), index)
    assert _index(plan) == expected
    assert ("INDEX_INCLUDE_LOST" in _warnings(plan)) is (target != "sqlserver")


def test_index_method_and_prefix_are_warned() -> None:
    columns = (*ID, col("t", "c", 2, "varchar(50)", length=50))
    plan = _plan(
        "mariadb",
        "postgresql",
        *columns,
        IndexMeta("t", "ft", ("c",), False, method="FULLTEXT"),
        IndexMeta("t", "px", ("c",), False, method="BTREE", prefix_lengths=(10,)),
    )
    warnings = _warnings(plan)
    assert warnings["INDEX_METHOD_LOST"] == ("ft (FULLTEXT)",)
    assert warnings["INDEX_PREFIX_LOST"] == ("px (c(10))",)


# ── claves sobre texto largo ─────────────────────────────────────────────────


def test_long_text_key_is_warned_and_a_type_with_length_solves_it() -> None:
    objects = (*ID, col("t", "c", 2, "text"), IndexMeta("t", "ix", ("c",), True, method="btree"))
    plan = _plan("postgresql", "sqlserver", *objects)
    assert _warnings(plan)["TEXT_KEY_UNSUPPORTED"] == ("índice ix (c NVARCHAR(MAX))",)
    chosen = _plan("postgresql", "sqlserver", *objects, column_overrides={"t.c": "NVARCHAR(450)"})
    assert "TEXT_KEY_UNSUPPORTED" not in _warnings(chosen)
    mysql = _plan("postgresql", "mysql", *objects, column_overrides={"t.c": "VARCHAR(255)"})
    assert "TEXT_KEY_UNSUPPORTED" not in _warnings(mysql)


def test_mariadb_only_rejects_long_text_in_the_primary_key() -> None:
    index = IndexMeta("t", "ix", ("c",), True, method="btree")
    columns = (col("t", "c", 1, "text", nullable=False), col("t", "d", 2, "text"))
    assert "TEXT_KEY_UNSUPPORTED" not in _warnings(_plan("postgresql", "mariadb", *columns, index))
    assert _warnings(_plan("postgresql", "mariadb", *columns, pk("t", "c")))["TEXT_KEY_UNSUPPORTED"] == (
        "clave primaria (c LONGTEXT)",
    )
    assert "TEXT_KEY_UNSUPPORTED" in _warnings(_plan("postgresql", "mysql", *columns, index))


# ── columnas ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("sqlserver", "IDENTITY(1000,5)"),
        ("oracle", "START WITH 1000"),
        ("mariadb", "AUTO_INCREMENT=1000"),
    ],
)
def test_identity_start_and_increment(target: str, expected: str) -> None:
    identity = IdentityMeta("t", "id", "identity", "t_id_seq", "s", start=1000, increment=5)
    plan = _plan(
        "postgresql",
        target,
        col("t", "id", 1, "integer", nullable=False, identity="by default"),
        pk("t", "id"),
        identity,
    )
    assert expected in plan.emit_ddl()
    assert ("IDENTITY_SEED_LOST" in _warnings(plan)) is (target == "mariadb")


@pytest.mark.parametrize(
    ("start", "increment", "options"),
    [(0, 1, "START WITH 0 INCREMENT BY 1 MINVALUE 0"), (10, -1, "START WITH 10 INCREMENT BY -1 MAXVALUE 10")],
)
def test_identity_outside_the_default_limits(start: int, increment: int, options: str) -> None:
    identity = IdentityMeta("t", "id", "identity", start=start, increment=increment)
    column = col("t", "id", 1, "int", nullable=False, identity="always")
    plan = _plan("sqlserver", "postgresql", column, pk("t", "id"), identity)
    assert f"GENERATED BY DEFAULT AS IDENTITY ({options})" in plan.emit_ddl()


def test_default_identity_keeps_the_previous_ddl() -> None:
    identity = IdentityMeta("t", "id", "identity", start=1, increment=1)
    column = col("t", "id", 1, "int", nullable=False, identity="always")
    assert '"id" SERIAL' in _plan("sqlserver", "postgresql", column, pk("t", "id"), identity).emit_ddl()


def test_simple_check_and_generated_column_are_translated() -> None:
    pytest.importorskip("sqlglot")
    plan = _plan(
        "postgresql",
        "sqlserver",
        *ID,
        col("t", "n", 2, "numeric(10,2)", "numeric", precision=10, scale=2),
        col("t", "total", 3, "numeric(12,2)", "numeric", precision=12, scale=2, generated="(n * (2)::numeric)"),
        CheckMeta("t", "ck", "CHECK ((n > (0)::numeric))"),
        CheckMeta("t", "ck_fn", "CHECK ((length('a') > 0))"),
    )
    ddl = plan.emit_ddl()
    assert "[total] AS CAST(([n] * 2) AS NUMERIC(12,2)) PERSISTED" in ddl
    assert "CONSTRAINT [ck] CHECK ([n] > 0)" in ddl
    assert "length" not in ddl
    warnings = _warnings(plan)
    assert len(warnings["CHECK_SKIPPED"]) == 1
    assert "GENERATED_COLUMN_FLATTENED" not in warnings


def test_generated_column_over_another_or_in_a_key_is_flattened() -> None:
    plan = _plan(
        "postgresql",
        "sqlserver",
        *ID,
        col("t", "a", 2, "integer"),
        col("t", "b", 3, "integer", generated="(a + 1)"),
        col("t", "c", 4, "integer", generated="(b + 1)"),
        fk("t", "fk_b", ("b",), "t", ("id",)),
    )
    assert _warnings(plan)["GENERATED_COLUMN_FLATTENED"] == ("b = (a + 1)", "c = (b + 1)")


def test_repeated_check_name_is_left_to_the_engine() -> None:
    pytest.importorskip("sqlglot")
    objects = [table("t2"), col("t2", "n", 1, "integer"), col("t", "n", 2, "integer")]
    checks = [CheckMeta("t", "ck", "CHECK ((n > 0))"), CheckMeta("t2", "ck", "CHECK ((n > 0))")]
    ddl = _plan("postgresql", "sqlserver", *ID, *objects, *checks).emit_ddl()
    assert ddl.count("CONSTRAINT [ck]") == 1
    assert ddl.count("CHECK ([n] > 0)") == 2


def test_mariadb_json_check_is_not_a_user_rule() -> None:
    check = CheckMeta("t", "j", "json_valid(`j`)")
    assert "CHECK_SKIPPED" not in _warnings(_plan("mariadb", "postgresql", *ID, col("t", "j", 2, "longtext"), check))


def test_on_update_survives_only_within_the_mysql_family() -> None:
    column = col("t", "ts", 2, "datetime(3)", "datetime", default="CURRENT_TIMESTAMP(3)")
    column = dataclasses.replace(column, on_update="CURRENT_TIMESTAMP(3)")
    assert "ON UPDATE CURRENT_TIMESTAMP(3)" in _plan("mysql", "mariadb", *ID, column).emit_ddl()
    assert "ON_UPDATE_LOST" in _warnings(_plan("mysql", "postgresql", *ID, column))


def test_time_and_collation_warnings() -> None:
    columns = (col("t", "h", 2, "time"), col("t", "c", 3, "varchar(5)", length=5, collation="utf8mb4_bin"))
    warnings = _warnings(_plan("mysql", "postgresql", *ID, *columns))
    assert warnings["TIME_RANGE_REDUCED"] == ("h",)
    assert warnings["COLLATION_LOST"] == ("c (utf8mb4_bin)",)
    assert "TIME_RANGE_REDUCED" not in _warnings(_plan("mysql", "mariadb", *ID, *columns))


# ── DEFAULT ──────────────────────────────────────────────────────────────────


def test_unknown_default_is_omitted_with_a_warning() -> None:
    """M-D2: antes se guardaba el texto de la expresión."""
    column = col(
        "t", "c", 2, "character varying(40)", "character varying", length=40, nullable=False, default="md5('a')"
    )
    plan = _plan("postgresql", "sqlserver", *ID, column)
    assert "DEFAULT" not in plan.emit_ddl()
    (skipped,) = _warnings(plan)["DEFAULT_EXPRESSION_SKIPPED"]
    assert "md5('a')" in skipped
    assert "NOT NULL" in skipped


@pytest.mark.parametrize("target", [t for t in ENGINES if t != "postgresql"])
def test_uuid_default_uses_the_target_function(target: str) -> None:
    plan = _plan("postgresql", target, *ID, col("t", "u", 2, "uuid", default="gen_random_uuid()"))
    ddl = plan.emit_ddl()
    assert {"sqlserver": "NEWID()", "oracle": "SYS_GUID()"}.get(target, "(UUID())") in ddl
    assert "DEFAULT_EXPRESSION_SKIPPED" not in _warnings(plan)


@pytest.mark.parametrize(
    ("engine", "value", "target_type", "expected"),
    [
        ("postgresql", "UUID()", "UUID", "gen_random_uuid()"),
        ("postgresql", "UUID()", "VARCHAR(36)", "gen_random_uuid()::text"),
        ("sqlserver", "UUID()", "BINARY(16)", "CONVERT(BINARY(16), NEWID())"),
        ("mariadb", "UUID()", "VARCHAR(10)", None),  # no cabe
        ("oracle", "UUID()", "RAW(16)", "SYS_GUID()"),
        ("postgresql", "UTC_TIMESTAMP()", "TIMESTAMP WITH TIME ZONE", "CURRENT_TIMESTAMP"),
        ("postgresql", "UTC_TIMESTAMP()", "TIMESTAMP(6)", "(CURRENT_TIMESTAMP AT TIME ZONE 'UTC')"),
        ("mariadb", "UTC_TIMESTAMP()", "DATETIME(6)", "(UTC_TIMESTAMP(6))"),
        ("mariadb", "UTC_TIMESTAMP()", "TIMESTAMP", "CURRENT_TIMESTAMP"),
        ("sqlserver", "UTC_TIMESTAMP()", "DATETIME2(6)", "SYSUTCDATETIME()"),
        ("oracle", "UTC_TIMESTAMP()", "TIMESTAMP(6)", "SYS_EXTRACT_UTC(SYSTIMESTAMP)"),
        ("oracle", "'x'", "VARCHAR2(5 CHAR)", None),
    ],
)
def test_function_default(engine: str, value: str, target_type: str, expected: str | None) -> None:
    assert function_default(engine, value, target_type) == expected


def test_non_ascii_default_is_national_in_sqlserver() -> None:
    columns = [
        col("t", name, i, "character varying(20)", "character varying", length=20, default=default)
        for i, (name, default) in enumerate(
            [("a", "'Ωμ 漢字'::character varying"), ("b", "'abc'::character varying")], 2
        )
    ]
    ddl = _plan("postgresql", "sqlserver", *ID, *columns).emit_ddl()
    assert "DEFAULT N'Ωμ 漢字'" in ddl
    assert "DEFAULT 'abc'" in ddl


def test_mysql_writes_the_default_of_long_text_as_an_expression() -> None:
    column = col("t", "c", 2, "text", default="'x'::text")
    assert "LONGTEXT DEFAULT ('x')" in _plan("postgresql", "mysql", *ID, column).emit_ddl()
    assert "LONGTEXT DEFAULT 'x'" in _plan("postgresql", "mariadb", *ID, column).emit_ddl()


# ── plan guardado y validación ───────────────────────────────────────────────


def test_plan_round_trip_and_previous_format() -> None:
    """Los campos nuevos viajan en el plan, y un plan guardado sin ellos (9.4.0) se sigue leyendo."""
    simple = (*ID, col("t", "n", 2, "integer"), IndexMeta("t", "ix", ("n",), False))
    data = _plan("postgresql", "sqlserver", *simple).to_dict()
    for old in data["tables"]:
        del old["checks"]
        for column in old["columns"]:
            for key in (
                "identity_start",
                "identity_increment",
                "generated",
                "target_generated",
                "on_update",
                "collation",
            ):
                del column[key]
        for index in old["indexes"]:
            for key in ("include", "descending", "predicate", "method", "prefix_lengths", "skipped"):
                del index[key]
    assert MigrationPlan.from_dict(data).statements_sha256() == data["statements_sha256"]

    full = _plan(
        "postgresql", "sqlserver", *_partial(True), CheckMeta("t", "ck", "CHECK ((n > 0))"),
        IdentityMeta("t", "id", "identity", start=5, increment=1),
    )  # fmt: skip
    assert MigrationPlan.from_dict(full.to_dict()).emit_ddl() == full.emit_ddl()


@pytest.mark.parametrize("target", ["mysql", "oracle"])
def test_check_target_with_rules_is_partial(target: str) -> None:
    objects = (*ID, col("t", "c", 2, "text"), IndexMeta("t", "ix", ("c",), False))
    plan = _plan("postgresql", target, *objects)
    check = plan.check_target(FakeSource(target), validate_objects=True)
    assert (check.objects_method, check.partial, check.ok) == ("rules", True, False)
    assert len(check.objects) == 1
    assert plan.check_target(FakeSource(target)).ok


# ── vistas ───────────────────────────────────────────────────────────────────


def test_filtered_plan_rewrites_only_its_views_with_the_same_sql() -> None:
    """M-1: con filtro no se reescriben las vistas que quedan fuera, y las del plan salen igual que sin él."""
    pytest.importorskip("sqlglot")
    from util_bbdd.metadata.table_filter import TableFilter

    objects = (
        *ID,
        view("v1", "SELECT t.id FROM t"),
        view("v2", "SELECT v1.id::text AS x FROM v1"),
        view("v3", "SELECT v2.x FROM v2"),
    )
    whole = {v.name: v.query for v in _plan("postgresql", "mariadb", *objects).views}
    planner = MigrationPlanner(source_engine="postgresql", target_engine="mariadb")
    source = FakeSource("postgresql", [table("t"), *objects])
    chosen = planner.plan(source, "s", table_filter=TableFilter(include=("t", "v1", "v2")))
    assert {v.name: v.query for v in chosen.views} == {name: whole[name] for name in ("v1", "v2")}


def test_views_are_ordered_by_dependency_whatever_their_name() -> None:
    objects = (
        *ID,
        view("a view", 'SELECT * FROM "z$1"'),
        view("b", 'SELECT * FROM "a view"'),
        view("z$1", "SELECT id FROM t"),
    )
    plan = _plan("postgresql", "mariadb", *objects, view_strategy="passthrough")
    ddl = plan.emit_ddl()
    assert ddl.index("VIEW `z$1`") < ddl.index("VIEW `a view`") < ddl.index("VIEW `b`")


@pytest.mark.parametrize("target", ["postgresql", "mariadb", "mysql", "oracle"])
def test_expressions_the_catalog_could_not_read_are_warned_and_never_emitted(target: str) -> None:
    """META-1: SQL Server sin ``VIEW DEFINITION``. Hay DEFAULT, calculada, CHECK y filtro, pero no se sabe cuáles."""
    unknown = UNKNOWN_EXPRESSION
    plan = _plan(
        "sqlserver",
        target,
        col("t", "id", 1, "int", nullable=False),
        pk("t", "id"),
        col("t", "price", 2, "int", nullable=False, default=unknown),
        col("t", "total", 3, "int", generated=unknown),
        CheckMeta("t", "ck", unknown),
        IndexMeta("t", "ix", ("price",), False, False, "NONCLUSTERED", unknown),
        IndexMeta("t", "ux", ("price",), True, False, "NONCLUSTERED", unknown),
    )

    executable = [line for line in plan.emit_ddl().splitlines() if not line.lstrip().startswith("--")]
    assert unknown not in "\n".join(executable)
    assert not any("UNIQUE INDEX" in line for line in executable)  # sin su condición rechazaría filas válidas
    assert {
        "CHECK_SKIPPED",
        "DEFAULT_EXPRESSION_SKIPPED",
        "GENERATED_COLUMN_FLATTENED",
        "INDEX_PREDICATE_LOST",
    } <= set(_warnings(plan))
