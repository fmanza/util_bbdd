"""Oracle 11 deja ``all_constraints.index_owner`` a ``NULL`` (sesión 2026-12-21-oracle11-bulk, C-2).

Las consultas que casan un índice con su constraint comparan ``NVL(index_owner, owner)``: en 12+ da lo mismo (el campo
está relleno) y en 11 el índice de la PK deja de salir como índice suelto y recibe la marca ``primary``.
"""

from __future__ import annotations

import re

import pytest

from util_bbdd.metadata.model import Kind
from util_bbdd.metadata.oracle.catalog import _SQL
from util_bbdd.metadata.oracle.indexes import fetch_unique_indexes_without_constraint_sql

pytestmark = pytest.mark.unit


def test_unique_indexes_without_constraint_tolerate_null_index_owner() -> None:
    sql = fetch_unique_indexes_without_constraint_sql()
    assert "NVL(c.index_owner, c.owner) = i.owner" in sql
    assert not re.search(r"\bc\.index_owner = i\.owner", sql)  # el join de columnas (ic.index_owner) no cuenta


def test_catalog_primary_flag_tolerates_null_index_owner() -> None:
    sql, _ = _SQL[Kind.INDEXES]
    assert "NVL(pk.index_owner, pk.owner) = i.owner" in sql
