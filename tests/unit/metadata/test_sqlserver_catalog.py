"""``SQLServerCatalog``: SQL por tipo de objeto y parseo de filas (sin servidor)."""

from __future__ import annotations

import re

import pytest

from util_bbdd.metadata._paramstyle import placeholders, to_driver
from util_bbdd.metadata.catalog_registry import get_catalog_dialect
from util_bbdd.metadata.contracts import CatalogDialect
from util_bbdd.metadata.model import ALL_KINDS, Kind, RoutineKey
from util_bbdd.metadata.reflection import _mssql_columns_sql
from util_bbdd.metadata.sqlserver.catalog import SQLServerCatalog
from util_bbdd.metadata.sqlserver.tables import fetch_index_details_for_schema_sql

SS = SQLServerCatalog()


def test_resolved_by_db_type_and_sqlalchemy_name() -> None:
    assert isinstance(SS, CatalogDialect)
    assert type(get_catalog_dialect("sqlserver")) is SQLServerCatalog
    assert get_catalog_dialect("mssql") is get_catalog_dialect("sqlserver")


def test_normalize_name_strips_brackets_only() -> None:
    assert SS.normalize_name("[dbo]") == "dbo"
    assert SS.normalize_name("Ventas") == "Ventas"


@pytest.mark.parametrize("kind", sorted(ALL_KINDS, key=lambda k: k.value))
def test_every_kind_uses_sys_catalog_with_binds(kind: Kind) -> None:
    query = SS.query(kind, filtered=True)
    assert query is not None
    names = set(placeholders(query.sql))
    assert names <= {"schema", "tables"}
    assert ("tables" in names) == query.filterable
    assert "information_schema" not in query.sql.lower()
    sql, _ = to_driver(query.sql, {"schema": "dbo", "tables": ["t"]}, "pyformat")  # pymssql
    assert "{" not in sql


@pytest.mark.parametrize(
    ("type_name", "max_length", "precision", "scale", "expected"),
    [
        ("varchar", 30, 0, 0, ("varchar(30)", 30, None, None)),
        ("nvarchar", 60, 0, 0, ("nvarchar(30)", 30, None, None)),
        ("nvarchar", -1, 0, 0, ("nvarchar(max)", None, None, None)),
        ("decimal", 9, 12, 2, ("decimal(12,2)", None, 12, 2)),
        ("datetime2", 8, 27, 7, ("datetime2(7)", None, None, None)),
        ("int", 4, 10, 0, ("int", None, None, None)),
    ],
)
def test_parse_column_types(type_name: str, max_length: int, precision: int, scale: int, expected: tuple) -> None:
    row = ("t", "c", 1, type_name, type_name, max_length, precision, scale, True, None, None, None, False, None)
    col = SS.parse(Kind.COLUMNS, [row], "dbo")[0]
    assert (col.data_type, col.length, col.precision, col.scale) == expected


def test_parse_identity_default_computed_and_comment() -> None:
    rows = [
        ("t", "id", 1, "int", "int", 4, 10, 0, False, None, "clave", None, True, None),
        ("t", "total", 2, "int", "int", 4, 10, 0, True, "((0))", None, "Latin1_General_BIN", False, "([a]*(2))"),
    ]
    ident, computed = SS.parse(Kind.COLUMNS, rows, "dbo")
    assert (ident.identity, ident.comment, ident.nullable) == ("by default", "clave", False)
    assert (computed.generated, computed.default, computed.collation) == ("([a]*(2))", "((0))", "Latin1_General_BIN")


def test_parse_foreign_keys_rules_and_column_order() -> None:
    rows = [
        ("c", "fk", "a", "dbo", "p", "x", "CASCADE", "SET_NULL", 1, False, False),
        ("c", "fk", "b", "dbo", "p", "y", "CASCADE", "SET_NULL", 2, False, False),
    ]
    fk = SS.parse(Kind.FOREIGN_KEYS, rows, "dbo")[0]
    assert (fk.columns, fk.ref_columns, fk.on_delete, fk.on_update) == (("a", "b"), ("x", "y"), "CASCADE", "SET NULL")


def test_disabled_constraints_are_marked() -> None:
    fks = [(f"c{i}", "fk", "a", "dbo", "p", "x", "NO_ACTION", "NO_ACTION", 1, i == 1, i > 0) for i in range(3)]
    checks = [("c", f"ck{i}", "([a]>(0))", i == 1, i > 0) for i in range(3)]
    expected = [(False, True), (True, False), (False, False)]
    assert [(fk.disabled, fk.validated) for fk in SS.parse(Kind.FOREIGN_KEYS, fks, "dbo")] == expected
    assert [(ck.disabled, ck.validated) for ck in SS.parse(Kind.CHECKS, checks, "dbo")] == expected


def test_parse_indexes_and_key_constraints() -> None:
    head = ("t", "ix", False, False, "NONCLUSTERED", "([a]>(0))")
    rows = [(*head, "a", 1, False, False), (*head, "b", 2, True, False), (*head, "c", 0, False, True)]
    columnstore = ("t", "cs", False, False, "NONCLUSTERED COLUMNSTORE", None, "a", 0, False, True)
    (ix,) = SS.parse(Kind.INDEXES, [*rows, columnstore], "dbo")
    assert (ix.columns, ix.descending, ix.include) == (("a", "b"), (False, True), ("c",))
    (identity,) = SS.parse(Kind.IDENTITY, [("t", "id", 1000, 5)], "dbo")
    assert (identity.start, identity.increment) == (1000, 5)
    assert (ix.unique, ix.method, ix.predicate) == (False, "NONCLUSTERED", "([a]>(0))")
    pk = SS.parse(Kind.PRIMARY_KEYS, [("t", "pk", "a", 1), ("t", "pk", "b", 2)], "dbo")[0]
    assert pk.columns == ("a", "b")


def test_parse_routines_and_parameters() -> None:
    rows = [
        ("f", "FN ", "CREATE FUNCTION f…", "decimal", 9, 12, 2, None),
        ("tvf", "IF", "CREATE FUNCTION tvf…", None, None, None, None, "tabla"),
        ("p", "P ", "CREATE PROCEDURE p…", None, None, None, None, None),
        ("clr", "PC", None, None, None, None, None, None),
    ]
    f, tvf, p, clr = SS.parse(Kind.ROUTINES, rows, "dbo")
    assert (f.routine_type, f.return_type, f.language) == ("FUNCTION", "decimal(12,2)", "TSQL")
    assert (tvf.return_type, tvf.comment) == ("TABLE", "tabla")
    assert (p.routine_type, p.return_type) == ("PROCEDURE", None)
    assert (clr.language, clr.definition) == ("CLR", None)
    params = SS.parse(Kind.ROUTINE_PARAMETERS, [("p", 1, "@x", True, "varchar", 10, 0, 0)], "dbo")
    assert (params[0].routine, params[0].mode, params[0].data_type) == (RoutineKey("p"), "INOUT", "varchar(10)")


def test_alias_type_is_sized_by_its_system_type() -> None:
    """C3: ``CREATE TYPE code FROM varchar(10)`` → ``data_type`` = ``code``, longitud 10 (antes sin longitud)."""
    row = ("t", "c", 1, "code", "varchar", 10, 0, 0, False, None, None, None, False, None)
    col = SS.parse(Kind.COLUMNS, [row], "dbo")[0]
    assert (col.data_type, col.base_type, col.length) == ("code", "varchar", 10)


@pytest.mark.parametrize("type_name", ["geography", "geometry", "hierarchyid"])
def test_clr_types_have_their_own_name_as_base_type(type_name: str) -> None:
    """META-10: no tienen tipo de sistema (``TYPE_NAME`` da ``NULL``) y salían con ``base_type="None"``."""
    row = ("t", "c", 1, type_name, None, -1, 0, 0, True, None, None, None, False, None)
    col = SS.parse(Kind.COLUMNS, [row], "dbo")[0]
    assert (col.data_type, col.base_type, col.length) == (type_name, type_name, None)


def test_no_query_reads_a_definition_that_may_be_null() -> None:
    """META-1: sin ``VIEW DEFINITION``, ``definition`` es ``NULL`` aunque el objeto exista: siempre con la marca."""
    queries = {
        kind: SS.query(kind, filtered=False) for kind in (Kind.COLUMNS, Kind.CHECKS, Kind.INDEXES, Kind.TABLE_DDL)
    }
    sources = [query.sql for query in queries.values() if query] + [
        _mssql_columns_sql(),
        fetch_index_details_for_schema_sql(),
    ]
    assert len(sources) == 6
    for sql in sources:
        reads = re.findall(r"(\w+\()?\b\w+\.(?:filter_)?definition\b(, N'<expresión>')?", sql)
        assert reads
        assert set(reads) == {("ISNULL(", ", N'<expresión>'")}, sql


@pytest.mark.parametrize("method", ["XML", "SPATIAL"])
def test_xml_and_spatial_indexes_keep_their_column_without_a_position(method: str) -> None:
    """Su columna lleva ``key_ordinal`` 0, como la de partición que añade el motor a los demás índices."""
    row = ("t", "ix", False, False, method, None, "doc", 0, False, False)
    assert [(i.columns, i.method) for i in SS.parse(Kind.INDEXES, [row], "dbo")] == [(("doc",), method)]
    assert not SS.parse(Kind.INDEXES, [(*row[:4], "NONCLUSTERED", *row[5:])], "dbo")
