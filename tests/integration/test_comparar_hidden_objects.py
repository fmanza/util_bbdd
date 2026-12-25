"""El mismo schema leído por el administrador y por un usuario que no lo ve todo no tiene diferencias (10.5.0).

Requiere ``UTIL_BBDD_TEST_{MSSQL,MARIADB,MYSQL,ORACLE}_URL`` con un usuario que pueda crear otros. Crea y borra un schema
y sus usuarios.
"""

from __future__ import annotations

import os
import secrets
import uuid

from collections.abc import Iterator
from pathlib import Path

import pytest

from sqlalchemy import Engine, Inspector, create_engine, inspect
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

from util_bbdd.comparar import SchemaComparator, SchemaDiff
from util_bbdd.comparar.reporters import SqlDiffReporter

ENGINES = ("mssql", "mariadb", "mysql", "oracle")
pytestmark = pytest.mark.integration

SUFFIX = uuid.uuid4().hex[:8]
S = f"zz_hid_{SUFFIX}"

#: ``{motor: (rutinas y vista, {usuario: permisos})}``. ``{s}`` es el schema y ``{u}`` el usuario
_MYSQL_USERS = {
    "read": ("GRANT SELECT ON {s}.* TO {u}",),
    "table": ("GRANT SELECT ON {s}.t2 TO {u}",),
    "columns": ("GRANT SELECT (id) ON {s}.t2 TO {u}",),
    "delete": ("GRANT DELETE ON {s}.* TO {u}",),
    "one_proc": ("GRANT SELECT ON {s}.* TO {u}", "GRANT EXECUTE ON PROCEDURE {s}.p1 TO {u}"),
}
_MYSQL_ROUTINES = (
    "CREATE PROCEDURE {s}.p1() SELECT 1",
    "CREATE PROCEDURE {s}.p2() SELECT 2",
    "CREATE FUNCTION {s}.fs(a INT) RETURNS INT DETERMINISTIC RETURN a",
)
CASES: dict[str, tuple[tuple[str, ...], dict[str, tuple[str, ...]]]] = {
    "mssql": (
        (
            "CREATE PROCEDURE {s}.p1 AS SELECT 1",
            "CREATE PROCEDURE {s}.p2 AS SELECT 2",
            "CREATE FUNCTION {s}.fs(@a INT) RETURNS INT AS BEGIN RETURN @a END",
            "CREATE FUNCTION {s}.fi(@a INT) RETURNS TABLE AS RETURN SELECT @a AS x",
        ),
        {
            "read": ("GRANT SELECT ON SCHEMA::{s} TO {u}",),
            "table": ("GRANT SELECT ON {s}.t2 TO {u}",),
            "execute": ("GRANT EXECUTE ON SCHEMA::{s} TO {u}",),
            "database": ("GRANT SELECT ON SCHEMA::{s} TO {u}", "DENY VIEW DEFINITION TO {u}"),
            "server": (
                "GRANT SELECT ON SCHEMA::{s} TO {u}",
                "EXEC master.sys.sp_executesql N'DENY VIEW ANY DEFINITION TO {u}'",
            ),
            "schema_read": ("GRANT SELECT ON SCHEMA::{s} TO {u}", "DENY VIEW DEFINITION ON SCHEMA::{s} TO {u}"),
            "schema": ("GRANT VIEW DEFINITION TO {u}", "DENY VIEW DEFINITION ON SCHEMA::{s} TO {u}"),
            "denied": (
                "GRANT VIEW DEFINITION ON SCHEMA::{s} TO {u}",
                "DENY VIEW DEFINITION ON {s}.p2 TO {u}",
                "DENY VIEW DEFINITION ON {s}.t TO {u}",
            ),
        },
    ),
    "mariadb": (_MYSQL_ROUTINES, _MYSQL_USERS),
    "mysql": (_MYSQL_ROUTINES, _MYSQL_USERS),
    "oracle": (
        (
            "CREATE PROCEDURE {s}.p1 AS BEGIN NULL; END;",
            "CREATE PROCEDURE {s}.p2 AS BEGIN NULL; END;",
            "CREATE FUNCTION {s}.fs(a INT) RETURN INT AS BEGIN RETURN a; END;",
        ),
        {
            "read": ("GRANT SELECT ON {s}.t TO {u}", "GRANT SELECT ON {s}.t2 TO {u}", "GRANT SELECT ON {s}.v TO {u}"),
            "table": ("GRANT SELECT ON {s}.t2 TO {u}",),
            "drop_any": ("GRANT SELECT ANY TABLE TO {u}", "GRANT DROP ANY PROCEDURE TO {u}"),
            "any_table": ("GRANT SELECT ANY TABLE TO {u}",),
        },
    ),
}
CREATE_USER = {
    "mssql": ("CREATE LOGIN {u} WITH PASSWORD = '{p}'", "CREATE USER {u} FOR LOGIN {u}"),
    "mariadb": ("CREATE USER {u} IDENTIFIED BY '{p}'",),
    "mysql": ("CREATE USER {u} IDENTIFIED BY '{p}'",),
    "oracle": ('CREATE USER {u} IDENTIFIED BY "{p}"', "GRANT CREATE SESSION TO {u}"),
}
CREATE_SCHEMA = {
    "mssql": "CREATE SCHEMA {s}",
    "mariadb": "CREATE DATABASE {s}",
    "mysql": "CREATE DATABASE {s}",
    "oracle": 'CREATE USER {s} IDENTIFIED BY "{p}" QUOTA UNLIMITED ON USERS DEFAULT TABLESPACE USERS',
}


class Bench:
    """Un schema con tablas, vista y rutinas, y los usuarios de ``CASES``."""

    def __init__(self, engine: str) -> None:
        self.engine = engine
        self.url = make_url(os.environ[f"UTIL_BBDD_TEST_{engine.upper()}_URL"])
        self.schema = S
        self.password = f"Aa1{secrets.token_hex(10)}"
        self.routines, self.users = CASES[engine]
        self.admin = create_engine(self.url, isolation_level="AUTOCOMMIT")
        self._readers: list[Engine] = []

    def run(self, *statements: str, user: str = "", ignore: bool = False) -> None:
        with self.admin.connect() as conn:
            for statement in statements:
                try:
                    conn.exec_driver_sql(statement.format(s=self.schema, u=user, p=self.password))
                except SQLAlchemyError:
                    if not ignore:
                        raise

    @staticmethod
    def user(name: str) -> str:
        return f"zz_{name}_{SUFFIX}"

    def create(self) -> None:
        self.run(
            CREATE_SCHEMA[self.engine],
            "CREATE TABLE {s}.t (id INT PRIMARY KEY, n INT)",
            "CREATE TABLE {s}.t2 (id INT PRIMARY KEY, a INT, b INT, "
            "CONSTRAINT zz_fk FOREIGN KEY (a) REFERENCES {s}.t (id) ON DELETE CASCADE, FOREIGN KEY (b) REFERENCES {s}.t (id))",
            "CREATE VIEW {s}.v AS SELECT id FROM {s}.t",
            *self.routines,
        )
        if self.engine in ("mariadb", "mysql"):
            self.run("CREATE DATABASE {s}_e")
        for name, grants in self.users.items():
            self.run(*CREATE_USER[self.engine], *grants, user=self.user(name))

    def drop(self) -> None:
        for reader in self._readers:
            reader.dispose()
        for name in self.users:
            user = self.user(name)
            if self.engine == "mssql":
                with self.admin.connect() as conn:
                    sessions = conn.exec_driver_sql(
                        f"SELECT session_id FROM sys.dm_exec_sessions WHERE login_name = '{user}'"
                    ).all()
                self.run(
                    *(f"KILL {row[0]}" for row in sessions), "DROP USER {u}", "DROP LOGIN {u}", user=user, ignore=True
                )
            else:
                self.run("DROP USER {u}", user=user, ignore=True)
        if self.engine == "mssql":
            self.run(
                "DROP VIEW {s}.v", "DROP TABLE {s}.t2", "DROP TABLE {s}.t", "DROP PROCEDURE {s}.p1",
                "DROP PROCEDURE {s}.p2", "DROP FUNCTION {s}.fs", "DROP FUNCTION {s}.fi", "DROP SCHEMA {s}", ignore=True,
            )  # fmt: skip
        else:
            self.run("DROP USER {s} CASCADE" if self.engine == "oracle" else "DROP DATABASE {s}", ignore=True)
            self.run("DROP DATABASE {s}_e", ignore=True)
        self.admin.dispose()

    def reader(self, name: str) -> Inspector:
        url = self.url.set(username=self.user(name), password=self.password)
        if self.engine in ("mariadb", "mysql"):
            url = url.set(database=self.schema)
        self._readers.append(create_engine(url))
        return inspect(self._readers[-1])


@pytest.fixture(scope="module", params=ENGINES)
def bench(request: pytest.FixtureRequest) -> Iterator[Bench]:
    env = f"UTIL_BBDD_TEST_{request.param.upper()}_URL"
    if not os.environ.get(env):
        pytest.skip(f"{env} no definida")
    made = Bench(request.param)
    try:
        made.create()
        yield made
    finally:
        made.drop()


def _compare(source: Inspector, target: Inspector, schema: str, other: str | None = None) -> SchemaDiff:
    return SchemaComparator().compare(
        source,
        target,
        source_schema=schema,
        target_schema=other or schema,
        include_views=True,
        include_routines=True,
    )


def _script(diff: SchemaDiff, engine: str, path: Path) -> str:
    dialect = {"mssql": "sqlserver"}.get(engine, engine)
    return SqlDiffReporter(dialect=dialect).render(diff, path / "s.sql").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", sorted({name for _, users in CASES.values() for name in users}))
def test_no_false_differences(bench: Bench, name: str, tmp_path: Path) -> None:
    if name not in bench.users:
        pytest.skip("no aplica al motor")
    admin, reader = inspect(bench.admin), bench.reader(name)
    for source, target in ((reader, admin), (admin, reader)):
        diff = _compare(source, target, bench.schema)
        assert not diff.has_differences, (name, diff)
        assert "OBJECTS_NOT_VISIBLE" in {note.code for note in diff.not_compared}
        statements = [
            line for line in _script(diff, bench.engine, tmp_path).splitlines() if not line.lstrip().startswith("--")
        ]
        assert not [line for line in statements if "DROP" in line.upper() or "CREATE" in line.upper()]


def test_admin_still_sees_real_differences(bench: Bench) -> None:
    admin = inspect(bench.admin)
    same = _compare(admin, admin, bench.schema)
    assert (same.has_differences, same.not_compared) == (False, ())
    # Un schema vacío (en SQL Server y Oracle, que no existe): el administrador sabe que ahí no hay nada
    diff = _compare(admin, admin, bench.schema, f"{bench.schema}_e")
    assert {d.table_name.lower() for d in diff.table_diffs} == {"t", "t2"}
    assert {d.routine_name.lower() for d in diff.routine_diffs} - {"fi"} == {"p1", "p2", "fs"}
    assert "OBJECTS_NOT_VISIBLE" not in {note.code for note in diff.not_compared}
