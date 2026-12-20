"""9.2.0 (L3): alternativa en línea para el texto nacional de SQL Server que acaba en ``NCLOB`` hacia Oracle.

Con ``MAX_STRING_SIZE=STANDARD`` (``oracle_max_string_size=4000``), ``NVARCHAR(n)``/``NCHAR(n)`` de más de 2000
caracteres va a ``NCLOB``. Las claves por desbordamiento ``NVARCHAR(>2000)``/``NCHAR(>2000)`` ofrecen
``VARCHAR2(n CHAR)``, con la longitud de cada columna. Con ``32767`` la columna no acaba en LOB y no hay elección.
"""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd.exceptions import InvalidArgumentError
from util_bbdd.migrate import MigrationPlanner
from util_bbdd.migrate._compat.type_choices import choice_for, is_overflow_key
from util_bbdd.migrate.ir.models import CanonicalColumn

from ._snapshot_source import col, fake_manager, fk, pk, table

pytestmark = pytest.mark.unit

_ALT = "VARCHAR2(n CHAR)"


def _plan_column(data_type: str, length: int, name: str = "txt", **planner_kw: Any) -> CanonicalColumn:
    objects = [
        table("T"),
        col("T", "id", 1, "int", "int", nullable=False),
        pk("T", "id"),
        col("T", "txt", 2, data_type, data_type, length=length),
        col("T", "corto", 3, "nvarchar", "nvarchar", length=100),
    ]
    planner = MigrationPlanner("sqlserver", "oracle", view_strategy="passthrough", **planner_kw)
    plan = planner.plan(fake_manager("sqlserver", *objects), "S")
    return next(c for c in plan.tables[0].columns if c.original_name == name)


def _codes(column: CanonicalColumn) -> list[str | None]:
    return [w.code for w in column.warnings]


class TestCatalog:
    def test_offered_with_standard_and_without_argument(self) -> None:
        for size in (None, 4000):
            choices = {
                c.source_type: c
                for c in MigrationPlanner.type_choices("sqlserver", "oracle", oracle_max_string_size=size)
            }
            for key in ("NVARCHAR(>2000)", "NCHAR(>2000)"):
                assert choices[key].default == "NCLOB"
                assert choices[key].alternatives == (_ALT,)
                assert choices[key].code == "TYPE_CHOICE_INLINE_TEXT_MAY_NOT_FIT"
                assert "profile_data" in choices[key].reason

    def test_not_offered_with_extended(self) -> None:
        keys = {
            c.source_type for c in MigrationPlanner.type_choices("sqlserver", "oracle", oracle_max_string_size=32767)
        }
        assert not any(is_overflow_key(k) for k in keys)
        assert "NVARCHAR(MAX)" in keys

    def test_other_pairs_have_no_overflow_keys(self) -> None:
        for source in ("mariadb", "postgresql"):
            assert not any(is_overflow_key(c.source_type) for c in MigrationPlanner.type_choices(source, "oracle"))

    @pytest.mark.parametrize(
        ("source_type", "length", "size", "expected"),
        [
            ("NVARCHAR", 3000, None, "NVARCHAR(>2000)"),
            ("nvarchar", 2001, 4000, "NVARCHAR(>2000)"),
            ("NVARCHAR", 4000, 4000, "NVARCHAR(>2000)"),
            ("NCHAR", 3000, 4000, "NCHAR(>2000)"),
            ("NVARCHAR", 2000, 4000, None),
            ("NCHAR", 1500, 4000, None),
            ("NVARCHAR", 3000, 32767, None),
            ("NVARCHAR", 5000, 4000, None),
            ("VARCHAR", 5000, 4000, None),
        ],
    )
    def test_choice_for(self, source_type: str, length: int, size: int | None, expected: str | None) -> None:
        choice = choice_for("sqlserver", "oracle", source_type, char_length=length, oracle_max_string_size=size)
        assert (choice.source_type if choice else None) == expected

    def test_max_key_wins(self) -> None:
        choice = choice_for("sqlserver", "oracle", "NVARCHAR", specific="NVARCHAR(MAX)", char_length=-1)
        assert choice is not None and choice.source_type == "NVARCHAR(MAX)"

    @pytest.mark.parametrize("target", [_ALT, "varchar2(n char)", "VARCHAR2(3000 CHAR)", "NCLOB"])
    def test_accepts(self, target: str) -> None:
        choice = choice_for("sqlserver", "oracle", "NVARCHAR", char_length=3000)
        assert choice is not None and choice.accepts(target)

    def test_render_uses_column_length(self) -> None:
        choice = choice_for("sqlserver", "oracle", "NVARCHAR", char_length=3000)
        assert choice is not None
        assert choice.render(_ALT, None, "oracle", char_length=3000) == "VARCHAR2(3000 CHAR)"
        assert choice.requested_length("VARCHAR2(3000 CHAR)") == 3000
        assert choice.requested_length(_ALT) is None
        assert not choice.accepts("VARCHAR2(4000)")


class TestPlan:
    @pytest.mark.parametrize("data_type", ["nvarchar", "nchar"])
    def test_default_unchanged_with_choice_available(self, data_type: str) -> None:
        column = _plan_column(data_type, 3000)
        assert column.target_type == "NCLOB"
        available = next(w for w in column.warnings if w.code == "TYPE_CHOICE_AVAILABLE")
        assert available.proposals == ("NCLOB", _ALT)
        assert "ORACLE_LENGTH_EXCEEDED" in _codes(column)

    def test_short_column_has_no_choice(self) -> None:
        assert "TYPE_CHOICE_AVAILABLE" not in _codes(_plan_column("nvarchar", 3000, name="corto"))

    def test_extended_has_no_choice(self) -> None:
        column = _plan_column("nvarchar", 3000, oracle_max_string_size=32767)
        assert column.target_type == "NVARCHAR2(3000)"
        assert "TYPE_CHOICE_AVAILABLE" not in _codes(column)

    @pytest.mark.parametrize("target", [_ALT, "varchar2(3000 char)"])
    def test_column_override(self, target: str) -> None:
        column = _plan_column("nvarchar", 3000, column_overrides={"T.txt": target})
        assert column.target_type == "VARCHAR2(3000 CHAR)"
        assert "TYPE_OVERRIDDEN" in _codes(column)
        assert "ORACLE_LENGTH_EXCEEDED" not in _codes(column)

    def test_column_override_wrong_length(self) -> None:
        with pytest.raises(InvalidArgumentError) as exc:
            _plan_column("nvarchar", 3000, column_overrides={"T.txt": "VARCHAR2(2500 CHAR)"})
        assert exc.value.code == "MIGRATE_COLUMN_OVERRIDE_INVALID"

    def test_column_override_short_column(self) -> None:
        with pytest.raises(InvalidArgumentError) as exc:
            _plan_column("nvarchar", 3000, column_overrides={"T.corto": _ALT})
        assert exc.value.code == "MIGRATE_COLUMN_OVERRIDE_NO_CHOICES"

    def test_column_override_with_extended(self) -> None:
        with pytest.raises(InvalidArgumentError) as exc:
            _plan_column("nvarchar", 3000, oracle_max_string_size=32767, column_overrides={"T.txt": _ALT})
        assert exc.value.code == "MIGRATE_COLUMN_OVERRIDE_NO_CHOICES"

    def test_type_override_by_key(self) -> None:
        overrides = {"NVARCHAR(>2000)": _ALT}
        assert _plan_column("nvarchar", 2500, type_overrides=overrides).target_type == "VARCHAR2(2500 CHAR)"
        assert _plan_column("nvarchar", 3000, name="corto", type_overrides=overrides).target_type == "NVARCHAR2(100)"

    def test_type_override_rejects_fixed_length(self) -> None:
        with pytest.raises(InvalidArgumentError) as exc:
            MigrationPlanner("sqlserver", "oracle", type_overrides={"NVARCHAR(>2000)": "VARCHAR2(3000 CHAR)"})
        assert exc.value.code == "MIGRATE_TYPE_OVERRIDE_INVALID"

    def test_internal_fk_takes_referenced_type(self) -> None:
        objects = [
            table("P"),
            col("P", "code", 1, "nvarchar", "nvarchar", length=3000, nullable=False),
            pk("P", "code"),
            table("H"),
            col("H", "id", 1, "int", "int", nullable=False),
            pk("H", "id"),
            col("H", "p_code", 2, "nvarchar", "nvarchar", length=3000),
            fk("H", "FK_H_P", ("p_code",), "P", ("code",), ref_schema="S"),
        ]
        planner = MigrationPlanner(
            "sqlserver", "oracle", view_strategy="passthrough", column_overrides={"P.code": _ALT}
        )
        plan = planner.plan(fake_manager("sqlserver", *objects), "S")
        types = {(t.original_name, c.original_name): c.target_type for t in plan.tables for c in t.columns}
        assert types[("P", "code")] == "VARCHAR2(3000 CHAR)"
        assert types[("H", "p_code")] == "VARCHAR2(3000 CHAR)"
        with pytest.raises(InvalidArgumentError) as exc:
            MigrationPlanner(
                "sqlserver", "oracle", view_strategy="passthrough", column_overrides={"H.p_code": _ALT}
            ).plan(fake_manager("sqlserver", *objects), "S")
        assert exc.value.code == "MIGRATE_COLUMN_OVERRIDE_FK_COLUMN"
