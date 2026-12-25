"""META-1 en SQL Server: qué ve un ``db_datareader`` (sin ``VIEW DEFINITION``) y qué hacen migrate, comparar, doc y DDL."""

import asyncio
import logging
import tempfile

from pathlib import Path

import pymssql

from _env import MSSQL, PWD, RO
from sqlalchemy import inspect

import util_bbdd

from util_bbdd import AsyncDatabaseManager, MigrationPlanner, SchemaComparator, SyncDatabaseManager
from util_bbdd.comparar.reporters.sql_reporter import SqlDiffReporter
from util_bbdd.metadata.model import Kind

logging.disable(logging.CRITICAL)
print(util_bbdd.__file__)
SETUP = f"""
IF DB_ID('b3') IS NOT NULL BEGIN ALTER DATABASE b3 SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE b3 END;
IF DB_ID('b3dst') IS NOT NULL BEGIN ALTER DATABASE b3dst SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE b3dst END;
CREATE DATABASE b3; CREATE DATABASE b3dst;
IF SUSER_ID('lector') IS NOT NULL DROP LOGIN lector;
CREATE LOGIN lector WITH PASSWORD = '{RO}', CHECK_POLICY = OFF
"""
TABLES = [
    "CREATE USER lector FOR LOGIN lector; ALTER ROLE db_datareader ADD MEMBER lector",
    "CREATE FUNCTION dbo.f(@a int) RETURNS int AS BEGIN RETURN @a END",
    """CREATE TABLE pedido (id INT IDENTITY(5,5) PRIMARY KEY, cantidad INT NOT NULL, precio DECIMAL(10,2) NOT NULL
         CONSTRAINT df_precio DEFAULT 1.5, total AS (cantidad * precio), fijo AS (cantidad * 2) PERSISTED NOT NULL,
         alta DATETIME2 DEFAULT SYSDATETIME(), libre INT, CONSTRAINT ck_precio CHECK (precio > 0))""",
    "CREATE INDEX ix_f ON pedido (cantidad) WHERE cantidad > 10",
    "CREATE VIEW v AS SELECT id FROM pedido",
]
con = pymssql.connect(server=MSSQL["host"], port=str(MSSQL["port"]), user="sa", password=PWD, autocommit=True)
cur = con.cursor()
for statement in SETUP.split(";\n"):
    cur.execute(statement)
cur.execute("USE b3")
for statement in TABLES:
    cur.execute(statement)
SA = {**MSSQL, "database": "b3"}
READER = {**SA, "user": "lector", "password": RO}
KINDS = frozenset({Kind.TABLES, Kind.COLUMNS, Kind.CHECKS, Kind.INDEXES, Kind.VIEWS,
                   Kind.ROUTINES, Kind.TABLE_DDL, Kind.IDENTITY})  # fmt: skip


def show(title, m):
    s = m.get_schema_metadata(kinds=KINDS)
    print(f"\n== {title}")
    for c in s.columns("pedido"):
        print(f"  {c.name:9} default={c.default!r} generated={c.generated!r} identity={c.identity!r}")
    print("  checks", [(c.name, c.expression) for c in s.checks("pedido")])
    print("  indices", [(i.name, i.predicate) for i in s.indexes("pedido")])
    print("  vista", [v.definition for v in s.views()], "rutina", [r.definition for r in s.routines()])
    print("  identidad", s.identity("pedido"))
    print("  DDL", m.get_table_ddl("pedido").origin, "\n", m.get_ddl("pedido"))


DST = {**MSSQL, "database": "b3dst"}
with (
    SyncDatabaseManager("sqlserver", SA) as sa,
    SyncDatabaseManager("sqlserver", READER) as ro,
    SyncDatabaseManager("sqlserver", DST) as dst,
):
    show("sa", sa)
    show("db_datareader", ro)
    print("\n== migrate a PostgreSQL con el lector")
    plan = MigrationPlanner("sqlserver", "postgresql").plan(ro, "dbo")
    print(plan.emit_ddl())
    cur.execute("USE b3dst")
    cur.execute("CREATE TABLE pedido (id INT IDENTITY(5,5) PRIMARY KEY, cantidad INT NOT NULL, "
                "precio DECIMAL(10,2) NOT NULL, libre INT)")  # fmt: skip
    cur.execute("USE b3")
    print("\n== comparar: origen leído por el lector, destino por sa")
    source, target = inspect(ro.get_sqlalchemy_engine()), inspect(dst.get_sqlalchemy_engine())
    diff = SchemaComparator().compare(source, target)
    script = SqlDiffReporter(dialect="sqlserver", source_inspector=source).render(diff, Path(tempfile.mkdtemp()) / "s.sql")
    print(script.read_text(encoding="utf-8"))
    print("no comparado:", diff.not_compared)
    same = SchemaComparator().compare(source, inspect(sa.get_sqlalchemy_engine()))
    print("\n== comparar la MISMA base, lector contra sa")
    for t in same.table_diffs:
        print("  ", t.table_name, t.status, [(c.column_name, c.attribute, c.source_value, c.target_value) for c in t.column_diffs])
        print("  ", [(c.constraint_name, c.status, c.source_definition, c.target_definition) for c in t.constraint_diffs])
    print("   no comparado:", same.not_compared)


async def main():
    async with AsyncDatabaseManager("sqlserver", READER) as m:
        s = await m.get_schema_metadata(kinds=frozenset({Kind.TABLES, Kind.COLUMNS, Kind.CHECKS}))
        print("\n== async, lector", [(c.name, c.default, c.generated) for c in s.columns("pedido")], s.checks("pedido"))


asyncio.run(main())
