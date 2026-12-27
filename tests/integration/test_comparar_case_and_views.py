"""El script de ``comparar`` con otras mayúsculas en el destino y vistas que sobran, ejecutado en PostgreSQL (10.8.0).

Requiere ``UTIL_BBDD_TEST_POSTGRESQL_URL``.
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator
from pathlib import Path

import pytest

from sqlalchemy import Engine, create_engine, inspect

from util_bbdd.comparar import SchemaComparator, SchemaDiff
from util_bbdd.comparar.reporters.sql_reporter import SqlDiffReporter

pytestmark = [pytest.mark.integration]


@pytest.fixture
def pg() -> Iterator[tuple[Engine, str]]:
    raw = os.environ.get("UTIL_BBDD_TEST_POSTGRESQL_URL")
    if not raw:
        pytest.skip("sin UTIL_BBDD_TEST_POSTGRESQL_URL")
    engine = create_engine(raw)
    name = f"zz_mv_{uuid.uuid4().hex[:8]}"
    _run(engine, f"CREATE SCHEMA {name}_s; CREATE SCHEMA {name}_d")
    yield engine, name
    _run(engine, f"DROP SCHEMA {name}_s CASCADE; DROP SCHEMA {name}_d CASCADE")
    engine.dispose()


def _run(engine: Engine, script: str, schema: str = "") -> None:
    with engine.begin() as conn:
        if schema:
            conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
        conn.exec_driver_sql(script)


SOURCE = """
CREATE TABLE "Clientes" ("Id" int PRIMARY KEY, a int, "A" text);
CREATE TABLE "Pedidos" ("Id" int PRIMARY KEY, "Total" int NOT NULL, "Cli" int, "Doble" int GENERATED ALWAYS AS ("Total" * 2) STORED,
  "Triple" int GENERATED ALWAYS AS ("Total" * 3) STORED,
  CONSTRAINT "Ck_Total" CHECK ("Total" > 10), CONSTRAINT "Fk_Cli" FOREIGN KEY ("Cli") REFERENCES "Clientes" ("Id") ON DELETE CASCADE);
CREATE UNIQUE INDEX "IX_Total" ON "Pedidos" ("Total");
CREATE INDEX "IX_Expr" ON "Pedidos" (abs("Total")) WHERE "Total" > 5;
COMMENT ON COLUMN "Pedidos"."Total" IS 'importe';
CREATE TABLE "Lineas" (ped int REFERENCES "Pedidos" ("Id"));
CREATE VIEW z_base AS SELECT 1 AS x;
CREATE VIEW a_resumen AS SELECT x FROM z_base;
CREATE VIEW "Datos" AS SELECT 2 AS x;
"""
TARGET = """
CREATE TABLE clientes (id int PRIMARY KEY, a int);
CREATE TABLE pedidos (id int PRIMARY KEY, total int, cli int, doble int GENERATED ALWAYS AS (total * 2) STORED,
  CONSTRAINT ck_total CHECK (total > 0), CONSTRAINT fk_cli FOREIGN KEY (cli) REFERENCES clientes (id));
CREATE INDEX ix_total ON pedidos (total);
CREATE INDEX ix_expr ON pedidos (abs(total)) WHERE total > 1;
CREATE TABLE vieja (id int);
CREATE VIEW b_vieja AS SELECT id FROM vieja;
CREATE VIEW c_vieja AS SELECT id FROM b_vieja;
CREATE VIEW datos AS SELECT 1 AS x;
"""


def test_script_leaves_both_schemas_equal(pg: tuple[Engine, str], tmp_path: Path) -> None:
    engine, name = pg
    source, target = f"{name}_s", f"{name}_d"
    _run(engine, SOURCE, source)
    _run(engine, TARGET, target)

    def compare() -> SchemaDiff:
        return SchemaComparator().compare(inspect(engine), inspect(engine), source_schema=source, target_schema=target)

    diff = compare()
    path = SqlDiffReporter("postgresql", source_inspector=inspect(engine), source_schema=source).render(
        diff, tmp_path / "g.sql"
    )
    _run(engine, path.read_text("utf-8"), target)
    after = compare()
    # Una expresión que solo cambia en las mayúsculas de una columna se sigue mostrando: su texto es otro
    assert [(t.table_name, t.fk_diffs, t.comment_diffs) for t in after.table_diffs] == [("Pedidos", (), ())]
    left = after.table_diffs[0]
    assert {(c.column_name, c.attribute) for c in left.column_diffs} == {
        ("Doble", "generated"),
        ("Triple", "generated"),
    }
    assert [(i.index_name, i.target_definition.rpartition("WHERE ")[2]) for i in left.index_diffs] == [
        ("IX_Expr", "(total > 5)")
    ]
    assert [c.target_definition for c in left.constraint_diffs] == ["((total > 10))"]
    assert not after.view_diffs
    assert {n.lower() for n in inspect(engine).get_table_names(target)} == {"clientes", "pedidos", "lineas"}
