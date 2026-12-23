"""Lectura consistente del volcado (9.10.0, ADR-007): escrituras en el origen mientras se copia, en motores reales.

Un caso por motor con ``UTIL_BBDD_TEST_<MOTOR>_URL`` (usuario que pueda crear esquemas o bases) y SQLite en fichero. Con
``read_consistency="off"`` se demuestra el problema; con ``"snapshot"``, que ninguna escritura posterior llega al destino.
"""

from __future__ import annotations

import os
import time
import uuid

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DatabaseError

from util_bbdd.dump import DumpConfig, DumpOrchestrator

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]

ENGINES = ["postgresql", "mysql", "mariadb", "mssql", "oracle", "sqlite"]


@dataclass
class Bench:
    key: str
    source: Engine
    target: Engine
    source_schema: str | None = None
    target_schema: str | None = None
    names: tuple[str, str] = ("", "")
    admin: Engine | None = None
    extra: list[Engine] = field(default_factory=list)

    def name(self, side: str, table: str) -> str:
        schema = getattr(self, f"{side}_schema")
        return f"{schema}.{table}" if schema else table

    def execute(self, side: str, *statements: str) -> None:
        with getattr(self, side).begin() as conn:
            for statement in statements:
                conn.execute(text(statement))

    def rows(self, side: str, table: str) -> list[int]:
        with getattr(self, side).connect() as conn:
            return [
                int(v) for v in conn.execute(text(f"SELECT id FROM {self.name(side, table)} ORDER BY id")).scalars()
            ]

    def dump(self, out: Path, **kw: Any) -> DumpOrchestrator:
        out.mkdir(exist_ok=True)
        options: dict[str, Any] = {"tables": ["padre", "hija"], **kw}
        return DumpOrchestrator(
            DumpConfig(source_engine=self.source, target_engine=self.target, source_schema=self.source_schema,
                       target_schema=self.target_schema, output_dir=out, **options)
        )  # fmt: skip

    def write(self) -> None:
        """Un pedido nuevo y su línea, en una sola transacción: juntos o ninguno."""
        self.execute(
            "source",
            f"INSERT INTO {self.name('source', 'padre')} VALUES (500, 1)",
            f"INSERT INTO {self.name('source', 'hija')} VALUES (500, 500)",
        )


def _statement(engine: Engine, sql: str) -> None:
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(sql))


def _sqlite(tmp_path: Path) -> Bench:
    engines = [create_engine(f"sqlite:///{(tmp_path / f'{side}.db').as_posix()}") for side in ("origen", "destino")]
    with engines[0].connect() as conn:
        conn.exec_driver_sql("PRAGMA journal_mode=WAL")
    return Bench("sqlite", *engines)


def _server(key: str) -> Bench:
    raw = os.environ.get(f"UTIL_BBDD_TEST_{key.upper()}_URL")
    if not raw:
        pytest.skip(f"sin UTIL_BBDD_TEST_{key.upper()}_URL")
    url, tag = make_url(raw), uuid.uuid4().hex[:8]
    names = (f"zz_rc_a_{tag}", f"zz_rc_b_{tag}")
    admin = create_engine(url)
    schemas: tuple[str | None, str | None] = names if key in ("postgresql", "oracle") else (None, None)
    create = {
        "postgresql": "CREATE SCHEMA {}",
        "oracle": f'CREATE USER {{}} IDENTIFIED BY "P{uuid.uuid4().hex[:20]}" QUOTA UNLIMITED ON USERS',
    }.get(key, "CREATE DATABASE {}")
    for name in names:
        _statement(admin, create.format(name))
    engines = [create_engine(url if schemas[0] else url.set(database=name)) for name in names]
    return Bench(key, engines[0], engines[1], *schemas, names, admin)


@pytest.fixture(params=ENGINES)
def bench(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Bench]:
    current = _sqlite(tmp_path) if request.param == "sqlite" else _server(request.param)
    try:
        for side in ("source", "target"):
            padre, hija = current.name(side, "padre"), current.name(side, "hija")
            current.execute(
                side,
                f"CREATE TABLE {padre} (id INT NOT NULL PRIMARY KEY, v INT)",
                f"CREATE TABLE {hija} (id INT NOT NULL PRIMARY KEY, padre_id INT REFERENCES {padre} (id))"
                if current.key not in ("mysql", "mariadb")
                else f"CREATE TABLE {hija} (id INT NOT NULL PRIMARY KEY, padre_id INT, "
                f"FOREIGN KEY (padre_id) REFERENCES {padre} (id))",
            )
        for i in (1, 2, 3, 1000):
            current.execute(
                "source",
                f"INSERT INTO {current.name('source', 'padre')} VALUES ({i}, {i})",
                f"INSERT INTO {current.name('source', 'hija')} VALUES ({i}, {i})",
            )
        if current.key == "oracle":
            _wait_until_readable(current)
        yield current
    finally:
        for engine in (current.source, current.target, *current.extra):
            engine.dispose()
        if current.admin is not None:
            drop = {"postgresql": "DROP SCHEMA {} CASCADE", "oracle": "DROP USER {} CASCADE"}
            for name in current.names:
                if current.key == "mssql":
                    _statement(current.admin, f"ALTER DATABASE {name} SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
                _statement(current.admin, drop.get(current.key, "DROP DATABASE {}").format(name))
            current.admin.dispose()


def _wait_until_readable(bench: Bench) -> None:
    """Oracle: una transacción de solo lectura no lee una tabla recién creada (ORA-01466) hasta unos segundos después."""
    for _ in range(40):
        with bench.source.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            try:
                for table in ("padre", "hija"):
                    conn.execute(text(f"SELECT COUNT(*) FROM {bench.name('source', table)}"))
                return
            except DatabaseError as exc:
                if "ORA-01466" not in str(exc):
                    raise
        time.sleep(0.5)
    raise AssertionError("las tablas recién creadas no se dejaron leer en 20 s")


def _after_first_table(action: Callable[[], None]) -> Callable[[Any], None]:
    """Avisador de progreso que ejecuta ``action`` al terminar la primera tabla, antes de leer la segunda."""

    def on_progress(event: Any) -> None:
        if event.phase == "tables" and event.current == 1:
            action()

    return on_progress


INITIAL = [1, 2, 3, 1000]


def test_off_mixes_two_moments(bench: Bench, tmp_path: Path) -> None:
    """El problema: la hija llega con una fila cuyo padre no está, y ``row_difference`` no lo dice."""
    result = bench.dump(tmp_path / "out").run(on_progress=_after_first_table(bench.write))
    assert (bench.rows("target", "padre"), bench.rows("target", "hija")) == (INITIAL, [1, 2, 3, 500, 1000])
    assert result.row_differences == {}


def test_off_mixes_two_moments_inside_a_table(bench: Bench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Con rangos de PK pasa dentro de una tabla: el recuento y los límites son de antes y las filas, de después."""
    if bench.key == "sqlite":
        pytest.skip("destino SQLite: sin rangos")
    result = _dump_in_ranges(bench, tmp_path, monkeypatch, tables=["padre"])
    assert bench.rows("target", "padre") == [1, 2, 3, 500, 1000]
    assert result.row_differences == {"padre": 1}


def _dump_in_ranges(bench: Bench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **kw: Any) -> Any:
    """Volcado con dos rangos de PK y una escritura entre el cálculo de los límites y la lectura."""
    bounds = DumpOrchestrator._compute_range_bounds
    calls: list[int] = []

    def writing(lo: int, hi: int, n: int) -> Any:
        if not calls:
            bench.write()
        calls.append(n)
        return bounds(lo, hi, n)

    monkeypatch.setattr(DumpOrchestrator, "_compute_range_bounds", staticmethod(writing))
    result = bench.dump(tmp_path / "out", parallel_pk_ranges=2, **kw).run()
    if not calls:  # sin rangos no hay límites que calcular: la escritura no llegó a hacerse
        assert kw.get("read_consistency") == "snapshot"
    return result


# ---------------------------------------------------------------------------
# read_consistency="snapshot"
# ---------------------------------------------------------------------------


@pytest.fixture
def snapshot_bench(bench: Bench) -> Bench:
    if bench.key == "mssql":
        assert bench.admin is not None
        _statement(bench.admin, f"ALTER DATABASE {bench.names[0]} SET ALLOW_SNAPSHOT_ISOLATION ON")
    return bench


def _no_open_reads(bench: Bench) -> None:
    """La conexión de la foto volvió al pool: no queda ninguna prestada (ni transacción abierta) en el origen."""
    assert bench.source.pool.checkedout() == 0  # type: ignore[attr-defined]


def test_snapshot_reads_one_moment(snapshot_bench: Bench, tmp_path: Path) -> None:
    bench = snapshot_bench
    dump = bench.dump(tmp_path / "out", read_consistency="snapshot", max_parallel_tables=4)
    result = dump.run(on_progress=_after_first_table(bench.write))
    assert [r.error_msg for r in result.table_results] == ["", ""]
    assert (bench.rows("target", "padre"), bench.rows("target", "hija")) == (INITIAL, INITIAL)
    assert bench.rows("source", "hija") == [1, 2, 3, 500, 1000]
    assert result.row_differences == {}
    assert result.consistent_read == ("shared" if bench.key == "postgresql" else "single")
    _no_open_reads(bench)


def test_snapshot_reads_one_moment_in_ranges(
    snapshot_bench: Bench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if snapshot_bench.key == "sqlite":
        pytest.skip("destino SQLite: sin rangos")
    result = _dump_in_ranges(snapshot_bench, tmp_path, monkeypatch, tables=["padre"], read_consistency="snapshot")
    assert snapshot_bench.rows("target", "padre") == INITIAL
    assert result.row_differences == {}


def test_snapshot_is_fixed_before_the_target_is_emptied(
    snapshot_bench: Bench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El instante es el de la apertura, no el de la primera lectura de datos (también con la primera tabla vacía)."""
    bench = snapshot_bench
    bench.execute(
        "source", f"DELETE FROM {bench.name('source', 'hija')}", f"DELETE FROM {bench.name('source', 'padre')}"
    )
    phases = DumpOrchestrator._execute_load_phases

    def writing(self: DumpOrchestrator, *args: Any) -> Any:
        bench.write()
        return phases(self, *args)

    monkeypatch.setattr(DumpOrchestrator, "_execute_load_phases", writing)
    bench.dump(tmp_path / "out", read_consistency="snapshot", truncate_target=True).run()
    assert (bench.rows("target", "padre"), bench.rows("target", "hija")) == ([], [])


def test_table_failing_midway_does_not_break_the_next(snapshot_bench: Bench, tmp_path: Path) -> None:
    """Una tabla que falla con el cursor a medias deja libre la conexión para la siguiente."""
    bench = snapshot_bench
    bench.execute("target", f"INSERT INTO {bench.name('target', 'padre')} VALUES (2, 0)")
    result = bench.dump(tmp_path / "out", read_consistency="snapshot", chunk_size=1).run()
    status = {r.table_name: r.status for r in result.table_results}
    assert status["padre"] == "error"
    assert "ocupad" not in " ".join(r.error_msg or "" for r in result.table_results)
    _no_open_reads(bench)


def test_cancel_closes_the_snapshot(snapshot_bench: Bench, tmp_path: Path) -> None:
    from util_bbdd.exceptions import OperationCancelledError
    from util_bbdd.progress import CancellationToken

    token = CancellationToken()
    with pytest.raises(OperationCancelledError):
        snapshot_bench.dump(tmp_path / "out", read_consistency="snapshot").run(
            on_progress=_after_first_table(token.cancel), cancel_token=token
        )
    _no_open_reads(snapshot_bench)


def test_lost_connection_never_reconnects(
    snapshot_bench: Bench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sesión de la foto cortada desde el servidor: las tablas que faltan quedan en error, no se leen de otro momento."""
    bench = snapshot_bench
    if bench.key == "sqlite":
        pytest.skip("SQLite no tiene sesión")
    session = {
        "postgresql": "SELECT pg_backend_pid()", "mysql": "SELECT CONNECTION_ID()", "mariadb": "SELECT CONNECTION_ID()",
        "mssql": "SELECT @@SPID",
        "oracle": "SELECT SYS_CONTEXT('USERENV', 'SID') || ',' || DBMS_DEBUG_JDWP.CURRENT_SESSION_SERIAL FROM DUAL",
    }[bench.key]  # fmt: skip
    dump = bench.dump(tmp_path / "out", read_consistency="snapshot")

    def kill() -> None:
        assert bench.admin is not None
        holder = dump._source_reads._holder  # type: ignore[attr-defined]
        pid = holder.exec_driver_sql(session).scalar()
        bench.write()
        kill_sql = {
            "postgresql": f"SELECT pg_terminate_backend({pid})",
            "oracle": f"ALTER SYSTEM KILL SESSION '{pid}' IMMEDIATE",
        }
        _statement(bench.admin, kill_sql.get(bench.key, f"KILL {pid}"))

    result = dump.run(on_progress=_after_first_table(kill))
    assert [(r.table_name, r.status) for r in result.table_results] == [("padre", "success"), ("hija", "error")]
    assert bench.rows("target", "hija") == []
    _no_open_reads(bench)


def test_mssql_without_the_option_fails_before_touching(bench: Bench, tmp_path: Path) -> None:
    from util_bbdd.exceptions import DumpError

    if bench.key != "mssql":
        pytest.skip("solo SQL Server")
    bench.execute("target", "INSERT INTO padre VALUES (77, 0)")
    with pytest.raises(DumpError, match="ALLOW_SNAPSHOT_ISOLATION") as caught:
        bench.dump(tmp_path / "out", read_consistency="snapshot", truncate_target=True).run()
    assert caught.value.code == "DUMP_CONSISTENT_READ_UNAVAILABLE"
    assert bench.rows("target", "padre") == [77]


def test_non_innodb_is_warned(bench: Bench, tmp_path: Path) -> None:
    if bench.key not in ("mysql", "mariadb"):
        pytest.skip("solo MySQL y MariaDB")
    bench.execute("source", "CREATE TABLE suelta (id INT PRIMARY KEY) ENGINE=MyISAM")
    bench.execute("target", "CREATE TABLE suelta (id INT PRIMARY KEY)")
    options: dict[str, Any] = {"tables": ["padre", "suelta"], "max_parallel_tables": 4}
    with_snapshot = bench.dump(tmp_path / "a", read_consistency="snapshot", **options).plan()
    without = bench.dump(tmp_path / "b", **options).plan()
    codes = [(w.code, w.table) for w in with_snapshot.warnings if w.code.startswith("CONSISTENT")]
    assert codes == [("CONSISTENT_READ_SERIALIZED", None), ("CONSISTENT_READ_NON_TRANSACTIONAL", "suelta")]
    assert with_snapshot.fingerprint() == without.fingerprint()


def test_same_server(snapshot_bench: Bench, tmp_path: Path) -> None:
    """Origen y destino en la misma base (SQL Server, PostgreSQL): vaciar y desactivar constraints no tumba la foto."""
    bench = snapshot_bench
    if bench.key not in ("mssql", "postgresql"):
        pytest.skip("solo donde hay varios schemas en una base")
    if bench.key == "mssql":
        bench.execute("source", "CREATE SCHEMA copia")
        bench.execute(
            "source",
            "CREATE TABLE copia.padre (id INT NOT NULL PRIMARY KEY, v INT)",
            "CREATE TABLE copia.hija (id INT NOT NULL PRIMARY KEY, padre_id INT REFERENCES copia.padre (id))",
        )
        config = {"source_schema": "dbo", "target_schema": "copia"}
        target = bench.source
        check = "copia.hija"
    else:
        config = {"source_schema": bench.source_schema, "target_schema": bench.target_schema}
        target, check = bench.source, bench.name("target", "hija")
    dump = DumpOrchestrator(
        DumpConfig(source_engine=bench.source, target_engine=target, output_dir=tmp_path, tables=["padre", "hija"],
                   read_consistency="snapshot", truncate_target=True, server_side_copy="auto", **config)  # type: ignore[arg-type]
    )  # fmt: skip
    result = dump.run(on_progress=_after_first_table(bench.write))
    assert [(r.status, r.error_msg, r.server_copy) for r in result.table_results] == [
        ("success", "", "consistent_read")
    ] * 2
    with bench.source.connect() as conn:
        assert list(conn.execute(text(f"SELECT id FROM {check} ORDER BY id")).scalars()) == INITIAL


def test_postgresql_idle_timeout_does_not_kill_the_snapshot(snapshot_bench: Bench, tmp_path: Path) -> None:
    """La conexión que guarda la foto no hace nada durante la carga: el tiempo máximo de inactividad no la cierra."""
    bench = snapshot_bench
    if bench.key != "postgresql":
        pytest.skip("solo PostgreSQL")
    timeout = {"options": "-c idle_in_transaction_session_timeout=3000"}
    impatient = create_engine(bench.source.url, connect_args=timeout)
    bench.extra.append(bench.source)
    bench.source = impatient
    result = bench.dump(tmp_path / "out", read_consistency="snapshot").run(
        on_progress=_after_first_table(lambda: time.sleep(4))
    )
    assert [(r.status, r.error_msg) for r in result.table_results] == [("success", "")] * 2


def test_postgresql_truncate_waits_for_the_snapshot(snapshot_bench: Bench, tmp_path: Path) -> None:
    """Sin el bloqueo ``ACCESS SHARE``, un ``TRUNCATE`` del origen dejaría la tabla vacía dentro de la foto."""
    bench = snapshot_bench
    if bench.key != "postgresql":
        pytest.skip("solo PostgreSQL")
    blocked: list[str] = []

    def truncate() -> None:
        try:
            bench.execute("source", "SET LOCAL lock_timeout = '300ms'", f"TRUNCATE {bench.name('source', 'hija')}")
        except DatabaseError as exc:
            blocked.append(str(exc))

    bench.dump(tmp_path / "out", read_consistency="snapshot").run(on_progress=_after_first_table(truncate))
    assert len(blocked) == 1
    assert bench.rows("target", "hija") == INITIAL


def test_snapshot_survives_an_autocommit_engine(snapshot_bench: Bench, tmp_path: Path) -> None:
    """Un engine en ``AUTOCOMMIT`` cerraría la transacción de la foto tras cada sentencia, sin error."""
    bench = snapshot_bench
    bench.extra.append(bench.source)
    bench.source = create_engine(bench.source.url, isolation_level="AUTOCOMMIT")
    result = bench.dump(tmp_path / "out", read_consistency="snapshot").run(on_progress=_after_first_table(bench.write))
    assert [(r.status, r.error_msg) for r in result.table_results] == [("success", "")] * 2
    assert bench.rows("target", "hija") == INITIAL
