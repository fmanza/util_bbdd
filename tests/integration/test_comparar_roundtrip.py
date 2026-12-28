"""Ida y vuelta de ``SchemaComparator`` + ``SqlDiffReporter`` en los cinco motores (9.8.0).

Crea un origen y un destino que difieren en todo lo que se compara, aplica al destino el script generado y vuelve a
comparar: no debe quedar ninguna diferencia, y lo que no cambiaba (identidad, ``DEFAULT``, comentarios, intercalación)
tiene que seguir ahí. También: dos esquemas creados con el mismo DDL no tienen diferencias, y cada una de las siete
diferencias que la 9.7.0 no veía se detecta por separado.

Cada motor se salta sin su ``UTIL_BBDD_TEST_*_URL`` (Oracle, sin ``UTIL_BBDD_TEST_ORACLE_ADMIN_URL``: hacen falta dos
usuarios). Crea y borra las bases o schemas ``zz_util_bbdd_rt_a`` y ``zz_util_bbdd_rt_b``.
"""

from __future__ import annotations

import os
import re

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.pool import NullPool

from util_bbdd.comparar import SchemaComparator, SchemaDiff
from util_bbdd.comparar.reporters import SqlDiffReporter

pytestmark = pytest.mark.integration

A, B = "zz_util_bbdd_rt_a", "zz_util_bbdd_rt_b"
ENGINES = {
    "mysql": "UTIL_BBDD_TEST_MYSQL_URL",
    "mariadb": "UTIL_BBDD_TEST_MARIADB_URL",
    "postgresql": "UTIL_BBDD_TEST_POSTGRESQL_URL",
    "sqlserver": "UTIL_BBDD_TEST_MSSQL_URL",
    "oracle": "UTIL_BBDD_TEST_ORACLE_ADMIN_URL",
}
MY = ("mysql", "mariadb")


def _drop(engine: str, space: str) -> str:
    return {
        "postgresql": f"DROP SCHEMA IF EXISTS {space} CASCADE",
        "sqlserver": f"IF DB_ID('{space}') IS NOT NULL BEGIN "
        f"ALTER DATABASE {space} SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE {space} END",
        "oracle": f"BEGIN EXECUTE IMMEDIATE 'DROP USER {space} CASCADE'; "
        "EXCEPTION WHEN OTHERS THEN IF SQLCODE != -1918 THEN RAISE; END IF; END;",
    }.get(engine, f"DROP DATABASE IF EXISTS {space}")


def _create(engine: str, space: str, password: str) -> list[str]:
    if engine == "postgresql":
        return [f"CREATE SCHEMA {space}"]
    if engine == "oracle":
        return [
            f'CREATE USER {space} IDENTIFIED BY "{password}" QUOTA UNLIMITED ON USERS',
            f"GRANT CREATE SESSION, CREATE TABLE, CREATE VIEW, CREATE PROCEDURE, CREATE SEQUENCE TO {space}",
        ]
    return [f"CREATE DATABASE {space}"]


def _space_engine(engine: str, url: URL, space: str) -> Engine:
    if engine == "postgresql":
        return create_engine(url, poolclass=NullPool, connect_args={"options": f"-csearch_path={space}"})
    if engine == "oracle":
        return create_engine(url.set(username=space), poolclass=NullPool)
    return create_engine(url.set(database=space), poolclass=NullPool)


class Bench:
    """Los dos esquemas de un motor, vacíos al empezar cada prueba."""

    def __init__(self, engine: str) -> None:
        self.engine = engine
        self.url = make_url(os.environ[ENGINES[engine]])
        self.admin = create_engine(self.url, isolation_level="AUTOCOMMIT")
        self.sides: dict[str, Engine] = {}

    def reset(self) -> None:
        self.close()
        with self.admin.connect() as conn:
            for space in (A, B):
                conn.exec_driver_sql(_drop(self.engine, space))
                for sql in _create(self.engine, space, self.url.password or ""):
                    conn.exec_driver_sql(sql)
        self.sides = {space: _space_engine(self.engine, self.url, space) for space in (A, B)}

    def close(self) -> None:
        for side in self.sides.values():
            side.dispose()

    def drop(self) -> None:
        self.close()
        with self.admin.connect() as conn:
            for space in (A, B):
                conn.exec_driver_sql(_drop(self.engine, space))
        self.admin.dispose()

    def run(self, space: str, statements: list[str]) -> None:
        with self.sides[space].connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            for sql in statements:
                try:
                    conn.exec_driver_sql(sql.replace("%", "%%") if self.engine in MY else sql)
                except Exception as exc:
                    raise AssertionError(f"{exc}\n--- sentencia ---\n{sql}") from exc

    def compare(self, *, routines: bool = False) -> SchemaDiff:
        schemas: dict[str, Any] = {"source_schema": A, "target_schema": B} if self.engine == "postgresql" else {}
        return SchemaComparator().compare(
            inspect(self.sides[A]), inspect(self.sides[B]), include_routines=routines, **schemas
        )

    def script(self, diff: SchemaDiff, path: Path) -> str:
        reporter = SqlDiffReporter(
            dialect=self.engine,  # type: ignore[arg-type]
            source_inspector=inspect(self.sides[A]),
            source_schema=A if self.engine == "postgresql" else None,
        )
        reporter.render(diff, path)
        return path.read_text(encoding="utf-8")


@pytest.fixture(scope="module", params=list(ENGINES))
def _bench(request: pytest.FixtureRequest) -> Iterator[Bench]:
    if not os.environ.get(ENGINES[request.param]):
        pytest.skip(f"{ENGINES[request.param]} no definida")
    bench = Bench(request.param)
    try:
        yield bench
    finally:
        bench.drop()


@pytest.fixture
def bench(_bench: Bench) -> Bench:
    _bench.reset()
    return _bench


def split_script(engine: str, script: str) -> list[str]:
    """Sentencias del script como las separa el cliente de cada motor (``sqlcmd``, ``mysql``, ``SQL*Plus``)."""
    lines = [line for line in script.splitlines() if not line.startswith("--")]
    statements: list[str] = []
    current: list[str] = []
    delimiter = ";"
    for line in lines:
        if engine == "sqlserver":
            if line.strip() == "GO":
                statements.append("\n".join(current))
                current = []
            else:
                current.append(line)
            continue
        if engine in MY and line.startswith("DELIMITER "):
            delimiter = line.split()[1]
            continue
        plsql = engine == "oracle" and re.match(r"\s*CREATE.*(FUNCTION|PROCEDURE|PACKAGE)", "\n".join(current) or line)
        if plsql and line.strip() == "/":
            statements.append("\n".join(current))
            current = []
            continue
        code = re.sub(r";  -- .*$", ";", line)  # comentario que añade el generador
        if not plsql and code.endswith(delimiter):
            statements.append("\n".join([*current, code[: -len(delimiter)]]))
            current = []
        else:
            current.append(line)
    statements.append("\n".join(current))
    return [s for s in statements if s.strip()]


# ─── Esquemas que difieren en todo ───────────────────────────────────────────

ID = {
    "mysql": "INT NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'clave'",
    "mariadb": "INT NOT NULL AUTO_INCREMENT PRIMARY KEY COMMENT 'clave'",
    "postgresql": "INTEGER GENERATED ALWAYS AS IDENTITY (START WITH 100 INCREMENT BY 5) PRIMARY KEY",
    "sqlserver": "INT IDENTITY(100,5) NOT NULL PRIMARY KEY",
    "oracle": "NUMBER(10) GENERATED ALWAYS AS IDENTITY (START WITH 100 INCREMENT BY 5) PRIMARY KEY",
}
TEXT = {"oracle": "VARCHAR2({n} CHAR)"}
NEW_COMMENT = "nuevo ''texto''"
COLLATE = {
    "mysql": " CHARACTER SET utf8mb4 COLLATE utf8mb4_bin",
    "mariadb": " CHARACTER SET utf8mb4 COLLATE utf8mb4_bin",
    "postgresql": ' COLLATE "C"',
    "sqlserver": " COLLATE Latin1_General_BIN2",
    "oracle": "",
}
GENERATED = {
    "mysql": "INT GENERATED ALWAYS AS ({e}) STORED",
    "mariadb": "INT GENERATED ALWAYS AS ({e}) STORED",
    "postgresql": "INT GENERATED ALWAYS AS ({e}) STORED",
    "sqlserver": "AS ({e}) PERSISTED",
    "oracle": "NUMBER GENERATED ALWAYS AS ({e}) VIRTUAL",
}


def _schema(engine: str, *, source: bool) -> list[str]:
    """DDL de un lado; ``source`` elige la variante de lo que cambia."""

    def pick(a: str, b: str) -> str:
        return a if source else b

    def varchar(n: int) -> str:
        return TEXT.get(engine, "VARCHAR({n})").format(n=n)

    integer = "NUMBER(10)" if engine == "oracle" else "INT"
    my = engine in MY
    default = pick("DEFAULT 'it''s a'", "DEFAULT 'b'")
    comment = f" COMMENT '{pick(NEW_COMMENT, 'viejo')}'" if my else ""
    kept = " COMMENT 'se queda'" if my else ""
    touched = (
        f", tocado TIMESTAMP NULL DEFAULT CURRENT_TIMESTAMP{pick(' ON UPDATE CURRENT_TIMESTAMP', '')}{kept}"
        if my
        else ""
    )
    kind = f", estado ENUM('a','b'{pick(",'c'", '')}) NOT NULL DEFAULT 'a'{kept}" if my else ""
    ddl = [
        f"CREATE TABLE padre (id {ID[engine]}, codigo {varchar(20)} NOT NULL)",
        # nombre: cambian a la vez tipo, nulabilidad, DEFAULT y comentario; conserva la intercalación
        f"CREATE TABLE datos (id {ID[engine]}, "
        f"nombre {varchar(int(pick('80', '40')))}{COLLATE[engine]} {default}{pick(' NOT NULL', '')}{comment}, "
        f"solo_tipo {varchar(int(pick('60', '30')))}{COLLATE[engine]} DEFAULT 'z' NOT NULL{kept}, "
        f"cantidad {integer} DEFAULT 1 NOT NULL{kept}, padre_id {integer}, otro_id {integer}, "
        f"doble {GENERATED[engine].format(e=f'cantidad * {pick("2", "3")}')}"
        f"{touched}{kind}{pick(f', nueva {integer} DEFAULT 7 NOT NULL', f', vieja {integer} DEFAULT 3')}, "
        f"CONSTRAINT ck_cantidad CHECK (cantidad {pick('>= 0', '> 0')}), "
        f"CONSTRAINT {pick('ck_nuevo', 'ck_viejo')} CHECK (cantidad < 1000))",
        f"CREATE INDEX ix_orden ON datos (cantidad{pick(' DESC', '')}, padre_id)",
        f"CREATE UNIQUE INDEX uq_padre ON padre (codigo{pick(', id', '')})",
        "ALTER TABLE datos ADD CONSTRAINT fk_padre FOREIGN KEY (padre_id) REFERENCES padre (id)"
        + pick(" ON DELETE CASCADE", ""),
    ]
    if engine != "mariadb":  # MariaDB no tiene índices de expresión
        if engine != "sqlserver":
            fn = pick("lower", "upper")
            expression = f"({fn}(solo_tipo))" if engine == "mysql" else f"{fn}(solo_tipo)"
            table = "textos"
            ddl.append(f"CREATE TABLE {table} (id {ID[engine]}, solo_tipo {varchar(30)})")
            ddl.append(f"CREATE INDEX ix_expr ON {table} ({expression})")
        if engine in ("postgresql", "sqlserver"):
            ddl.append(f"CREATE INDEX ix_parcial ON datos (otro_id) WHERE otro_id > {pick('5', '6')}")
    if source:
        actions = " ON DELETE SET NULL" + (" ON UPDATE CASCADE" if engine not in ("oracle", "sqlserver") else "")
        ddl += [
            f"CREATE TABLE nueva_t (id {ID[engine]}, a {varchar(10)}{COLLATE[engine]} DEFAULT 'q' NOT NULL{kept}, "
            f"n {integer}, g {GENERATED[engine].format(e='n + 1')}, padre_id {integer}, "
            f"CONSTRAINT ck_nueva CHECK (n > 5), CHECK (n < 99), "
            f"CONSTRAINT fk_nueva FOREIGN KEY (padre_id) REFERENCES padre (id){actions})",
            "CREATE INDEX ix_nueva ON nueva_t (a DESC, n)",
        ]
    else:
        ddl += [  # se eliminan: una referencia a la otra, y datos a la primera
            f"CREATE TABLE a_vieja (id {ID[engine]})",
            f"CREATE TABLE b_vieja (id {ID[engine]}, a_id {integer}, "
            "CONSTRAINT fk_vieja FOREIGN KEY (a_id) REFERENCES a_vieja (id))",
            "ALTER TABLE datos ADD CONSTRAINT fk_a_vieja FOREIGN KEY (otro_id) REFERENCES a_vieja (id)",
        ]
    if engine in ("postgresql", "oracle"):
        ddl += [
            f"COMMENT ON COLUMN datos.nombre IS '{pick(NEW_COMMENT, 'viejo')}'",
            "COMMENT ON COLUMN datos.solo_tipo IS 'se queda'",
            f"COMMENT ON TABLE datos IS '{pick('tabla 1', 'tabla 2')}'",
        ]
        if source:
            ddl.append("COMMENT ON COLUMN nueva_t.a IS 'comentario ''nuevo'''")
    literal = pick("A  b; -- x", "a  b; -- x")
    ddl.append(f"CREATE VIEW v_texto (uno, dos) AS SELECT id, '{literal}' FROM padre")
    if source:
        ddl.append("CREATE VIEW v_nueva AS SELECT id AS k FROM padre")
    ddl.append(_routine(engine, pick("1", "2")))
    return ddl


def _routine(engine: str, n: str) -> str:
    body = f"/* No tocar: 'Texto' */ RETURN a + {n};"
    return {
        "postgresql": f"CREATE FUNCTION f_suma(a integer) RETURNS integer LANGUAGE plpgsql IMMUTABLE STRICT AS "
        f"$$BEGIN {body} END;$$",
        "sqlserver": f"CREATE FUNCTION f_suma(@a INT) RETURNS INT AS BEGIN {body.replace(' a ', ' @a ')} END",
        "oracle": f"CREATE FUNCTION f_suma(a NUMBER) RETURN NUMBER IS BEGIN {body} END;",
    }.get(engine, f"CREATE FUNCTION f_suma(a INT) RETURNS INT DETERMINISTIC BEGIN {body} END")


def _summary(diff: SchemaDiff) -> list[object]:
    """Diferencias de un diff, para el mensaje de error."""
    return [
        [t.table_name, t.status, *t.column_diffs, *t.constraint_diffs, *t.index_diffs, *t.fk_diffs, *t.comment_diffs]
        for t in diff.table_diffs
    ] + [*diff.view_diffs, *diff.routine_diffs]


def test_same_ddl_has_no_differences(bench: Bench) -> None:
    for space in (A, B):
        bench.run(space, _schema(bench.engine, source=True))
    diff = bench.compare()
    assert not diff.has_differences, _summary(diff)
    assert diff.not_compared == ()


def test_script_leaves_no_differences(bench: Bench, tmp_path: Path) -> None:
    bench.run(A, _schema(bench.engine, source=True))
    bench.run(B, _schema(bench.engine, source=False))
    diff = bench.compare()
    assert diff.has_differences
    script = bench.script(diff, tmp_path / "diff.sql")

    try:
        bench.run(B, split_script(bench.engine, script))
    except AssertionError as exc:
        pytest.fail(f"{exc}\n=== script ===\n{script}")

    after = bench.compare()
    assert not after.has_differences, f"{_summary(after)}\n=== script ===\n{script}"
    _assert_kept(bench)


def _assert_kept(bench: Bench) -> None:
    """Lo que no se compara (la identidad) también tiene que seguir en las columnas modificadas y nuevas."""
    source, target = (inspect(bench.sides[space]) for space in (A, B))
    schemas = (A, B) if bench.engine == "postgresql" else (None, None)
    for table in ("datos", "nueva_t"):
        for left, right in zip(
            sorted(source.get_columns(table, schema=schemas[0]), key=lambda c: c["name"]),
            sorted(target.get_columns(table, schema=schemas[1]), key=lambda c: c["name"]),
            strict=True,
        ):
            assert bool(left.get("autoincrement")) == bool(right.get("autoincrement")), left["name"]
            keys = ("start", "increment", "always")
            identities = [{k: (c.get("identity") or {}).get(k) for k in keys} for c in (left, right)]
            assert identities[0] == identities[1], left["name"]


# ─── Las siete diferencias que la 9.7.0 no veía ──────────────────────────────

ALL = tuple(ENGINES)
T = "CREATE TABLE t (a INT NOT NULL, b INT NOT NULL, c VARCHAR(20)"
CASES: dict[str, tuple[tuple[str, ...], list[str], str]] = {
    "orden_pk": (ALL, [T + ", PRIMARY KEY ({x}))"], "a, b|b, a"),
    "on_delete": (
        ALL,
        ["CREATE TABLE p (id INT PRIMARY KEY)", T + ", CONSTRAINT fk_t FOREIGN KEY (a) REFERENCES p (id){x})"],
        " ON DELETE CASCADE|",
    ),
    "check": (ALL, [T + ", CONSTRAINT ck_t CHECK (a > {x}))"], "1|2"),
    "indice_expresion": (
        ("mysql", "postgresql", "oracle"),
        [T + ")", "CREATE INDEX ix_t ON t (({x}(c)))"],
        "lower|upper",
    ),
    "predicado": (("postgresql", "sqlserver"), [T + ")", "CREATE INDEX ix_t ON t (a) WHERE a > {x}"], "1|2"),
    "generada": (ALL, [], "a + 1|a + 2"),
    "literal_vista": (ALL, [T + ")", "CREATE VIEW v AS SELECT a, '{x}' AS k FROM t"], "A|a"),
}


@pytest.mark.parametrize("case", CASES)
def test_difference_is_detected(bench: Bench, case: str) -> None:
    engines, ddl, values = CASES[case]
    if bench.engine not in engines:
        pytest.skip(f"{bench.engine} no lo tiene")
    if case == "generada":
        ddl = [T + ", g " + GENERATED[bench.engine].replace("{e}", "{x}") + ")"]
    for space, value in zip((A, B), values.split("|"), strict=True):
        bench.run(space, [sql.replace("{x}", value) for sql in ddl])
    diff = bench.compare()
    assert diff.total_leaf_differences == 1, _summary(diff)


# ─── Textos, nombres con schema y claves a otro schema (10.7.0) ──────────────

EXTERNAL = "zz_util_bbdd_rt_c"
CONCAT = {
    "mysql": "concat(h, {t})",
    "mariadb": "concat(h, {t})",
    "postgresql": "h || {t}",
    "sqlserver": "h + {t}",
    "oracle": "h || {t}",
}


@pytest.fixture
def external(bench: Bench) -> Iterator[str]:
    """Otro schema con una tabla ``clientes``, a la que pueden apuntar los dos lados."""
    table = "CREATE TABLE {}.clientes (id INT PRIMARY KEY)"
    if bench.engine == "sqlserver":  # una clave no puede ir a otra base: un schema en cada una
        for space in (A, B):
            bench.run(space, [f"CREATE SCHEMA {EXTERNAL}", table.format(EXTERNAL)])
        yield EXTERNAL
        return
    ddl = [*_create(bench.engine, EXTERNAL, bench.url.password or ""), table.format(EXTERNAL)]
    if bench.engine == "oracle":
        ddl.append(f"GRANT REFERENCES ON {EXTERNAL}.clientes TO {A}, {B}")
    with bench.admin.connect() as conn:
        for sql in (_drop(bench.engine, EXTERNAL), *ddl):
            conn.exec_driver_sql(sql)
    try:
        yield EXTERNAL
    finally:
        bench.close()
        with bench.admin.connect() as conn:
            if bench.engine != "postgresql":  # sus claves impiden eliminar la base a la que apuntan
                for space in (A, B):
                    conn.exec_driver_sql(_drop(bench.engine, space))
            conn.exec_driver_sql(_drop(bench.engine, EXTERNAL))


def _texts(engine: str, space: str, *, source: bool, clientes: str) -> list[str]:
    """DDL con el nombre del schema dentro de los textos, una función propia y una vista con comentarios."""
    own = "dbo" if engine == "sqlserver" else space
    prefix = f"{own}." if source else ""
    size = TEXT.get(engine, "VARCHAR({n})").format(n=80)
    integer = "NUMBER(10)" if engine == "oracle" else "INT"
    wide = size.replace("80", "200")
    kind = GENERATED[engine].replace("NUMBER", wide).replace("INT ", f"{wide} ")
    end = "\\\\" if engine in MY else "\\"
    texts = [f"'{prefix}it''s C:{end}'", f"'{'Activo' if source else 'ACTIVO'}'"]
    table = (
        f"CREATE TABLE {{name}} (id {integer} NOT NULL, h {size} DEFAULT '{prefix}example.com', "
        f"o {size} DEFAULT 'aviso on update {prefix}A', "
        f"g {kind.format(e=CONCAT[engine].format(t=texts[0]))}, "
        f"CONSTRAINT ck_{{name}} CHECK (h <> {texts[0]} AND h <> {texts[1]}), "
        f"CONSTRAINT fk_{{name}} FOREIGN KEY (id) REFERENCES {{ref}}clientes (id))"
    )
    view = f"CREATE VIEW v /* total as calculado */ AS SELECT id, {texts[1]} AS e FROM t"
    ddl = [
        f"CREATE TABLE clientes (id {integer} NOT NULL PRIMARY KEY)",
        _routine(engine, "1").replace("RETURNS INT AS BEGIN", "RETURNS INT WITH SCHEMABINDING AS BEGIN"),
        table.format(name="t", ref=f"{clientes}." if source else ""),
        view,
    ]
    if engine in ("mysql", "postgresql"):
        text = CONCAT[engine].format(t=texts[1])
        ddl.append(f"CREATE INDEX ix_texto ON t (({text}))")
    if engine in ("postgresql", "sqlserver"):  # el CHECK usa una función que el destino no tiene
        dbo = "dbo." if engine == "sqlserver" else ""
        if source:
            ddl.append(_routine(engine, "1").replace("f_suma", "f_nueva"))
        ddl.append(
            f"CREATE TABLE con_nueva (id INT, CONSTRAINT ck_n CHECK ({f'{dbo}f_nueva(id)' if source else 'id'} > 0))"
        )
    if engine == "sqlserver":
        call = f"dbo.f_suma({'id' if source else 'id + 1'})"
        ddl += [
            f"CREATE TABLE usa (id INT, d INT DEFAULT ({call.replace('id', '1')}), g AS ({call}), "
            f"CONSTRAINT ck_usa CHECK ({call} > 0))",
            f"CREATE VIEW dbo.w WITH SCHEMABINDING /* no se pierde */ AS SELECT {call} AS s FROM dbo.usa",
        ]
    if source:
        ddl.append(table.format(name="nueva_t", ref=f"{clientes}."))
    return ddl


def test_texts_and_schemas_survive_the_script(bench: Bench, external: str, tmp_path: Path) -> None:
    for space in (A, B):
        bench.run(space, _texts(bench.engine, space, source=space == A, clientes=external))
    diff = bench.compare(routines=True)
    changed = next(t for t in diff.table_diffs if t.table_name.lower() == "t")
    assert {c.column_name.lower() for c in changed.column_diffs} == {"h", "o", "g"}, _summary(diff)
    assert [f.source_reference.lower() for f in changed.fk_diffs] == [f"{external}.clientes"]
    assert [f.target_reference.lower() for f in changed.fk_diffs] == ["clientes"]

    script = bench.script(diff, tmp_path / "diff.sql")
    try:
        bench.run(B, split_script(bench.engine, script))
    except AssertionError as exc:
        pytest.fail(f"{exc}\n=== script ===\n{script}")

    after = bench.compare(routines=True)
    assert not after.has_differences, f"{_summary(after)}\n=== script ===\n{script}"


# ─── Orden de las claves foráneas y nombres con comas (11.2.0) ───────────────

_NEW_P = "CREATE TABLE p (id INT PRIMARY KEY, c INT NOT NULL, CONSTRAINT p_c UNIQUE (c))"
_NEW_H = "CREATE TABLE h (id INT PRIMARY KEY, x INT, CONSTRAINT h_fk FOREIGN KEY (x) REFERENCES p (c))"
FK_ORDER: dict[str, tuple[list[str], list[str]]] = {
    "columna añadida después": ([_NEW_P, _NEW_H], ["CREATE TABLE p (id INT PRIMARY KEY)"]),
    "clave única añadida después": ([_NEW_P, _NEW_H], ["CREATE TABLE p (id INT PRIMARY KEY, c INT NOT NULL)"]),
    "su propia clave única": (
        [
            "CREATE TABLE n (id INT PRIMARY KEY, c INT NOT NULL, x INT, CONSTRAINT n_c UNIQUE (c), "
            "CONSTRAINT n_fk FOREIGN KEY (x) REFERENCES n (c))"
        ],
        [],
    ),
    "clave única de otra tabla nueva": ([_NEW_P, _NEW_H], []),
    "dos tablas nuevas en ciclo": (
        [
            "CREATE TABLE a1 (id INT PRIMARY KEY, x INT)",
            "CREATE TABLE b1 (id INT PRIMARY KEY, x INT, CONSTRAINT b1_fk FOREIGN KEY (x) REFERENCES a1 (id))",
            "ALTER TABLE a1 ADD CONSTRAINT a1_fk FOREIGN KEY (x) REFERENCES b1 (id)",
        ],
        [],
    ),
}


@pytest.mark.parametrize("case", FK_ORDER)
def test_foreign_keys_of_new_tables_can_be_created(bench: Bench, case: str, tmp_path: Path) -> None:
    source, target = FK_ORDER[case]
    bench.run(A, source)
    bench.run(B, target)
    bench.run(B, split_script(bench.engine, bench.script(bench.compare(), tmp_path / "fk.sql")))
    assert not bench.compare().has_differences


def test_a_column_name_with_a_comma_is_one_column(bench: Bench, tmp_path: Path) -> None:
    """Existen también ``a`` y ``b``: un índice o una clave sobre ``a,b`` no es uno sobre las dos."""
    name = "`a,b`" if bench.engine in MY else '"a,b"'
    table = f"CREATE TABLE k (id INT PRIMARY KEY, {name} INT, a INT, b INT)"
    parent = f"CREATE TABLE q ({name} INT PRIMARY KEY, a INT, b INT)"
    foreign_key = f"ALTER TABLE k ADD CONSTRAINT k_fk FOREIGN KEY ({name}) REFERENCES q ({name})"
    bench.run(A, [table, parent, f"CREATE INDEX k_i ON k ({name})", foreign_key])
    bench.run(B, [table, parent, "CREATE INDEX k_i ON k (a, b)"])
    bench.run(B, split_script(bench.engine, bench.script(bench.compare(), tmp_path / "comma.sql")))
    assert not bench.compare().has_differences
    indexes = {i["name"]: i["column_names"] for i in inspect(bench.sides[B]).get_indexes("k")}
    assert indexes["k_i"] == ["a,b"]


def test_a_unique_constraint_is_not_created_as_an_index(bench: Bench, tmp_path: Path) -> None:
    if bench.engine != "oracle":
        pytest.skip("solo Oracle distingue una restricción UNIQUE de un índice único al crear una clave foránea")
    bench.run(A, [_NEW_P, "CREATE UNIQUE INDEX p_i ON p (id, c)"])
    bench.run(B, ["CREATE TABLE p (id INT PRIMARY KEY, c INT NOT NULL, z INT, CONSTRAINT p_c UNIQUE (z))"])
    bench.run(B, split_script(bench.engine, bench.script(bench.compare(), tmp_path / "unique.sql")))
    assert not bench.compare().has_differences
    assert [u["name"] for u in inspect(bench.sides[B]).get_unique_constraints("p")] == ["p_c"]
