"""Claves foráneas a tablas que el plan no crea: comprobación, omisión, causa y cancelación (10.0.0, L2 a L5 y L7)."""

from __future__ import annotations

import json

from typing import Any
from unittest.mock import MagicMock

import pytest

from util_bbdd.audit import MemoryAuditSink
from util_bbdd.exceptions import MigrationStatementError, OperationCancelledError
from util_bbdd.metadata.model import ColumnMeta, DatabaseMeta, Kind, SchemaSnapshot, TableMeta
from util_bbdd.migrate import MigrationPlan, MigrationPlanner
from util_bbdd.migrate._references import same_collation, type_class
from util_bbdd.progress import CancellationToken

from ._snapshot_source import FakeSource, col, fake_manager, fk, index, pk, table

EXTERNAL = "CORE_APLICACION"


def _source_objects(*, text_key: bool = False) -> list[Any]:
    kind = ("VARCHAR2(30)", "VARCHAR2") if text_key else ("NUMBER(9)", "NUMBER")
    size: dict[str, Any] = {"length": 30} if text_key else {"precision": 9, "scale": 0}
    objects: list[Any] = []
    for name in ("SURVEY", "PUBLI"):
        objects += [
            table(name),
            col(name, "ID", 1, "NUMBER(9)", "NUMBER", nullable=False, precision=9, scale=0),
            col(name, "APP_ID", 2, *kind, **size),
            pk(name, "ID"),
            fk(name, f"{name}_CORE_FK", ("APP_ID",), EXTERNAL, ("ID",), ref_schema="CORE"),
        ]
    return [*objects, index("SURVEY", "SURVEY_IX", "APP_ID")]


def _plan(target: str = "mariadb", *, text_key: bool = False, **options: Any) -> MigrationPlan:
    manager = fake_manager("oracle", *_source_objects(text_key=text_key))
    return MigrationPlanner(source_engine="oracle", target_engine=target, **options).plan(manager, "S")


class Target(FakeSource):
    """Destino en memoria con respuestas para las preguntas sueltas al servidor (``executor``)."""

    def __init__(self, engine: str, *objects: Any, answers: dict[str, list[tuple[Any, ...]]] | None = None) -> None:
        super().__init__(engine)
        self.charset: str | None = None
        self.collation = "utf8mb4_bin"
        self.by_schema: dict[str, list[Any]] = {"": list(objects)}
        self.asked: list[str] = []
        self.answers = answers or {}
        self.executor = self

    def fetch_all(self, sql: str, params: Any) -> list[tuple[Any, ...]]:
        self.asked.append(sql)
        return next((rows for key, rows in self.answers.items() if key in sql), [])

    def snapshot(self, schema: str | None = None, *, kinds: Any = (), tables: Any = None) -> SchemaSnapshot:
        self.reads.append(frozenset(kinds))
        objects = self.by_schema.get(schema or "", [])
        data: dict[Kind, tuple[Any, ...]] = {
            Kind.TABLES: tuple(o for o in objects if isinstance(o, TableMeta)),
            Kind.VIEWS: (),
            Kind.COLUMNS: tuple(o for o in objects if isinstance(o, ColumnMeta) and (not tables or o.table in tables)),
            Kind.DATABASE: (DatabaseMeta("1", self.charset, self.collation),),
        }
        return SchemaSnapshot(self.engine, schema or "", {kind: data[kind] for kind in kinds})


def _reasons(plan: MigrationPlan, target: Target) -> list[str]:
    return [m.reason for m in plan.check_target(target).missing_references]


# ─── L2: schema de la tabla referenciada ─────────────────────────────────────


def test_the_plan_keeps_the_schema_of_the_referenced_table() -> None:
    plan = _plan()
    assert {f.ref_schema for t in plan.tables for f in t.foreign_keys} == {"CORE"}
    assert all("CORE'" in w.message for w in plan.warnings if w.code == "FK_DEFERRED")
    assert not any("CORE`" in s or "`CORE`" in s for s in plan.emit_statements())  # no va en el SQL


def test_a_plan_saved_without_the_schema_still_loads_and_has_the_same_hash() -> None:
    data = json.loads(json.dumps(_plan().to_dict()))
    for saved in data["tables"]:
        for key in saved["foreign_keys"]:
            del key["ref_schema"]  # así los guardaba la 9.10.0
    loaded = MigrationPlan.from_dict(data)
    assert loaded.statements_sha256() == _plan().statements_sha256()
    (first, _) = loaded.check_target(Target("mariadb")).missing_references
    assert first.ref_schema is None
    assert "schema" not in first.detail


# ─── L3: qué falta en el destino ─────────────────────────────────────────────


@pytest.mark.parametrize("target", ["mariadb", "mysql", "postgresql", "sqlserver"])
def test_a_missing_table_is_named(target: str) -> None:
    check = _plan(target).check_target(Target(target))
    assert not check.ok
    assert [(m.table, m.constraint, m.ref_schema, m.ref_table, m.reason) for m in check.missing_references] == [
        ("SURVEY", "SURVEY_CORE_FK", "CORE", EXTERNAL, "table"),
        ("PUBLI", "PUBLI_CORE_FK", "CORE", EXTERNAL, "table"),
    ]


def test_an_existing_compatible_table_is_fine() -> None:
    target = Target("mariadb", table(EXTERNAL), col(EXTERNAL, "ID", 1, "int(11)"))
    assert _plan().check_target(target).ok


def test_a_missing_column_is_named() -> None:
    target = Target("mariadb", table(EXTERNAL), col(EXTERNAL, "CODIGO", 1, "int(11)"))
    (first, _) = _plan().check_target(target).missing_references
    assert (first.reason, first.ref_columns) == ("column", ("ID",))
    assert "columna ID" in first.detail


@pytest.mark.parametrize(
    ("column_type", "expected"), [("bigint(20)", "type"), ("int(10) unsigned", "type"), ("varchar(9)", "type")]
)
def test_an_incompatible_type_is_reported_in_the_mysql_family(column_type: str, expected: str) -> None:
    target = Target("mariadb", table(EXTERNAL), col(EXTERNAL, "ID", 1, column_type))
    assert _reasons(_plan(), target) == [expected, expected]


def test_postgresql_leaves_the_type_to_the_server() -> None:
    target = Target("postgresql", table(EXTERNAL), col(EXTERNAL, "ID", 1, "bigint"))
    assert _plan("postgresql").check_target(target).ok


@pytest.mark.parametrize(
    ("own", "expected"), [(None, ["collation"] * 2), ("utf8mb4_uca1400_ai_ci", []), ("uca1400_ai_ci", [])]
)
def test_the_collation_of_text_keys_is_compared(own: str | None, expected: list[str]) -> None:
    # la base es utf8mb4_bin: una columna sin intercalación propia tiene esa; el plan fija utf8mb4_uca1400_ai_ci
    target = Target("mariadb", table(EXTERNAL), col(EXTERNAL, "ID", 1, "varchar(30)", collation=own))
    plan = _plan(text_key=True, charset="utf8mb4", collation="utf8mb4_uca1400_ai_ci")
    assert _reasons(plan, target) == expected


def test_by_default_text_keys_have_the_collation_of_the_database() -> None:
    target = Target("mariadb", table(EXTERNAL), col(EXTERNAL, "ID", 1, "varchar(30)"))
    assert _reasons(_plan(text_key=True), target) == []


def test_sqlserver_compares_the_collation_too() -> None:
    target = Target("sqlserver", table(EXTERNAL), col(EXTERNAL, "ID", 1, "varchar", collation="Modern_Spanish_CI_AS"))
    target.collation = "Latin1_General_CI_AS"
    assert _reasons(_plan("sqlserver", text_key=True), target) == ["collation", "collation"]
    assert _reasons(
        _plan("sqlserver", text_key=True, sql_server_collation="Modern_Spanish_CI_AS"), target
    ) == []  # fmt: skip


@pytest.mark.parametrize(("lower_case_table_names", "missing"), [(0, 2), (1, 0)])
def test_upper_and_lower_case_follow_the_server(lower_case_table_names: int, missing: int) -> None:
    target = Target(
        "mariadb",
        table(EXTERNAL.lower()),
        col(EXTERNAL.lower(), "id", 1, "int(11)"),
        answers={"lower_case_table_names": [(lower_case_table_names,)]},
    )
    found = _plan().check_target(target).missing_references
    assert len(found) == missing
    assert all("distingue mayúsculas" in m.detail for m in found)


def test_postgresql_looks_in_the_rest_of_the_search_path() -> None:
    target = Target("postgresql", answers={"current_schemas": [("comun",)]})
    target.by_schema["comun"] = [table(EXTERNAL), col(EXTERNAL, "ID", 1, "integer")]
    assert _plan("postgresql").check_target(target).ok


def test_oracle_accepts_a_synonym() -> None:
    objects = [
        table("T"),
        col("T", "ID", 1, "int(11)", "int", precision=10, scale=0),
        fk("T", "FK_T", ("ID",), "fuera", ("id",), ref_schema="otra"),
    ]
    plan = MigrationPlanner(source_engine="mariadb", target_engine="oracle").plan(
        fake_manager("mariadb", *objects), "s"
    )
    assert _reasons(plan, Target("oracle")) == ["table"]
    target = Target("oracle", answers={"all_synonyms": [("FUERA", "CORE", "REAL")]})
    target.by_schema["CORE"] = [table("REAL"), col("REAL", "ID", 1, "NUMBER(10)")]
    assert plan.check_target(target).ok


def test_a_key_to_a_name_that_the_plan_creates_is_not_missing() -> None:
    objects = [*_source_objects(), table(EXTERNAL), col(EXTERNAL, "ID", 1, "NUMBER(9)", "NUMBER", precision=9, scale=0)]
    plan = MigrationPlanner(source_engine="oracle", target_engine="mariadb").plan(fake_manager("oracle", *objects), "S")
    assert plan.check_target(Target("mariadb")).missing_references == ()


def test_without_external_keys_nothing_else_is_read() -> None:
    plan = MigrationPlanner(source_engine="oracle", target_engine="mariadb").plan(
        fake_manager("oracle", table("T"), col("T", "ID", 1, "NUMBER(9)", "NUMBER", precision=9, scale=0)), "S"
    )
    target = Target("mariadb")
    assert plan.check_target(target).ok
    assert target.reads == [frozenset({Kind.TABLES, Kind.VIEWS})]
    assert target.asked == []


@pytest.mark.parametrize(
    ("column_type", "expected"),
    [("decimal(10,2)", "binario fijo"), ("DATETIME(6)", "binario fijo"), ("double precision", "DOUBLE"),
     ("int(10) unsigned zerofill", "INT UNSIGNED"), ("enum('a')", None), ("", None)],
)  # fmt: skip
def test_type_class(column_type: str, expected: str | None) -> None:
    assert type_class(column_type) == expected


def test_same_collation_is_not_a_loose_match() -> None:
    assert not same_collation("utf8mb4_bin", "utf8mb3_bin")
    assert not same_collation("uca1400_ai_ci", "utf8mb4_uca1400_as_ci")


# ─── L4: omitir y continuar ──────────────────────────────────────────────────


class Driver:
    """``Engine`` mínimo: falla en las sentencias que contienen ``fail`` y responde a ``SHOW WARNINGS``."""

    def __init__(self, source: Any, *fail: str, warnings: list[tuple[str, int, str]] | None = None) -> None:
        self.metadata_source = source
        self.fail = fail
        self.warnings = warnings
        self.log: list[str] = []
        self.rows: list[Any] = []

    def raw_connection(self) -> Any:
        return self

    cursor = raw_connection

    def execute(self, sql: str) -> None:
        self.log.append(sql)
        if sql == "SHOW WARNINGS":
            if self.warnings is None:
                raise RuntimeError("conexión perdida")
            self.rows = self.warnings
        elif any(text in sql for text in self.fail):
            raise ValueError("errno: 150")

    def fetchall(self) -> list[Any]:
        return self.rows

    def commit(self) -> None: ...

    def close(self) -> None: ...

    def rollback(self) -> None:
        self.log.append("ROLLBACK")


def test_the_keys_that_are_missing_are_skipped_and_left_for_later() -> None:
    plan, driver, sink = _plan(), Driver(Target("mariadb")), MemoryAuditSink()
    events: list[Any] = []

    result = plan.execute(driver, skip_missing_references=True, audit_sink=sink, on_progress=events.append)

    assert result.ok
    assert (result.total, result.applied, result.applied_positions) == (5, 3, (1, 2, 3))
    assert [(s.position, s.reference.constraint) for s in result.skipped] == [
        (4, "SURVEY_CORE_FK"),
        (5, "PUBLI_CORE_FK"),
    ]
    assert not any("FOREIGN KEY" in sql for sql in driver.log)
    assert result.pending_sql == ";\n\n".join(s.statement for s in result.skipped) + ";\n"
    assert [e.status for e in sink.events() if e.kind == "statement"] == ["ok"] * 3 + ["skipped"] * 2
    (run,) = [e for e in sink.events() if e.kind == "run"]
    assert (run.status, dict(run.attributes)["statements_skipped"]) == ("ok", 2)
    assert events[-1].current == events[-1].total == 5


def test_a_key_whose_table_exists_is_not_skipped() -> None:
    source = Target("mariadb", table(EXTERNAL), col(EXTERNAL, "ID", 1, "int(11)"))
    result = _plan().execute(Driver(source), skip_missing_references=True)
    assert result.skipped == ()
    assert result.pending_sql == ""
    assert result.applied == result.total


def test_the_pending_script_sets_the_schema_in_postgresql() -> None:
    result = _plan("postgresql", pg_schema="destino").execute(
        Driver(Target("postgresql")), skip_missing_references=True
    )
    assert result.pending_sql.startswith('SET search_path = "destino";\n\n')
    assert result.pending_sql.count("FOREIGN KEY") == 2


def test_dry_run_does_not_look_at_the_target() -> None:
    result = _plan().execute(None, dry_run=True, skip_missing_references=True)
    assert result.skipped == ()
    assert result.applied_positions == ()


def test_continuing_marks_the_failures_that_come_from_another() -> None:
    result = _plan().execute(
        Driver(Target("mariadb"), "CREATE TABLE `SURVEY`", "ON `SURVEY`", "CONSTRAINT `SURVEY_CORE_FK`"),
        stop_on_error=False,
    )
    assert [(f.position, f.caused_by) for f in result.failures] == [(1, None), (3, 1), (4, 1)]
    assert result.applied_positions == (2, 5)


# ─── L5: causa real ──────────────────────────────────────────────────────────


def test_the_cause_kept_by_the_server_is_read_before_the_rollback() -> None:
    reason = "Referenced table `d`.`CORE_APLICACION` not found in the data dictionary."
    driver = Driver(
        Target("mariadb"), "SURVEY_CORE_FK", warnings=[("Warning", 150, reason), ("Error", 1005, "errno: 150")]
    )
    with pytest.raises(MigrationStatementError) as raised:
        _plan().execute(driver)
    (failure,) = raised.value.result.failures
    assert failure.detail == reason  # sin lo que el error ya decía
    assert reason in str(raised.value)
    assert driver.log.index("SHOW WARNINGS") < driver.log.index("ROLLBACK")
    assert raised.value.result.applied_positions == (1, 2, 3)


@pytest.mark.parametrize("warnings", [None, [], [("Error", 1005, "errno: 150")]])
def test_without_more_information_there_is_no_detail(warnings: list[tuple[str, int, str]] | None) -> None:
    result = _plan().execute(Driver(Target("mariadb"), "CORE_FK", warnings=warnings), stop_on_error=False)
    assert [f.detail for f in result.failures] == [None, None]


def test_only_the_mysql_family_is_asked() -> None:
    driver = Driver(Target("postgresql"), "CORE_FK", warnings=[("", 1, "x")])
    assert [f.detail for f in _plan("postgresql").execute(driver, stop_on_error=False).failures] == [None, None]
    assert "SHOW WARNINGS" not in driver.log


# ─── L7: cancelación con resultado ───────────────────────────────────────────


def test_a_cancelled_execution_says_what_was_applied() -> None:
    token = CancellationToken()
    plan = _plan()
    with pytest.raises(OperationCancelledError) as raised:
        plan.execute(
            Driver(Target("mariadb")),
            cancel_token=token,
            on_progress=lambda event: token.cancel() if event.current == 2 else None,
        )
    result = raised.value.result
    assert result.applied_positions == (1, 2)
    assert result.statements == tuple(plan.emit_statements())


def test_other_operations_leave_the_result_empty() -> None:
    assert OperationCancelledError("x").result is None


def test_a_custom_target_still_works() -> None:
    target = MagicMock(spec=["execute_custom_one"])
    result = _plan().execute(target)
    assert result.applied_positions == (1, 2, 3, 4, 5)
