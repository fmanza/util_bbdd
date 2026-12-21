"""D-6 (9.3.0): elección de tipo para ``BIT(1)`` hacia Oracle.

El tipo por defecto no cambia (MariaDB/MySQL → ``NUMBER(1,0)``; PostgreSQL → ``CHAR(1)``); la clave ``BIT(1)`` de
``type_choices`` ofrece las alternativas y el plan lo avisa con ``TYPE_CHOICE_AVAILABLE``. Los bits de MariaDB/MySQL
viajan en ``precision`` y los de PostgreSQL en ``char_length``: ``column_key`` acepta los dos.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.exceptions import InvalidArgumentError
from util_bbdd.migrate import MigrationPlanner
from util_bbdd.migrate._compat.type_choices import choice_for, column_key, type_choices
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable

from . import _gate

pytestmark = pytest.mark.unit


def _bit(source: str, bits: int, **kw: Any) -> tuple[str, list[tuple[str, tuple[str, ...]]]]:
    """Tipo destino y avisos ``(code, proposals)`` de una columna ``BIT(bits)`` de ``source`` hacia Oracle."""
    pg = source == "postgresql"
    column = CanonicalColumn(
        "V", "V", "BIT", "", True, None, "", 1, char_length=bits if pg else None, precision=None if pg else bits
    )
    table = CanonicalTable(
        name="T", original_name="T", schema="S", columns=[column], primary_key=[], indexes=[], foreign_keys=[],
        comment="", warnings=[],
    )  # fmt: skip
    planner = MigrationPlanner(source_engine=source, target_engine="oracle", **kw)
    plan = _gate.plan_without_db(planner, "S", lambda: [table])
    warnings = [(w.code, tuple(w.proposals or ())) for w in plan.warnings if w.column == "V"]
    return plan.tables[0].columns[0].target_type, warnings


def test_column_key_reads_the_bits_from_precision_or_char_length() -> None:
    assert column_key("BIT", precision=1) == "BIT(1)"  # MariaDB/MySQL
    assert column_key("BIT", char_length=1) == "BIT(1)"  # PostgreSQL
    assert column_key("BIT", precision=12) == "BIT(12)"
    assert column_key("BIT") is None  # SQL Server: BIT booleano sin longitud
    # las claves anteriores no cambian
    assert column_key("TINYINT", display_width=1) == "TINYINT(1)"
    assert column_key("NVARCHAR", char_length=-1) == "NVARCHAR(MAX)"
    assert column_key("NUMBER", precision=10) is None


@pytest.mark.parametrize(
    ("source", "default", "alternatives"),
    [
        ("mariadb", "NUMBER(1,0)", ("BOOLEAN", "CHAR(1)")),
        ("mysql", "NUMBER(1,0)", ("BOOLEAN", "CHAR(1)")),
        ("postgresql", "CHAR(1)", ("NUMBER(1,0)", "BOOLEAN")),
    ],
)
def test_bit1_choice_toward_oracle(source: str, default: str, alternatives: tuple[str, ...]) -> None:
    choice = choice_for(source, "oracle", "BIT", specific="BIT(1)")
    assert choice is not None and choice.source_type == "BIT(1)"
    assert (choice.default, choice.alternatives, choice.code) == (default, alternatives, "TYPE_CHOICE_BOOLEAN")
    assert choice.reason
    assert any(c.source_type == "BIT(1)" for c in type_choices(source, "oracle"))


@pytest.mark.parametrize("source", ["mariadb", "postgresql"])
def test_bit_n_has_no_choice(source: str) -> None:
    assert choice_for(source, "oracle", "BIT", specific="BIT(12)") is None
    assert all(code != "TYPE_CHOICE_AVAILABLE" for code, _ in _bit(source, 12)[1])


@pytest.mark.parametrize(
    ("source", "default", "proposals"),
    [
        ("mariadb", "NUMBER(1,0)", ("NUMBER(1,0)", "BOOLEAN", "CHAR(1)")),
        ("postgresql", "CHAR(1)", ("CHAR(1)", "NUMBER(1,0)", "BOOLEAN")),
    ],
)
def test_plan_keeps_the_default_and_announces_the_choice(source: str, default: str, proposals: tuple[str, ...]) -> None:
    target_type, warnings = _bit(source, 1)
    assert target_type == default
    assert ("TYPE_CHOICE_AVAILABLE", proposals) in warnings


def test_type_override_changes_bit1_columns() -> None:
    target_type, warnings = _bit("mariadb", 1, type_overrides={"BIT(1)": "CHAR(1)"})
    assert target_type == "CHAR(1)"
    assert any(code == "TYPE_OVERRIDDEN" for code, _ in warnings)
    assert _bit("postgresql", 1, type_overrides={"BIT(1)": "BOOLEAN"}, target_version="23.5")[0] == "BOOLEAN"


def test_type_override_does_not_reach_bit_n() -> None:
    assert _bit("mariadb", 12, type_overrides={"BIT(1)": "CHAR(1)"})[0] == "CHAR(12)"


def test_column_override_on_a_bit1_column() -> None:
    assert _bit("postgresql", 1, column_overrides={"T.V": "NUMBER(1,0)"})[0] == "NUMBER(1,0)"


def test_boolean_needs_oracle_23() -> None:
    with pytest.raises(InvalidArgumentError) as error:
        MigrationPlanner("mariadb", "oracle", type_overrides={"BIT(1)": "BOOLEAN"}, target_version="19")
    assert error.value.code == "MIGRATE_TYPE_OVERRIDE_UNAVAILABLE"
