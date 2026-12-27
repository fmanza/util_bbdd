"""Claves foráneas de SQLite durante el volcado (M-1, 11.0.0).

El volcado las apaga para cargar y las enciende al terminar. El vaciado las usa como estaban antes: con ellas apagadas,
las hijas que no se vuelcan quedaban huérfanas sin que nadie lo dijera.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.pool import StaticPool

from util_bbdd.dump import ConstraintManager, DumpConfig, DumpOrchestrator, DumpResult
from util_bbdd.dump._fk_graph import cycle_groups
from util_bbdd.exceptions import OperationCancelledError
from util_bbdd.progress import CancellationToken

pytestmark = pytest.mark.unit

PADRE = "CREATE TABLE padre (id INTEGER PRIMARY KEY)"
ENGINES: list[Engine] = []


@pytest.fixture(autouse=True)
def _dispose() -> Iterator[None]:
    yield
    while ENGINES:
        ENGINES.pop().dispose()


def _db(path: Path, *statements: str, foreign_keys: bool = True) -> Engine:
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    ENGINES.append(engine)
    with engine.begin() as conn:  # los datos de partida se crean sin comprobar las claves
        for statement in statements:
            conn.execute(text(statement))
    engine.dispose()
    if foreign_keys:
        event.listen(engine, "connect", lambda raw, _record: raw.execute("PRAGMA foreign_keys = ON"))
    return engine


def _dump(tmp_path: Path, source: Engine, target: Engine, **options: Any) -> DumpOrchestrator:
    return DumpOrchestrator(
        DumpConfig(source_engine=source, target_engine=target, output_dir=tmp_path / "out", **options)
    )


def _run(tmp_path: Path, source: Engine, target: Engine, **options: Any) -> DumpResult:
    return _dump(tmp_path, source, target, **options).run()


def _rows(engine: Engine, table: str) -> list[Any]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(f"SELECT * FROM {table} ORDER BY 1"))]


def _enforced(engine: Engine, connections: int = 3) -> set[int]:
    """``PRAGMA foreign_keys`` de varias conexiones a la vez: las del pool y alguna nueva."""
    opened = [engine.connect() for _ in range(connections)]
    try:
        return {conn.execute(text("PRAGMA foreign_keys")).scalar_one() for conn in opened}
    finally:
        for conn in opened:
            conn.close()


def _statuses(result: DumpResult) -> dict[str, str]:
    return {t.table_name: t.status for t in result.table_results}


# ── Carga ───────────────────────────────────────────────────────────────────────────────────────────────────────

SELF = "CREATE TABLE t (id INTEGER PRIMARY KEY, jefe INTEGER REFERENCES t(id){rule})"
SELF_ROWS = "INSERT INTO t VALUES (1, 3), (2, 1), (3, NULL)"
CYCLE = (
    "CREATE TABLE a (id INTEGER PRIMARY KEY, x INTEGER REFERENCES b(id){rule})",
    "CREATE TABLE b (id INTEGER PRIMARY KEY, x INTEGER REFERENCES a(id){rule})",
)
CYCLE_ROWS = ("INSERT INTO a VALUES (1, 1)", "INSERT INTO b VALUES (1, 1)")
RULES = ["", " ON DELETE RESTRICT", " ON DELETE CASCADE", " ON DELETE SET NULL", " ON DELETE SET DEFAULT"]


@pytest.mark.parametrize("truncate", [False, True])
@pytest.mark.parametrize("rule", RULES)
def test_a_self_reference_is_loaded(tmp_path: Path, rule: str, truncate: bool) -> None:
    ddl = SELF.format(rule=rule)
    source = _db(tmp_path / "a.db", ddl, SELF_ROWS)
    target = _db(tmp_path / "b.db", ddl, *(["INSERT INTO t VALUES (7, 8), (8, 7)"] if truncate else []))
    result = _run(tmp_path, source, target, truncate_target=truncate)
    assert _statuses(result) == {"t": "success"}
    assert _rows(target, "t") == [(1, 3), (2, 1), (3, None)] and _enforced(target) == {1}
    assert [(c.constraint_name, c.status) for c in result.constraint_results] == [("FOREIGN KEY (jefe)", "enabled")]


@pytest.mark.parametrize("truncate", [False, True])
@pytest.mark.parametrize("workers", [1, 3])
@pytest.mark.parametrize("rule", RULES)
def test_a_cycle_is_loaded(tmp_path: Path, rule: str, truncate: bool, workers: int) -> None:
    ddl = [statement.format(rule=rule) for statement in CYCLE]
    source = _db(tmp_path / "a.db", *ddl, *CYCLE_ROWS)
    old = ["INSERT INTO a VALUES (5, 6)", "INSERT INTO b VALUES (6, 5)"] if truncate else []
    target = _db(tmp_path / "b.db", *ddl, *old)
    result = _run(tmp_path, source, target, truncate_target=truncate, max_parallel_tables=workers)
    assert _statuses(result) == {"a": "success", "b": "success"}
    assert (_rows(target, "a"), _rows(target, "b")) == ([(1, 1)], [(1, 1)]) and _enforced(target) == {1}


@pytest.mark.parametrize("truncate", [False, True])
def test_orphans_are_loaded_and_reported(tmp_path: Path, truncate: bool) -> None:
    ddl = (PADRE, "CREATE TABLE hija (id INTEGER PRIMARY KEY, p INTEGER REFERENCES padre(id))")
    source = _db(tmp_path / "a.db", *ddl, "INSERT INTO padre VALUES (1)", "INSERT INTO hija VALUES (1, 1), (2, 77)")
    target = _db(tmp_path / "b.db", *ddl)
    result = _run(tmp_path, source, target, truncate_target=truncate)
    assert _statuses(result) == {"padre": "success", "hija": "success"}
    assert _rows(target, "hija") == [(1, 1), (2, 77)]
    (key,) = result.constraint_results
    assert (key.table_name, key.constraint_name, key.status) == ("hija", "FOREIGN KEY (p)", "failed")
    assert key.error_msg == "Hay 1 filas en 'hija' sin fila referenciada en 'padre' (FOREIGN KEY (p))."


def test_composite_keys_are_named_by_their_columns(tmp_path: Path) -> None:
    ddl = (
        "CREATE TABLE padre (a INTEGER, b INTEGER, PRIMARY KEY (a, b))",
        "CREATE TABLE hija (id INTEGER PRIMARY KEY, x INTEGER, y INTEGER, FOREIGN KEY (x, y) REFERENCES padre)",
    )
    source = _db(tmp_path / "a.db", *ddl, "INSERT INTO hija VALUES (1, 5, 5), (2, 5, NULL)")
    result = _run(tmp_path, source, _db(tmp_path / "b.db", *ddl))
    (key,) = result.constraint_results
    assert (key.constraint_name, key.status) == ("FOREIGN KEY (x, y)", "failed") and "Hay 1 filas" in key.error_msg


def test_a_key_that_cannot_be_checked_is_unverified(tmp_path: Path) -> None:
    """La FK apunta a una columna sin UNIQUE: SQLite no la puede comprobar."""
    ddl = (
        "CREATE TABLE padre (id INTEGER)",
        "CREATE TABLE hija (id INTEGER PRIMARY KEY, p INTEGER REFERENCES padre(id))",
    )
    source = _db(tmp_path / "a.db", *ddl, "INSERT INTO hija VALUES (1, 1)")
    target = _db(tmp_path / "b.db", *ddl)
    (key,) = _run(tmp_path, source, target).constraint_results
    assert key.status == "unverified" and "mismatch" in key.error_msg and _enforced(target) == {1}


def test_an_engine_that_does_not_enforce_them_stays_that_way(tmp_path: Path) -> None:
    ddl = (PADRE, "CREATE TABLE hija (id INTEGER PRIMARY KEY, p INTEGER REFERENCES padre(id) ON DELETE CASCADE)")
    source = _db(tmp_path / "a.db", *ddl, "INSERT INTO padre VALUES (1)")
    target = _db(tmp_path / "b.db", *ddl, "INSERT INTO padre VALUES (8)", "INSERT INTO hija VALUES (1, 8)",
                 foreign_keys=False)  # fmt: skip
    result = _run(tmp_path, source, target, tables=["padre"], truncate_target=True)
    assert _statuses(result) == {"padre": "success"} and result.constraint_results == []
    assert _rows(target, "hija") == [(1, 8)] and _enforced(target) == {0}


def test_the_plan_says_that_constraints_are_managed(tmp_path: Path) -> None:
    source, target = _db(tmp_path / "a.db", PADRE), _db(tmp_path / "b.db", PADRE)
    plan = DumpOrchestrator(DumpConfig(source_engine=source, target_engine=target, output_dir=tmp_path)).plan()
    assert plan.constraints_managed and "CONSTRAINTS_NOT_MANAGED" not in {w.code for w in plan.warnings}


# ── Vaciado: las tablas que no se vuelcan ───────────────────────────────────────────────────────────────────────


DEFERRED = " DEFERRABLE INITIALLY DEFERRED"


@pytest.mark.parametrize("rule", [*RULES, *(rule + DEFERRED for rule in RULES)])
@pytest.mark.parametrize("looped", [False, True])
def test_a_child_left_out_keeps_its_rows(tmp_path: Path, rule: str, looped: bool) -> None:
    """Con cualquier regla, y también si el padre se referencia a sí mismo (se vacía por otro camino).

    Con una clave aplazada falla el ``COMMIT``, no el ``DELETE``: la tabla parecía vacía y se cargaba encima.
    """
    self_reference = f"INTEGER REFERENCES padre(id){rule}" if looped else "INTEGER"
    padre = f"CREATE TABLE padre (id INTEGER PRIMARY KEY, otro {self_reference})"
    source = _db(tmp_path / "a.db", padre, "INSERT INTO padre VALUES (1, 1)")
    target = _db(tmp_path / "b.db", padre,
                 f"CREATE TABLE ajena (id INTEGER PRIMARY KEY, p INTEGER DEFAULT 9 REFERENCES padre(id){rule})",
                 "INSERT INTO padre VALUES (8, 8), (9, 8)", "INSERT INTO ajena VALUES (1, 8)")  # fmt: skip
    result = _run(tmp_path, source, target, tables=["padre"], truncate_target=True)
    assert _statuses(result) == {"padre": "error"}
    assert (_rows(target, "padre"), _rows(target, "ajena")) == ([(8, 8), (9, 8)], [(1, 8)])
    assert _enforced(target) == {1}


@pytest.mark.parametrize("rule", RULES)
def test_a_cycle_with_a_child_left_out_is_not_emptied(tmp_path: Path, rule: str) -> None:
    ddl = [statement.format(rule=rule) for statement in CYCLE]
    source = _db(tmp_path / "a.db", *ddl, "INSERT INTO a VALUES (2, NULL)")
    target = _db(tmp_path / "b.db", *ddl, *CYCLE_ROWS,
                 "CREATE TABLE ajena (id INTEGER PRIMARY KEY, x INTEGER REFERENCES b(id))",
                 "INSERT INTO ajena VALUES (1, 1)")  # fmt: skip
    result = _run(tmp_path, source, target, tables=["a", "b"], truncate_target=True)
    assert _rows(target, "ajena") == [(1, 1)] and _rows(target, "b")[0][0] == 1
    assert _statuses(result)["b"] == "error" and _enforced(target) == {1}
    with target.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_key_check(ajena)")).all() == []


@pytest.mark.parametrize("deferred", ["", DEFERRED])
@pytest.mark.parametrize("names", [("a", "b"), ("b", "a")])
def test_a_cycle_that_cannot_be_emptied_is_left_as_it_was(
    tmp_path: Path, names: tuple[str, str], deferred: str
) -> None:
    """``hija`` → ``madre`` con ``SET NULL``: vaciar ``madre`` borraba valores de ``hija``, que luego no se vaciaba."""
    hija, madre = names
    ddl = [f"CREATE TABLE {hija} (id INTEGER PRIMARY KEY, x INTEGER REFERENCES {madre}(id) ON DELETE SET NULL)",
           f"CREATE TABLE {madre} (id INTEGER PRIMARY KEY, x INTEGER REFERENCES {hija}(id))"]  # fmt: skip
    source = _db(tmp_path / "a.db", *ddl, f"INSERT INTO {hija} VALUES (1, NULL)")
    target = _db(tmp_path / "b.db", *ddl, f"INSERT INTO {madre} VALUES (21, NULL)",
                 f"INSERT INTO {hija} VALUES (11, 21), (12, 21)",
                 f"CREATE TABLE ajena (id INTEGER PRIMARY KEY, x INTEGER REFERENCES {hija}(id){deferred})",
                 "INSERT INTO ajena VALUES (1, 11)")  # fmt: skip
    result = _run(tmp_path, source, target, tables=["a", "b"], truncate_target=True)
    assert _statuses(result) == {"a": "error", "b": "error"}
    assert _rows(target, hija) == [(11, 21), (12, 21)] and _rows(target, madre) == [(21, None)]


def test_a_child_left_out_without_references_does_not_block(tmp_path: Path) -> None:
    """La ajena tiene filas, pero ninguna apunta al padre: una es NULL y la otra ya era huérfana."""
    for rule in ("", " ON DELETE RESTRICT"):
        ddl = SELF.format(rule=rule)
        source = _db(tmp_path / f"a{len(rule)}.db", ddl, SELF_ROWS)
        target = _db(tmp_path / f"b{len(rule)}.db", ddl, "INSERT INTO t VALUES (8, 8)",
                     f"CREATE TABLE ajena (id INTEGER PRIMARY KEY, p INTEGER REFERENCES t(id){rule})",
                     "INSERT INTO ajena VALUES (1, NULL), (2, 55)")  # fmt: skip
        result = _run(tmp_path, source, target, tables=["t"], truncate_target=True)
        assert _statuses(result) == {"t": "success"} and len(_rows(target, "t")) == 3


def test_a_cycle_waits_for_its_children(tmp_path: Path) -> None:
    """``c`` cuelga del ciclo ``a`` ↔ ``b`` y va en el volcado: se vacía antes que los dos."""
    ddl = [*(statement.format(rule="") for statement in CYCLE),
           "CREATE TABLE c (id INTEGER PRIMARY KEY, x INTEGER REFERENCES a(id))"]  # fmt: skip
    source = _db(tmp_path / "a.db", *ddl, *CYCLE_ROWS, "INSERT INTO c VALUES (1, 1)")
    target = _db(tmp_path / "b.db", *ddl, "INSERT INTO a VALUES (5, 5)", "INSERT INTO b VALUES (5, 5)",
                 "INSERT INTO c VALUES (5, 5)")  # fmt: skip
    result = _run(tmp_path, source, target, truncate_target=True)
    assert set(_statuses(result).values()) == {"success"} and _rows(target, "c") == [(1, 1)]


# ── Al terminar mal ─────────────────────────────────────────────────────────────────────────────────────────────


def test_they_are_on_again_after_a_failed_table(tmp_path: Path) -> None:
    ddl = "CREATE TABLE t (id INTEGER PRIMARY KEY, jefe INTEGER REFERENCES t(id))"
    source = _db(tmp_path / "a.db", ddl, SELF_ROWS)
    target = _db(tmp_path / "b.db", ddl,
                 "CREATE TRIGGER no BEFORE INSERT ON t BEGIN SELECT RAISE(ABORT, 'no'); END")  # fmt: skip
    assert _statuses(_run(tmp_path, source, target)) == {"t": "error"}
    assert _enforced(target) == {1}


@pytest.mark.parametrize("truncate", [False, True])
@pytest.mark.parametrize("workers", [1, 3])
def test_they_are_on_again_after_a_cancellation(tmp_path: Path, workers: int, truncate: bool) -> None:
    ddl = [f"CREATE TABLE t{i} (id INTEGER PRIMARY KEY, x INTEGER REFERENCES t{i}(id))" for i in range(4)]
    rows = [f"INSERT INTO t{i} VALUES (1, 1), (2, 2), (3, 3)" for i in range(4)]
    source, target = _db(tmp_path / "a.db", *ddl, *rows), _db(tmp_path / "b.db", *ddl)
    token = CancellationToken()

    def cancel(progress: Any) -> None:
        if progress.phase == "rows":
            token.cancel()

    dump = _dump(tmp_path, source, target, chunk_size=1, truncate_target=truncate, max_parallel_tables=workers)
    with pytest.raises(OperationCancelledError):
        dump.run(on_progress=cancel, cancel_token=token)
    assert _enforced(target, 6) == {1}


def test_they_are_on_again_after_an_unexpected_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, target = _db(tmp_path / "a.db", PADRE), _db(tmp_path / "b.db", PADRE)

    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise KeyError("fallo")

    monkeypatch.setattr(DumpOrchestrator, "_load_sequential", broken)
    with pytest.raises(KeyError):
        _run(tmp_path, source, target)
    assert _enforced(target) == {1}


def test_a_shared_connection_is_restored_at_the_end() -> None:
    """``StaticPool`` entrega la misma conexión a dos a la vez y solo avisa de la primera devolución."""
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    ENGINES.append(engine)
    event.listen(engine, "connect", lambda raw, _record: raw.execute("PRAGMA foreign_keys = ON"))
    with ConstraintManager(engine) as manager:
        manager.disable_all([])
        first, second = engine.connect(), engine.connect()
        second.close()
        assert first.execute(text("PRAGMA foreign_keys")).scalar_one() == 0
        first.close()
    assert _enforced(engine, 1) == {1}


def test_an_invalidated_connection_is_not_touched(tmp_path: Path) -> None:
    target = _db(tmp_path / "b.db", PADRE)
    with ConstraintManager(target) as manager:
        manager.disable_all(["padre"])
        with target.connect() as conn:
            conn.invalidate()
    assert manager.reactivation_error is None and _enforced(target) == {1}


def test_a_connection_returned_after_the_dump_is_restored(tmp_path: Path) -> None:
    """Otro hilo puede tener una conexión que salió durante el volcado."""
    target = _db(tmp_path / "b.db", PADRE)
    with ConstraintManager(target) as manager:
        manager.disable_all(["padre"])
        borrowed = target.connect()
    borrowed.close()
    assert _enforced(target) == {1}


@pytest.mark.parametrize("first_ends_first", [True, False])
def test_two_dumps_at_once_keep_them_off_until_both_end(tmp_path: Path, first_ends_first: bool) -> None:
    child = "CREATE TABLE hija (id INTEGER PRIMARY KEY, p INTEGER REFERENCES padre(id))"
    target = _db(tmp_path / "b.db", PADRE, child)
    managers = [ConstraintManager(target), ConstraintManager(target)]
    managers[0].disable_all(["padre"])
    warm = target.connect()  # el segundo volcado empieza con las claves ya apagadas
    managers[1].disable_all(["hija"])
    warm.close()
    early, late = managers if first_ends_first else reversed(managers)
    early.enable_all()
    with target.begin() as conn:
        conn.execute(text("INSERT INTO hija VALUES (1, 77)"))  # todavía apagadas
    results = late.enable_all()
    assert _enforced(target) == {1}
    assert [r.status for r in results] == (["failed"] if first_ends_first else [])


def test_an_engine_that_cannot_turn_them_off_is_said(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Con ``autocommit=False`` siempre hay una transacción abierta y ``PRAGMA foreign_keys`` no tiene efecto."""
    engine = create_engine(f"sqlite:///{tmp_path / 'b.db'}", connect_args={"autocommit": False})
    ENGINES.append(engine)

    def _on(raw: Any, _record: Any) -> None:
        raw.autocommit = True
        raw.execute("PRAGMA foreign_keys = ON")
        raw.autocommit = False

    event.listen(engine, "connect", _on)
    with ConstraintManager(engine) as manager:
        manager.disable_all([])
    assert manager.constraint_results == []
    assert "no deja apagar las claves" in caplog.text


def test_a_memory_database_already_open_in_the_thread_is_said(caplog: pytest.LogCaptureFixture) -> None:
    """``SingletonThreadPool`` vuelve a dar la conexión del hilo sin pasar por ``checkout``: no se pueden apagar."""
    engine = create_engine("sqlite://")
    ENGINES.append(engine)
    event.listen(engine, "connect", lambda raw, _record: raw.execute("PRAGMA foreign_keys = ON"))
    for held in (False, True):
        conn = engine.connect() if held else None
        with ConstraintManager(engine, None) as manager:
            manager.disable_all([])
            assert any("Ciérrala antes del volcado" in r.getMessage() for r in caplog.records) is held
        if conn is not None:
            conn.close()
    assert _enforced(engine, 1) == {1}


@pytest.mark.parametrize("truncate", [False, True])
def test_an_engine_that_emits_its_own_begin(tmp_path: Path, truncate: bool) -> None:
    """Receta de SQLAlchemy para SQLite: dentro de esa transacción, ``PRAGMA foreign_keys`` no tiene efecto."""
    table = "CREATE TABLE t (id INTEGER PRIMARY KEY, j INTEGER REFERENCES t(id))"
    source = _db(tmp_path / "a.db", table, "INSERT INTO t VALUES (1, 3), (3, 1)", foreign_keys=False)
    target = _db(tmp_path / "b.db", table)
    event.listen(target, "begin", lambda conn: conn.exec_driver_sql("BEGIN"))
    result = _run(tmp_path, source, target, truncate_target=truncate)
    assert _statuses(result) == {"t": "success"}
    assert [r.status for r in result.constraint_results] == ["enabled"]


def test_repeated_dumps_do_not_pile_up_listeners(tmp_path: Path) -> None:
    target = _db(tmp_path / "b.db", PADRE)
    sizes = set()
    for _ in range(3):
        with ConstraintManager(target) as manager:
            manager.disable_all(["padre"])
        sizes.add((len(target.pool.dispatch.checkin), len(target.pool.dispatch.checkout)))
    assert len(sizes) == 1


# ── Grupos ──────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("tables", "edges", "expected"),
    [
        (["h", "P"], [("h", "p")], [["h"], ["P"]]),
        (["a", "b"], [("a", "b"), ("b", "a")], [["a", "b"]]),
        (["b", "d", "a"], [("a", "b"), ("b", "a"), ("d", "a")], [["d"], ["b", "a"]]),
        (["x"], [("x", "x"), ("fuera", "x")], [["x"]]),
        (["a", "b", "c", "d"], [("a", "b"), ("b", "a"), ("b", "c"), ("c", "d"), ("d", "c")], [["a", "b"], ["c", "d"]]),
    ],
)
def test_cycle_groups(tables: list[str], edges: list[tuple[str, str]], expected: list[list[str]]) -> None:
    assert cycle_groups(tables, edges) == expected
