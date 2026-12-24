"""Volcado 9.6.0 en motores reales: mismo servidor, copia entre bases, tabla sobre sí misma, vaciado y constraints.

Un caso por motor con ``UTIL_BBDD_TEST_<MOTOR>_URL``. Cada uno crea dos espacios propios (schemas en PostgreSQL, bases de
datos en MySQL/MariaDB y SQL Server, usuarios en Oracle) con la **misma** tabla y distinto contenido, y los borra al
terminar: si la copia dentro del servidor leyera la tabla equivocada, el destino se quedaría con sus propias filas.
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from util_bbdd.dump import DumpConfig, DumpOrchestrator
from util_bbdd.dump._same_server import same_server
from util_bbdd.exceptions import DumpError

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]

ENGINES = ["postgresql", "mysql", "mariadb", "mssql", "oracle"]


def _url(key: str) -> Any:
    raw = os.environ.get(f"UTIL_BBDD_TEST_{key.upper()}_URL")
    if not raw:
        pytest.skip(f"sin UTIL_BBDD_TEST_{key.upper()}_URL")
    return make_url(raw)


@dataclass
class Pair:
    key: str
    admin: Engine
    source: Engine
    target: Engine
    source_schema: str | None
    target_schema: str | None

    def run(self, tmp_path: Path, **kw: Any) -> Any:
        return self.dump(tmp_path, **kw).run()

    def dump(self, tmp_path: Path, **kw: Any) -> DumpOrchestrator:
        out = tmp_path / uuid.uuid4().hex[:6]
        out.mkdir()
        options: dict[str, Any] = {"truncate_target": True, "server_side_copy": "auto", **kw}
        return DumpOrchestrator(
            DumpConfig(source_engine=self.source, target_engine=self.target, source_schema=self.source_schema,
                       target_schema=self.target_schema, output_dir=out, **options)
        )  # fmt: skip

    def name(self, side: str, table: str) -> str:
        schema = getattr(self, f"{side}_schema")
        return f"{schema}.{table}" if schema else table

    def execute(self, side: str, *statements: str) -> None:
        with getattr(self, side).begin() as conn:
            for statement in statements:
                conn.execute(text(statement))

    def rows(self, side: str, table: str = "padre") -> list[int]:
        with getattr(self, side).connect() as conn:
            query = f"SELECT id FROM {self.name(side, table)} ORDER BY id"
            return [int(v) for v in conn.execute(text(query)).scalars()]


def _statement(engine: Engine, sql: str) -> None:
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(sql))


@pytest.fixture(params=ENGINES)
def pair(request: pytest.FixtureRequest) -> Iterator[Pair]:
    key, url = request.param, _url(request.param)
    tag = uuid.uuid4().hex[:8]
    names = (f"zz_ss_a_{tag}", f"zz_ss_b_{tag}")
    admin = create_engine(url)
    engines: list[Engine] = []
    schemas: tuple[str | None, str | None] = (None, None)
    drop = "DROP DATABASE {}"
    if key == "postgresql":
        create, drop, schemas = "CREATE SCHEMA {}", "DROP SCHEMA {} CASCADE", names
    elif key == "oracle":
        secret = f"P{uuid.uuid4().hex[:20]}"
        create = f'CREATE USER {{}} IDENTIFIED BY "{secret}" QUOTA UNLIMITED ON USERS'
        drop, schemas = "DROP USER {} CASCADE", names
    else:
        create = "CREATE DATABASE {}"
    for name in names:
        _statement(admin, create.format(name))
        engines.append(create_engine(url if schemas[0] else url.set(database=name)))
    current = Pair(key, admin, engines[0], engines[1], *schemas)
    try:
        for side in ("source", "target"):
            padre, hija = current.name(side, "padre"), current.name(side, "hija")
            current.execute(
                side,
                f"CREATE TABLE {padre} (id INT PRIMARY KEY)",
                f"CREATE TABLE {hija} (id INT PRIMARY KEY, padre_id INT, "
                f"CONSTRAINT fk_{side}_{tag} FOREIGN KEY (padre_id) REFERENCES {padre} (id))",
            )
        current.execute("source", *(f"INSERT INTO {current.name('source', 'padre')} VALUES ({i})" for i in (1, 2, 3)))
        current.execute("target", f"INSERT INTO {current.name('target', 'padre')} VALUES (99)")
        yield current
    finally:
        for engine in engines:
            engine.dispose()
        for name in names:
            if key == "mssql":
                _statement(admin, f"ALTER DATABASE {name} SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
            _statement(admin, drop.format(name))
        admin.dispose()


def test_copy_reads_the_source_and_not_the_table_of_the_same_name(pair: Pair, tmp_path: Path) -> None:
    result = pair.run(tmp_path)
    assert {r.table_name: (r.status, r.server_copy, r.row_difference) for r in result.table_results} == {
        "padre": ("success", "applied", 0),
        "hija": ("success", "applied", 0),
    }
    assert (pair.rows("source"), pair.rows("target")) == ([1, 2, 3], [1, 2, 3])


@pytest.mark.parametrize("step", ["plan", "run"])
def test_a_table_onto_itself_is_rejected_before_emptying(pair: Pair, tmp_path: Path, step: str) -> None:
    again = create_engine(pair.source.url)  # otra conexión al mismo sitio
    onto = Pair(pair.key, pair.admin, pair.source, again, pair.source_schema, pair.source_schema)
    try:
        with pytest.raises(DumpError) as info:
            getattr(onto.dump(tmp_path), step)()
        assert info.value.code == "DUMP_SAME_SOURCE_AND_TARGET"
        assert onto.rows("source") == [1, 2, 3]
    finally:
        again.dispose()


def _probe_url(key: str) -> Any:
    """Con el dialecto ``mysql`` para las dos variantes: ``mariadb`` no se conecta a un servidor MySQL."""
    return _url(key).set(drivername="mysql+pymysql") if key in ("mysql", "mariadb") else _url(key)


def _other_server(key: str) -> Engine:
    """Un sitio desde el que el destino no ve las tablas del origen."""
    if key in ("mysql", "mariadb"):  # el otro servidor de la familia, con el mismo dialecto
        return create_engine(_probe_url("mariadb" if key == "mysql" else "mysql"))
    if key == "postgresql":
        return create_engine(_url(key).set(database="template1"))
    if key == "oracle":
        raw = os.environ.get("UTIL_BBDD_TEST_ORACLE_OTHER_URL")  # otro contenedor u otra base
        if not raw:
            pytest.skip("sin UTIL_BBDD_TEST_ORACLE_OTHER_URL")
        return create_engine(raw)
    pytest.skip("con una sola instancia no hay otra")


@pytest.mark.parametrize("key", ENGINES)
def test_same_server_probe(key: str) -> None:
    one, again = create_engine(_probe_url(key)), create_engine(_probe_url(key))
    try:
        assert same_server(one, again)
        other = _other_server(key)
        try:
            with other.connect():
                pass
            assert not same_server(one, other)
            assert not same_server(other, one)
        finally:
            other.dispose()
    finally:
        one.dispose()
        again.dispose()


def test_children_left_out(pair: Pair, tmp_path: Path) -> None:
    """D-3 y D-4: aviso con las hijas de fuera; si el motor no deja vaciar, la tabla no se carga."""
    padre, hija = pair.name("target", "padre"), pair.name("target", "hija")
    pair.execute("target", f"INSERT INTO {hija} VALUES (1, 99)")
    orchestrator = pair.dump(tmp_path, tables=["padre"])
    warnings = [w for w in orchestrator.plan().warnings if w.code == "TRUNCATE_OUTSIDE_CHILDREN"]
    assert [w.table for w in warnings] == ["padre"]
    assert "hija" in warnings[0].message.lower()

    (table,) = orchestrator.run().table_results
    if pair.key in ("mysql", "mariadb"):  # las FK están desactivadas en la sesión: huérfana, como dice el aviso
        assert (table.status, pair.rows("target")) == ("success", [1, 2, 3])
    else:
        assert table.status == "error", padre
        assert "No se pudo vaciar" in table.error_msg
        assert pair.rows("target") == [99]
    assert pair.rows("target", "hija") == [1]


@pytest.mark.parametrize("rule", ["CASCADE", "SET NULL"])
@pytest.mark.parametrize("filled", [True, False])
def test_children_left_out_are_not_changed(pair: Pair, tmp_path: Path, rule: str, filled: bool) -> None:
    """DP-1 (10.1.0): el DELETE de vaciado borraba o modificaba las filas de una hija que no se vuelca."""
    padre, extra = pair.name("target", "padre"), pair.name("target", "extra")
    pair.execute(
        "target",
        f"CREATE TABLE {extra} (id INT PRIMARY KEY, padre_id INT, "
        f"CONSTRAINT fk_x_{uuid.uuid4().hex[:8]} FOREIGN KEY (padre_id) REFERENCES {padre} (id) ON DELETE {rule})",
    )
    if filled:
        pair.execute("target", f"INSERT INTO {extra} VALUES (1, 99)")
    (table,) = pair.run(tmp_path, tables=["padre"]).table_results
    with pair.target.connect() as conn:
        rows = [tuple(row) for row in conn.execute(text(f"SELECT id, padre_id FROM {extra}"))]
    assert rows == ([(1, 99)] if filled else [])
    if pair.key in ("mssql", "oracle"):
        assert table.status == ("error" if filled else "success")
        assert pair.rows("target") == ([99] if filled else [1, 2, 3])
        assert not filled or f"extra (on delete {rule.lower()})" in table.error_msg.lower()


@pytest.mark.parametrize("pair", ["mariadb"], indirect=True)
def test_same_table_through_mysql_and_mariadb(pair: Pair, tmp_path: Path) -> None:
    """DP-3 (10.1.0): con un dialecto en cada lado no se detectaba, y el origen quedaba vacío."""
    source = create_engine(pair.source.url.set(drivername="mysql+pymysql"))
    again = create_engine(pair.source.url)
    try:
        for one, other in ((source, again), (again, source)):
            with pytest.raises(DumpError) as info:
                Pair(pair.key, pair.admin, one, other, None, None).run(tmp_path)
            assert info.value.code == "DUMP_SAME_SOURCE_AND_TARGET"
        assert pair.rows("source") == [1, 2, 3]
    finally:
        source.dispose()
        again.dispose()


def _states(pair: Pair) -> list[tuple[Any, ...]]:
    sql = {
        "postgresql": "SELECT convalidated, (SELECT count(*) FROM pg_trigger WHERE tgenabled <> 'O' AND tgrelid = conrelid) "
        "FROM pg_constraint WHERE contype = 'f' AND connamespace = CAST(:schema AS regnamespace)",
        "mssql": "SELECT is_disabled, is_not_trusted FROM sys.foreign_keys",
        "oracle": "SELECT status, validated FROM all_constraints WHERE constraint_type = 'R' AND owner = UPPER(:schema)",
    }[pair.key]
    with pair.target.connect() as conn:
        params = {} if pair.key == "mssql" else {"schema": pair.target_schema}
        return [tuple(r) for r in conn.execute(text(sql), params)]


@pytest.mark.parametrize("state", ["unvalidated", "disabled"])
def test_constraints_come_back_as_they_were(pair: Pair, tmp_path: Path, state: str) -> None:
    """D-5: una FK desactivada o sin validar antes del volcado sigue igual después, sin contar como fallo."""
    if pair.key in ("mysql", "mariadb"):
        pytest.skip("sin estado por constraint")
    hija = pair.name("target", "hija")
    with pair.target.connect() as conn:
        if pair.key == "mssql":
            fk = conn.execute(text("SELECT name FROM sys.foreign_keys")).scalar()
        elif pair.key == "oracle":
            query = "SELECT constraint_name FROM all_constraints WHERE constraint_type = 'R' AND owner = UPPER(:s)"
            fk = conn.execute(text(query), {"s": pair.target_schema}).scalar()
        else:
            query = "SELECT conname FROM pg_constraint WHERE contype = 'f' AND connamespace = CAST(:s AS regnamespace)"
            fk = conn.execute(text(query), {"s": pair.target_schema}).scalar()
    if pair.key == "postgresql":
        padre = pair.name("target", "padre")
        ready = [f"ALTER TABLE {hija} DISABLE TRIGGER ALL"]
        if state == "unvalidated":
            ready = [
                f"ALTER TABLE {hija} DROP CONSTRAINT {fk}",
                f"ALTER TABLE {hija} ADD CONSTRAINT {fk} FOREIGN KEY (padre_id) REFERENCES {padre} (id) NOT VALID",
            ]
    elif pair.key == "mssql":
        ready = [f"ALTER TABLE {hija} NOCHECK CONSTRAINT {fk}"]
        if state == "unvalidated":
            ready.append(f"ALTER TABLE {hija} WITH NOCHECK CHECK CONSTRAINT {fk}")
    else:
        mode = "DISABLE" if state == "disabled" else "ENABLE NOVALIDATE"
        ready = [f"ALTER TABLE {hija} MODIFY CONSTRAINT {fk} {mode}"]
    pair.execute("target", *ready)
    before = _states(pair)
    # Una huérfana en el origen: validar la FK fallaría
    pair.execute("source", f"INSERT INTO {pair.name('source', 'hija')} VALUES (1, 1)")

    result = pair.run(tmp_path)

    assert _states(pair) == before
    assert "failed" not in [r.status for r in result.constraint_results]
    if state == "unvalidated":
        assert "unverified" in [r.status for r in result.constraint_results]
    assert pair.rows("target", "hija") == [1]


def test_names_that_differ_only_in_case(tmp_path: Path) -> None:
    """D-7, en PostgreSQL: cada tabla va a la de su mismo nombre; si solo hay una para las dos, error al planificar."""
    engine = create_engine(_url("postgresql"))
    tag = uuid.uuid4().hex[:8]
    src, dst = f"zz_cs_a_{tag}", f"zz_cs_b_{tag}"
    pair = Pair("postgresql", engine, engine, engine, src, dst)
    try:
        for schema, base in ((src, 1), (dst, 50)):
            _statement(engine, f"CREATE SCHEMA {schema}")
            for offset, table in enumerate(('"Foo"', "foo")):
                pair.execute("source", f"CREATE TABLE {schema}.{table} (id INT)",
                             f"INSERT INTO {schema}.{table} VALUES ({base + offset})")  # fmt: skip
        pair.run(tmp_path)
        assert (pair.rows("target", '"Foo"'), pair.rows("target", "foo")) == ([1], [2])

        pair.execute("target", f'DROP TABLE {dst}."Foo"')
        with pytest.raises(DumpError) as info:
            pair.dump(tmp_path).plan()
        assert info.value.code == "DUMP_TARGET_COLLISION"
    finally:
        for schema in (src, dst):
            _statement(engine, f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        engine.dispose()
