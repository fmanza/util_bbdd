"""``MigrationPlan.undo``: comparación de columnas, argumentos y lo que nunca hace (9.11.0, L6).

El borrado real se prueba en ``tests/integration/test_migrate_undo_e2e.py`` con los cinco motores.
"""

from __future__ import annotations

import inspect

from typing import Any

import pytest

from util_bbdd.exceptions import InvalidArgumentError, InvalidArgumentTypeError
from util_bbdd.metadata.model import ColumnMeta
from util_bbdd.migrate import KeptObject, MigrationPlan, MigrationPlanner, UndoResult, _undo
from util_bbdd.migrate._statements import quote_name
from util_bbdd.migrate._undo import changed_columns, same_type

from ._snapshot_source import FakeSource, col, fake_manager, pk, table


def _plan(target: str = "mariadb") -> MigrationPlan:
    objects: list[Any] = [
        table("T"),
        col("T", "ID", 1, "NUMBER(9)", "NUMBER", nullable=False, precision=9, scale=0),
        col("T", "NOMBRE", 2, "VARCHAR2(30)", "VARCHAR2", length=30),
        pk("T", "ID"),
    ]
    return MigrationPlanner(source_engine="oracle", target_engine=target).plan(fake_manager("oracle", *objects), "S")


@pytest.mark.parametrize(
    ("planned", "actual", "engine", "expected"),
    [
        ("INT", "int(11)", "mariadb", True),
        ("INT", "bigint(20)", "mariadb", False),
        ("INT", "int(10) unsigned", "mariadb", False),
        ("VARCHAR(30)", "varchar(30)", "mysql", True),
        ("VARCHAR(30)", "varchar(60)", "mysql", False),
        ("JSON", "longtext", "mariadb", True),
        ("DECIMAL(10,2)", "decimal(10,2)", "mysql", True),
        ("DECIMAL(10,2)", "decimal(12,2)", "mysql", False),
        ("VARCHAR(30)", "character varying(30)", "postgresql", True),
        ("SERIAL", "integer", "postgresql", True),
        ("SERIAL", "text", "postgresql", False),
        ("BIGINT", "integer", "postgresql", False),
        ("NUMBER(10,0)", "NUMBER(10)", "oracle", True),
        ("NUMBER(10)", "NUMBER(12)", "oracle", False),
        ("VARCHAR2(30 CHAR)", "VARCHAR2(30)", "oracle", True),
        ("NVARCHAR(30)", "datetime2", "sqlserver", False),
        ("GEOMETRY", "lo que sea", "postgresql", True),
    ],
)
def test_same_type(planned: str, actual: str, engine: str, expected: bool) -> None:
    assert same_type(planned, actual, engine) is expected


def _columns(*names: str) -> list[ColumnMeta]:
    types = {"ID": "int(11)", "NOMBRE": "varchar(30)"}
    return [col("T", name, i, types.get(name, "int(11)")) for i, name in enumerate(names, start=1)]


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (("ID", "NOMBRE"), None),
        (("NOMBRE", "ID"), "el orden de las columnas ha cambiado"),
        (("ID", "NOMBRE", "EXTRA"), "tiene de más EXTRA"),
        (("ID",), "le falta NOMBRE"),
        (("ID", "OTRO"), "tiene de más OTRO y le falta NOMBRE"),
    ],
)
def test_changed_columns(names: tuple[str, ...], expected: str | None) -> None:
    assert changed_columns(_plan().tables[0], _columns(*names), "mariadb") == expected


@pytest.mark.parametrize("positions", [(0,), (99,), (-1,), (True,), ("1",)])
def test_positions_must_belong_to_the_plan(positions: tuple[Any, ...]) -> None:
    with pytest.raises(InvalidArgumentError) as raised:
        _plan().undo(fake_manager("mariadb"), positions)
    assert raised.value.code == "MIGRATE_UNDO_POSITION_INVALID"


def test_the_target_must_give_a_connection() -> None:
    with pytest.raises(InvalidArgumentTypeError) as raised:
        _plan().undo(FakeSource("mariadb"), (1,))
    assert raised.value.code == "MIGRATE_UNDO_NEEDS_CONNECTION"


def test_complete_ignores_what_was_already_gone() -> None:
    assert UndoResult("d", kept=(KeptObject("table", "T", "missing", "ya no existe"),)).complete
    assert not UndoResult("d", kept=(KeptObject("table", "T", "has_rows", "tiene filas"),)).complete


@pytest.mark.parametrize(
    ("engine", "expected"),
    [("mariadb", '`a``b"c]`'), ("mysql", '`a``b"c]`'), ("sqlserver", '[a`b"c]]]'), ("oracle", '"a`b""c]"'),
     ("postgresql", '"a`b""c]"')],
)  # fmt: skip
def test_names_are_quoted(engine: str, expected: str) -> None:
    assert quote_name('a`b"c]', engine) == expected


def test_it_never_forces_a_deletion() -> None:
    """Ni ``CASCADE``, ni ``PURGE``, ni claves sin comprobar, ni borrar la base: tampoco en un cambio futuro."""
    code = inspect.getsource(_undo.PlanUndoer)
    for forbidden in (
        "CASCADE",
        "PURGE",
        "foreign_key_checks = 0",
        "NOCHECK",
        "DROP DATABASE",
        "DROP SCHEMA",
        "TRUNCATE",
    ):
        assert forbidden not in code
