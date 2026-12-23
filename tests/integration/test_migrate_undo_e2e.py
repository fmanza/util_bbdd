"""``MigrationPlan.undo`` en los cinco motores: borra lo que creó una ejecución y nada más (9.11.0, L6).

Usa las fixtures y las variables de ``test_migrate_target_failures_e2e.py``.
"""

from __future__ import annotations

import importlib.util
import sys

from pathlib import Path
from types import ModuleType

import pytest

from util_bbdd import SyncDatabaseManager
from util_bbdd.audit import MemoryAuditSink
from util_bbdd.exceptions import OperationCancelledError
from util_bbdd.metadata.model import Kind, SchemaSnapshot
from util_bbdd.migrate import (
    CanonicalColumn,
    CanonicalTable,
    CanonicalView,
    MigrationPlan,
    MigrationPlanner,
    UndoResult,
)
from util_bbdd.migrate._undo import changed_columns
from util_bbdd.progress import CancellationToken

from .test_migrate_target_failures_e2e import (
    DST,
    build_plan,
    external_table,
    manager,  # noqa: F401 - fixture
    plan,  # noqa: F401 - fixture
    quoted,
    run_sql,
    tables_of,
    target,  # noqa: F401 - fixture
)

pytestmark = pytest.mark.integration


def _load_gate() -> ModuleType:
    """Sondas de tipos de las pruebas unitarias (``tests/unit`` no es un paquete importable desde aquí)."""
    path = Path(__file__).resolve().parents[1] / "unit" / "migrate" / "_gate.py"
    spec = importlib.util.spec_from_file_location("_migrate_gate", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_gate = _load_gate()

TABLES = ["ZZMIGD_SURVEY", "ZZMIGD_PUBLI", "ZZMIGD_OTHER"]


def applied(plan: MigrationPlan, manager: SyncDatabaseManager) -> tuple[int, ...]:  # noqa: F811
    result = plan.execute(manager, skip_missing_references=True)
    assert result.ok
    return result.applied_positions


def kept(result: UndoResult) -> dict[str, str]:
    return {item.name: item.reason for item in result.kept}


def keys_of(manager: SyncDatabaseManager) -> set[tuple[str, str]]:  # noqa: F811
    """``(tabla, tabla referenciada)`` de las claves entre tablas del plan que hay en el destino."""
    schema = DST if manager.db_type == "postgresql" else None
    manager.metadata_source.invalidate(schema)
    snapshot = manager.metadata_source.snapshot(schema, kinds=(Kind.FOREIGN_KEYS,))
    return {(k.table, k.ref_table) for k in snapshot.all_foreign_keys() if k.table != "ZZMIGD_AJENA"}


def insert(target: str, table: str) -> None:  # noqa: F811
    """Una fila en ``table`` con las columnas obligatorias; en SQL Server, ID puede ser IDENTITY."""
    name, ident = quoted(target, table), quoted(target, "ID")
    sql = f"INSERT INTO {name} ({ident}) VALUES (1)"
    if target == "sqlserver":
        sql = (
            f"IF OBJECTPROPERTY(OBJECT_ID('{table}'), 'TableHasIdentity') = 1 "
            f"INSERT INTO {name} DEFAULT VALUES ELSE {sql}"
        )
    run_sql(target, DST, sql)


def test_everything_created_goes_away_and_can_be_applied_again(
    target: str,  # noqa: F811
    plan: MigrationPlan,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    before = tables_of(target)
    positions = applied(plan, manager)

    preview = plan.undo(manager, positions, dry_run=True)
    assert preview.dry_run
    assert set(TABLES) <= tables_of(target)  # el modo seco no toca nada

    sink = MemoryAuditSink()
    result = plan.undo(manager, positions, audit_sink=sink)
    assert result.complete
    assert result.kept == ()
    assert [(o.kind, o.name) for o in result.undone] == [(o.kind, o.name) for o in preview.undone]
    assert tables_of(target) == before
    assert not any("CASCADE" in o.statement for o in result.undone)
    (run,) = [e for e in sink.events() if e.kind == "run"]
    assert (run.status, run.operation) == ("ok", "UNDO")

    assert applied(plan, manager) == positions


def test_a_table_with_rows_stays_with_the_ones_it_references(
    target: str,  # noqa: F811
    plan: MigrationPlan,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    positions = applied(plan, manager)
    insert(target, "ZZMIGD_SURVEY")

    preview = plan.undo(manager, positions, dry_run=True)
    result = plan.undo(manager, positions)

    reasons = {name: reason for name, reason in kept(result).items() if name in TABLES}
    assert reasons["ZZMIGD_SURVEY"] == "has_rows"
    assert set(reasons.values()) <= {"has_rows", "referenced"}
    assert kept(preview) == kept(result)
    assert not result.complete
    assert {name for name in TABLES if name in tables_of(target)} == set(reasons)
    assert run_sql(target, DST, f"SELECT COUNT(*) FROM {quoted(target, 'ZZMIGD_SURVEY')}")[0][0] == 1
    assert keys_of(manager) == {("ZZMIGD_SURVEY", "ZZMIGD_PUBLI"), ("ZZMIGD_PUBLI", "ZZMIGD_SURVEY")}  # intactas


@pytest.mark.parametrize("referenced", ["ZZMIGD_SURVEY", "ZZMIGD_PUBLI"])
def test_a_kept_table_does_not_lose_its_keys_silently(
    target: str,  # noqa: F811
    plan: MigrationPlan,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    referenced: str,
) -> None:
    """La referencia ajena no se ve al decidir (otro schema, sin permiso): la rechaza el motor al borrar."""
    positions = applied(plan, manager)
    ajena, ident = quoted(target, "ZZMIGD_AJENA"), quoted(target, "ID")
    kind = "NUMBER(9)" if target == "oracle" else "INT"
    run_sql(
        target,
        DST,
        f"CREATE TABLE {ajena} (S {kind}, CONSTRAINT ZZMIGD_AJENA_FK FOREIGN KEY (S) "
        f"REFERENCES {quoted(target, referenced)} ({ident}))",
    )
    everything = SchemaSnapshot.all_foreign_keys
    with monkeypatch.context() as patch:
        patch.setattr(
            SchemaSnapshot, "all_foreign_keys", lambda self: [k for k in everything(self) if k.table != "ZZMIGD_AJENA"]
        )
        result = plan.undo(manager, positions)

    assert kept(result)[referenced] == "referenced"
    details = {item.name: item.detail for item in result.kept}
    keys = keys_of(manager)
    peers = {"ZZMIGD_SURVEY": "ZZMIGD_PUBLI", "ZZMIGD_PUBLI": "ZZMIGD_SURVEY"}
    for table in tables_of(target) & set(peers):
        assert ((table, peers[table]) in keys) is ("Ha perdido su clave" not in details[table]), details
        assert (table, peers[table]) in keys or peers[table] not in tables_of(target)


def test_several_failures_in_between_and_then_undo(
    target: str,  # noqa: F811
    plan: MigrationPlan,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    """«Deshacer» como «Continuar»: se ejecuta todo, se listan todos los fallos y después se borra lo creado."""
    before = tables_of(target)
    tables = {table.name.upper(): table for table in plan.tables}
    broken = tables["ZZMIGD_OTHER"].columns[0]
    broken.target_type, broken.auto_increment = "TIPO_QUE_NO_EXISTE", False
    tables["ZZMIGD_PUBLI"].indexes[0].columns = ["COLUMNA_QUE_NO_EXISTE"]

    result = plan.execute(manager, stop_on_error=False)  # y las dos claves a la tabla que no está
    failed = tuple(failure.position for failure in result.failures)
    assert len(failed) == 4
    assert any(min(result.applied_positions) < position < max(result.applied_positions) for position in failed)

    undone = plan.undo(manager, result.applied_positions)
    assert undone.complete
    assert tables_of(target) == before
    assert tuple(failure.position for failure in result.failures) == failed
    assert result.applied + len(failed) == result.total


def test_a_changed_table_stays(
    target: str,  # noqa: F811
    plan: MigrationPlan,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    positions = applied(plan, manager)
    run_sql(target, DST, f"ALTER TABLE {quoted(target, 'ZZMIGD_SURVEY')} ADD EXTRA INT")
    result = plan.undo(manager, positions)
    assert kept(result)["ZZMIGD_SURVEY"] == "changed"
    assert "extra" in next(k.detail for k in result.kept if k.name == "ZZMIGD_SURVEY").lower()
    assert "ZZMIGD_SURVEY" in tables_of(target)


def test_a_table_referenced_from_outside_the_plan_stays(
    target: str,  # noqa: F811
    plan: MigrationPlan,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    positions = applied(plan, manager)
    run_sql(target, DST, external_table(target))
    kind = "NUMBER(9)" if target == "oracle" else "INT"
    survey, ident = quoted(target, "ZZMIGD_SURVEY"), quoted(target, "ID")
    run_sql(
        target,
        DST,
        f"CREATE TABLE {quoted(target, 'ZZMIGD_AJENA')} (S {kind}, "
        f"CONSTRAINT ZZMIGD_AJENA_FK FOREIGN KEY (S) REFERENCES {survey} ({ident}))",
    )
    result = plan.undo(manager, positions)
    assert kept(result)["ZZMIGD_SURVEY"] == "referenced"
    assert {"ZZMIGD_SURVEY", "ZZMIGD_AJENA"} <= tables_of(target)


def test_only_the_positions_given_are_removed(
    target: str,  # noqa: F811
    plan: MigrationPlan,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    applied(plan, manager)
    again = plan.execute(manager, stop_on_error=False, skip_missing_references=True)
    result = plan.undo(manager, again.applied_positions)  # la segunda ejecución no creó ninguna tabla
    assert result.undone == ()
    assert set(TABLES) <= tables_of(target)


def test_a_missing_table_is_reported(
    target: str,  # noqa: F811
    plan: MigrationPlan,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    positions = applied(plan, manager)
    plan.undo(manager, positions)
    result = plan.undo(manager, positions)
    assert result.undone == ()
    assert set(kept(result).values()) == {"missing"}
    assert result.complete


def test_cancelling_between_objects_says_what_was_removed(
    target: str,  # noqa: F811
    plan: MigrationPlan,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    positions = applied(plan, manager)
    token = CancellationToken()
    with pytest.raises(OperationCancelledError) as raised:
        plan.undo(
            manager,
            positions,
            cancel_token=token,
            on_progress=lambda event: token.cancel() if event.current == 1 else None,
        )
    assert len(raised.value.result.undone) == 1
    gone = raised.value.result.undone[0].name
    assert {name for name in TABLES if name in tables_of(target)} == set(TABLES) - {gone}


def test_views_go_first(target: str, manager: SyncDatabaseManager) -> None:  # noqa: F811
    plan = build_plan(target, **({"pg_schema": DST} if target == "postgresql" else {}))  # noqa: F811
    query = f"SELECT {quoted(target, 'ID')} FROM {quoted(target, 'ZZMIGD_OTHER')}"
    plan.views.append(CanonicalView("ZZMIGD_V", "ZZMIGD_V", "S", query, [], "", []))
    positions = applied(plan, manager)
    assert "ZZMIGD_V" in tables_of(target)
    result = plan.undo(manager, positions)
    assert result.undone[0].kind == "view"
    assert result.complete
    assert "ZZMIGD_V" not in tables_of(target)


def test_rows_added_while_it_works_are_seen(
    target: str,  # noqa: F811
    plan: MigrationPlan,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    """La comprobación se repite justo antes de borrar: una fila que llega después de decidir también cuenta."""
    positions = applied(plan, manager)
    filled: list[str] = []

    def add_row(event: object) -> None:
        if getattr(event, "current", 0) == 1 and not filled:
            filled.append(next(name for name in TABLES if name in tables_of(target)))
            insert(target, filled[0])

    result = plan.undo(manager, positions, on_progress=add_row)

    assert filled
    assert kept(result)[filled[0]] == "has_rows"
    assert filled[0] in tables_of(target)
    assert len(result.undone) >= 1


def test_a_table_in_use_by_another_transaction_stays(
    target: str,  # noqa: F811
    plan: MigrationPlan,  # noqa: F811
    manager: SyncDatabaseManager,  # noqa: F811
) -> None:
    """Una fila sin confirmar en otra sesión no se ve, pero su bloqueo impide el borrado; la espera es corta."""
    positions = applied(plan, manager)
    engine = manager.get_sqlalchemy_engine()
    other = engine.raw_connection()
    try:
        cursor = other.cursor()
        table = quoted(target, "ZZMIGD_OTHER")
        if target == "postgresql":
            table = f'"{DST}".{table}'
        values = "DEFAULT VALUES" if target == "sqlserver" else f"({quoted(target, 'ID')}) VALUES (1)"
        cursor.execute(f"INSERT INTO {table} {values}")
        result = plan.undo(manager, positions)
        other.commit()
    finally:
        other.close()
        engine.dispose()
    assert kept(result)["ZZMIGD_OTHER"] == "error"
    assert "ZZMIGD_OTHER" in tables_of(target)


def test_no_type_written_by_a_plan_looks_changed(target: str, manager: SyncDatabaseManager) -> None:  # noqa: F811
    """Cada tipo que emite un plan hacia ``target``, creado y leído del catálogo: ninguno parece cambiado."""
    types: dict[str, CanonicalColumn] = {}
    emitter = None
    for source in _gate.ENGINES:
        if source == target:
            continue
        for options in ({}, {"oracle_max_string_size": 32767} if target == "oracle" else {}):
            row_size = {"mariadb_row_size": "warn"} if target in ("mariadb", "mysql") else {}
            planner = MigrationPlanner(source_engine=source, target_engine=target, **options, **row_size)
            tables = lambda source=source: [_gate.probe_table(source)]  # noqa: E731
            probe = _gate.plan_without_db(planner, "S", tables)
            emitter = probe.emitter
            for column in probe.tables[0].columns:
                if not column.omit and not column.is_primary_key:
                    types.setdefault(column.target_type, column)
    assert emitter is not None

    created: dict[str, CanonicalTable] = {}
    rejected: dict[str, str] = {}
    engine = manager.get_sqlalchemy_engine()
    connection = engine.raw_connection()
    try:
        for number, (target_type, column) in enumerate(sorted(types.items())):
            name = f"ZZMIGD_TY{number}"
            table = CanonicalTable(name, name, "S", [column], [], [], [], "", [])
            alone = MigrationPlan([table], [], "S", "x", target, emitter)
            sql = next(s for s in alone.emit_statements() if "CREATE TABLE" in s)
            if target == "postgresql":
                sql = sql.replace(f'"{name}"', f'"{DST}"."{name}"', 1)
            cursor = connection.cursor()
            try:
                cursor.execute(sql)
                connection.commit()
                created[name] = table
            except Exception as error:  # noqa: BLE001 - tipos que este servidor no admite (extensiones, tamaños)
                connection.rollback()
                rejected[target_type] = str(error)[:80]
            finally:
                cursor.close()
    finally:
        connection.close()
        engine.dispose()

    schema = DST if target == "postgresql" else None
    snapshot = manager.metadata_source.snapshot(schema, kinds=(Kind.COLUMNS,), tables=sorted(created))
    changed = {
        table.columns[0].target_type: detail
        for name, table in created.items()
        if (detail := changed_columns(table, snapshot.columns(name), target)) is not None
    }
    assert changed == {}
    assert len(created) >= 15, rejected
    assert len(rejected) <= len(types) // 4, rejected
