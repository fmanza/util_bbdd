"""El DDL de ``metadata.ddl.table_ddl`` crea la misma tabla (9.9.0).

Crea un esquema con todo lo que se documenta (identidad con inicio, calculadas, ``CHECK``, acciones de clave foránea,
índices con ``DESC``, expresión, ``INCLUDE`` y predicado, intercalación, particiones), ejecuta el DDL leído en otro
esquema vacío y compara los dos: no puede quedar ninguna diferencia. Usa el banco de ``test_comparar_roundtrip``.
También: triggers, secuencias y recuentos (``Kind`` adicionales).
"""

from __future__ import annotations

from typing import Any

import pytest

from sqlalchemy.exc import DatabaseError

from tests.integration.test_comparar_roundtrip import (  # noqa: F401  (_bench es una fixture)
    MY,
    A,
    B,
    Bench,
    _bench,
    _schema,
    _summary,
)
from util_bbdd.metadata import CatalogSource, Kind, SchemaSnapshot
from util_bbdd.metadata.ddl import table_ddl

pytestmark = pytest.mark.integration


@pytest.fixture
def bench(_bench: Bench) -> Bench:  # noqa: F811
    _bench.reset()
    return _bench


ORDER = ("padre", "datos", "textos", "nueva_t", "otros", "partida", "partida_1")


def _extras(engine: str) -> list[str]:
    """Lo que el esquema de ``comparar`` no cubre."""
    if engine == "postgresql":
        return [
            'CREATE TABLE otros (id serial PRIMARY KEY, "Raro: %s" varchar(5)[], n numeric(12,3), '
            "EXCLUDE USING btree (n WITH =)) WITH (fillfactor=70)",
            "CREATE INDEX ix_inc ON otros (n DESC NULLS LAST) INCLUDE (id)",
            "CREATE TABLE partida (d date NOT NULL, v integer DEFAULT 3 CHECK (v > 0)) PARTITION BY RANGE (d)",
            "CREATE TABLE partida_1 PARTITION OF partida FOR VALUES FROM ('2026-01-01') TO ('2027-01-01')",
            "CREATE INDEX ix_part ON partida (v)",
        ]
    if engine == "sqlserver":
        return [
            "CREATE TABLE otros (a INT NOT NULL, b INT NOT NULL, [Raro ]] :s] NVARCHAR(MAX), e VARBINARY(MAX), "
            "f DATETIME2(3) CONSTRAINT df_f DEFAULT SYSDATETIME(), g UNIQUEIDENTIFIER, h AS (a + b), "
            "CONSTRAINT pk_otros PRIMARY KEY NONCLUSTERED (b DESC, a), CONSTRAINT uq_otros UNIQUE CLUSTERED (a))",
            "CREATE INDEX ix_inc ON otros (b DESC) INCLUDE (g, f) WHERE b > 3",
        ]
    if engine in MY:
        return ["CREATE TABLE otros (id INT PRIMARY KEY, `Raro :s` INT, KEY ix_pref (`Raro :s`)) COMMENT='o''tros'"]
    return ["CREATE TABLE otros (a NUMBER, b NUMBER, CONSTRAINT pk_otros PRIMARY KEY (b, a)) ORGANIZATION INDEX"]


def _schema_name(bench: Bench, space: str) -> str:
    return {"sqlserver": "dbo", "oracle": space.upper()}.get(bench.engine, space)


def _source(bench: Bench, space: str) -> CatalogSource:
    return CatalogSource.from_engine(bench.sides[space])


def _name(bench: Bench, table: str) -> str:
    return table.upper() if bench.engine == "oracle" else table


def _read(bench: Bench, *kinds: Kind) -> SchemaSnapshot:
    return _source(bench, A).snapshot(_schema_name(bench, A), kinds=kinds)


def test_ddl_creates_the_same_tables(bench: Bench) -> None:
    bench.run(A, [*_schema(bench.engine, source=True), *_extras(bench.engine)])
    schema = _schema_name(bench, A)
    existing = {t.name for t in _read(bench, Kind.TABLES).tables()}
    texts = []
    for table in (_name(bench, t) for t in ORDER):
        if table not in existing:
            continue
        ddl = table_ddl(_source(bench, A), table, schema)
        assert ddl.origin == ("rebuilt" if bench.engine in ("postgresql", "sqlserver") else "engine"), ddl
        texts.append(ddl.text)
    assert len(texts) == len(existing)

    everything = "\n".join(texts)
    if bench.engine in MY:
        assert "AUTO_INCREMENT=" not in everything
    statements: list[str] = []
    for text in texts:
        parts = text.split(";\n") if bench.engine in ("postgresql", "sqlserver") else [text]
        statements += [p.replace(A, B).replace(A.upper(), B.upper()).rstrip().rstrip(";") for p in parts]
    bench.run(B, statements)

    diff = bench.compare()
    # Los comentarios van aparte (salvo en MySQL/MariaDB) y DBMS_METADATA no da los índices que no son de una clave
    left = [
        t.table_name
        for t in diff.table_diffs
        if t.status != "modified"
        or t.column_diffs
        or t.constraint_diffs
        or t.fk_diffs
        or (t.index_diffs and bench.engine != "oracle")
        or (t.comment_diffs and bench.engine in MY)
    ]
    assert not left, f"{_summary(diff)}\n=== DDL ===\n{everything}"
    # y el DDL de la copia es el mismo: cubre lo que comparar no mira (IDENTITY, CLUSTERED, INCLUDE…)
    again = [
        table_ddl(_source(bench, B), t, _schema_name(bench, B)).text
        for t in (_name(bench, t) for t in ORDER)
        if t in existing
    ]
    assert "\n".join(again).replace(B, A).replace(B.upper(), A.upper()) == everything


def test_missing_table_has_no_ddl(bench: Bench) -> None:
    if bench.engine == "oracle":
        with pytest.raises(DatabaseError, match="ORA-31603"):
            table_ddl(_source(bench, A), "no_existe", _schema_name(bench, A))
        return
    assert table_ddl(_source(bench, A), "no_existe", _schema_name(bench, A)).text == ""


_TRIGGER = {
    "postgresql": [
        "CREATE FUNCTION f_trg() RETURNS trigger LANGUAGE plpgsql AS $$BEGIN RETURN NEW; END;$$",
        "CREATE TRIGGER trg BEFORE INSERT OR UPDATE ON padre FOR EACH ROW EXECUTE FUNCTION f_trg()",
        "ALTER TABLE padre DISABLE TRIGGER trg",
    ],
    "sqlserver": [
        "CREATE TRIGGER trg ON padre AFTER INSERT, UPDATE AS BEGIN SET NOCOUNT ON; END",
        "DISABLE TRIGGER trg ON padre",
    ],
    "oracle": [
        "CREATE TRIGGER trg BEFORE INSERT OR UPDATE ON padre FOR EACH ROW DISABLE BEGIN NULL; END;",
    ],
}
_MY_TRIGGER = ["CREATE TRIGGER trg BEFORE INSERT ON padre FOR EACH ROW SET NEW.codigo = 'x'"]
_SEQUENCE = "CREATE SEQUENCE sq_uno START WITH 7 INCREMENT BY 3"


def test_triggers_sequences_and_counts(bench: Bench, request: Any) -> None:
    engine = bench.engine
    if engine == "oracle":
        with bench.admin.connect() as conn:
            conn.exec_driver_sql(f"GRANT CREATE TRIGGER TO {A}")
    bench.run(A, _schema(engine, source=True)[:1] + _TRIGGER.get(engine, _MY_TRIGGER))
    if engine != "mysql":
        bench.run(A, [_SEQUENCE])
    snapshot = _read(bench, Kind.TRIGGERS, Kind.TRIGGER_SOURCES, Kind.SEQUENCES, Kind.OBJECT_COUNTS)

    (trigger,) = snapshot.triggers()
    assert (trigger.table.lower(), trigger.name.lower()) == ("padre", "trg")
    assert trigger.timing == ("AFTER" if engine == "sqlserver" else "BEFORE")
    assert trigger.events == (("INSERT",) if engine in MY else ("INSERT", "UPDATE"))
    assert trigger.enabled is (engine in MY)
    (source,) = snapshot.trigger_sources()
    assert source.definition

    counts = {c.code: c.count for c in snapshot.object_counts()}
    assert counts["TRIGGERS"] == 1
    if engine == "mysql":
        assert snapshot.sequences() == ()
        return
    (sequence,) = snapshot.sequences()  # la de la columna identidad no cuenta
    assert sequence.name.lower() == "sq_uno"
    assert sequence.start == (None if engine in ("mariadb", "oracle") else 7)
    assert sequence.increment == (None if engine == "mariadb" else 3)
    assert counts["SEQUENCES"] == 1
