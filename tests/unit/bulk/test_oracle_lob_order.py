"""Columnas LOB al final de las sentencias de Oracle (ORA-24816 en Oracle 11; 9.3.0, ``2026-12-20-fix-oracle11-clob``)."""

from __future__ import annotations

import pandas as pd
import pytest

from sqlalchemy import (
    BLOB,
    CLOB,
    NVARCHAR,
    Column,
    Identity,
    Integer,
    MetaData,
    String,
    Table,
    bindparam,
    create_engine,
    insert,
    select,
    update,
)
from sqlalchemy.dialects import oracle, sqlite

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._support.oracle_lob_order import insert_table, lob_columns_last, needs_lob_reorder

pytestmark = pytest.mark.unit


def _table() -> Table:
    return Table(
        "t",
        MetaData(),
        Column("id", Integer, Identity(), primary_key=True),
        Column("txt", CLOB),
        Column("nc", oracle.NCLOB),
        Column("nv", NVARCHAR(40)),
        Column("b", BLOB),
        Column("code", String(5), server_default="x"),
        schema="app",
    )


def test_lob_columns_last_keeps_relative_order() -> None:
    table = _table()
    assert lob_columns_last([c.name for c in table.c], table) == ["id", "nv", "code", "txt", "nc", "b"]
    assert lob_columns_last(["nv", "txt", "missing"], table) == ["nv", "missing", "txt"]


def test_needs_reorder_only_in_oracle_with_a_lob_before_another_column() -> None:
    table = _table()
    assert needs_lob_reorder(["txt", "nv"], table, "oracle")
    assert not needs_lob_reorder(["nv", "txt", "b"], table, "oracle")
    assert not needs_lob_reorder(["txt", "nv"], table, "postgresql")


def test_insert_compiles_with_lobs_last_in_oracle() -> None:
    table = _table()
    copy = insert_table(table, "oracle")

    sql = str(insert(copy).compile(dialect=oracle.dialect()))

    assert sql.startswith("INSERT INTO app.t (id, nv, code, txt, nc, b) VALUES")
    assert [c.name for c in copy.c] == ["id", "nv", "code", "txt", "nc", "b"]
    assert copy.schema == "app" and copy.c.id.identity is not None
    assert copy.c.code.server_default is not None
    assert all(type(copy.c[c.name].type) is type(c.type) for c in table.c)


def test_insert_table_is_the_same_table_when_nothing_changes() -> None:
    table = _table()
    assert insert_table(table, "postgresql") is table
    no_lob_first = Table("u", MetaData(), Column("id", Integer, primary_key=True), Column("txt", CLOB))
    assert insert_table(no_lob_first, "oracle") is no_lob_first


def test_update_with_ordered_values_puts_lobs_last_in_the_set() -> None:
    table = _table()
    cols = ["txt", "nv", "b", "code"]
    stmt = (
        update(table)
        .where(table.c.id == bindparam("pk_id"))
        .ordered_values(*((c, bindparam(c)) for c in lob_columns_last(cols, table)))
    )

    sql = str(stmt.compile(dialect=oracle.dialect()))

    assert "SET nv=:nv, code=:code, txt=:txt, b=:b WHERE" in sql


def test_bulk_crud_in_sqlite_is_unchanged() -> None:
    engine = create_engine("sqlite://")
    table = Table(
        "t", MetaData(), Column("id", Integer, primary_key=True), Column("txt", CLOB), Column("nv", NVARCHAR(40))
    )
    table.create(engine)
    crud = BulkCrud(engine)
    crud.bulk_insert_from_df(pd.DataFrame({"id": [1], "txt": ["a" * 5000], "nv": ["ñ"]}), "t", generar_sql=False)
    crud.bulk_update_from_df(pd.DataFrame({"id": [1], "txt": ["b"], "nv": ["€"]}), "t", generar_sql=False)

    with engine.connect() as conn:
        assert conn.execute(select(table)).fetchall() == [(1, "b", "€")]
    assert str(insert(insert_table(table, "sqlite")).compile(dialect=sqlite.dialect())).startswith(
        "INSERT INTO t (id, txt, nv)"
    )
