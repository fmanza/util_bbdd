"""``MigrationPlanner(column_overrides=...)``: tipo destino por columna (9.1.0, L3.6, TY-13 B5)."""

from __future__ import annotations

import json

from typing import Any

import pytest

from util_bbdd.exceptions import InvalidArgumentError, InvalidArgumentTypeError
from util_bbdd.migrate import MigrationPlan, MigrationPlanner

from ._snapshot_source import col, fake_manager, fk, pk, table


def _objects() -> list[Any]:
    """``PEDIDOS(ID, ALTA datetime(3), BAJA datetime(3), NOTA longtext)`` y ``LINEAS`` con FK a ``PEDIDOS.ALTA``."""
    return [
        table("PEDIDOS"),
        col("PEDIDOS", "ID", 1, "int", nullable=False),
        col("PEDIDOS", "ALTA", 2, "datetime(3)", "datetime", nullable=False),
        col("PEDIDOS", "BAJA", 3, "datetime(3)", "datetime"),
        col("PEDIDOS", "NOTA", 4, "longtext"),
        pk("PEDIDOS", "ID"),
        table("LINEAS"),
        col("LINEAS", "ID", 1, "int", nullable=False),
        col("LINEAS", "PEDIDO_ALTA", 2, "datetime(3)", "datetime"),
        pk("LINEAS", "ID"),
        fk("LINEAS", "FK_LINEAS_PEDIDOS", ("PEDIDO_ALTA",), "PEDIDOS", ("ALTA",), ref_schema="S"),
    ]


def _plan(**planner_kw: Any) -> MigrationPlan:
    planner = MigrationPlanner("mariadb", "oracle", view_strategy="passthrough", **planner_kw)
    return planner.plan(fake_manager("mariadb", *_objects()), "S")


def _types(plan: MigrationPlan) -> dict[tuple[str, str], str]:
    return {(t.name, c.original_name): c.target_type for t in plan.tables for c in t.columns}


def _codes(plan: MigrationPlan, table_name: str, column: str) -> list[str | None]:
    found = next(c for t in plan.tables if t.name == table_name for c in t.columns if c.original_name == column)
    return [w.code for w in found.warnings if w.category == "TYPE"]


class TestApply:
    def test_without_option_ddl_and_fingerprint_do_not_change(self) -> None:
        base = _plan()
        empty = _plan(column_overrides={})
        assert base.fingerprint() == empty.fingerprint()
        assert base.column_overrides == {}

    def test_only_the_chosen_column_changes(self) -> None:
        base = _types(_plan())
        plan = _plan(column_overrides={"PEDIDOS.BAJA": "DATE"})
        types = _types(plan)

        assert types[("PEDIDOS", "BAJA")] == "DATE"
        assert types[("PEDIDOS", "ALTA")] == base[("PEDIDOS", "ALTA")] != "DATE"
        assert _codes(plan, "PEDIDOS", "BAJA") == ["TYPE_OVERRIDDEN", "TYPE_CHOICE_AVAILABLE"]
        assert any("BAJA" in s and "DATE" in s for s in plan.emit_statements())
        assert plan.fingerprint() != _plan().fingerprint()

    def test_wins_over_type_overrides(self) -> None:
        plan = _plan(type_overrides={"DATETIME": "TIMESTAMP"}, column_overrides={"S.PEDIDOS.BAJA": "DATE"})
        types = _types(plan)

        assert types[("PEDIDOS", "BAJA")] == "DATE"
        assert types[("PEDIDOS", "ALTA")] == "TIMESTAMP(3)"
        overridden = next(w for w in plan.warnings if w.code == "TYPE_OVERRIDDEN" and w.column == "BAJA")
        assert "column_overrides['S.PEDIDOS.BAJA']" in overridden.message

    def test_referenced_column_carries_the_fk(self) -> None:
        types = _types(_plan(column_overrides={"PEDIDOS.ALTA": "DATE"}))
        assert types[("PEDIDOS", "ALTA")] == types[("LINEAS", "PEDIDO_ALTA")] == "DATE"

    def test_names_match_without_case_and_default_is_accepted(self) -> None:
        plan = _plan(column_overrides={"pedidos.baja": "timestamp"})
        assert _types(plan)[("PEDIDOS", "BAJA")] == "TIMESTAMP(3)"

    def test_round_trip(self) -> None:
        plan = _plan(column_overrides={"PEDIDOS.BAJA": "DATE"})
        data = json.loads(json.dumps(plan.to_dict()))
        restored = MigrationPlan.from_dict(data)

        assert data["column_overrides"] == {"PEDIDOS.BAJA": "DATE"}
        assert restored.column_overrides == plan.column_overrides
        assert restored.statements_sha256() == plan.statements_sha256()

    def test_plan_saved_without_the_field_still_loads(self) -> None:
        data = json.loads(json.dumps(_plan().to_dict()))
        del data["column_overrides"]
        assert MigrationPlan.from_dict(data).column_overrides == {}


class TestChoiceAvailable:
    def test_eligible_columns_get_the_proposals(self) -> None:
        plan = _plan()
        warning = next(w for w in plan.warnings if w.code == "TYPE_CHOICE_AVAILABLE" and w.column == "BAJA")

        assert warning.severity == "INFO"
        assert warning.table == "PEDIDOS"
        assert "DATE" in warning.proposals
        assert "TIMESTAMP" in warning.proposals

    def test_internal_fk_and_columns_without_choices_get_none(self) -> None:
        plan = _plan()
        assert "TYPE_CHOICE_AVAILABLE" not in _codes(plan, "LINEAS", "PEDIDO_ALTA")
        assert "TYPE_CHOICE_AVAILABLE" not in _codes(plan, "PEDIDOS", "ID")


class TestValidation:
    @pytest.mark.parametrize("key", ["BAJA", "A.B.C.D", "PEDIDOS.", ".BAJA"])
    def test_key_shape(self, key: str) -> None:
        with pytest.raises(InvalidArgumentError) as info:
            MigrationPlanner("mariadb", "oracle", column_overrides={key: "DATE"})
        assert info.value.code == "MIGRATE_COLUMN_OVERRIDE_KEY_INVALID"

    def test_not_text(self) -> None:
        with pytest.raises(InvalidArgumentTypeError) as info:
            MigrationPlanner("mariadb", "oracle", column_overrides={"PEDIDOS.BAJA": 1})  # type: ignore[dict-item]
        assert info.value.code == "MIGRATE_COLUMN_OVERRIDE_NOT_TEXT"

    def test_extended_varchar2_needs_the_option(self) -> None:
        with pytest.raises(InvalidArgumentError) as info:
            MigrationPlanner("mariadb", "oracle", column_overrides={"PEDIDOS.NOTA": "VARCHAR2(32767 CHAR)"})
        assert info.value.code == "MIGRATE_TYPE_OVERRIDE_NEEDS_EXTENDED"

    @pytest.mark.parametrize(
        ("overrides", "code"),
        [
            ({"PEDIDOS.NO_EXISTE": "DATE"}, "MIGRATE_COLUMN_OVERRIDE_UNKNOWN_COLUMN"),
            ({"OTRO.PEDIDOS.BAJA": "DATE"}, "MIGRATE_COLUMN_OVERRIDE_UNKNOWN_COLUMN"),
            ({"LINEAS.PEDIDO_ALTA": "DATE"}, "MIGRATE_COLUMN_OVERRIDE_FK_COLUMN"),
            ({"PEDIDOS.ID": "NUMBER"}, "MIGRATE_COLUMN_OVERRIDE_NO_CHOICES"),
            ({"PEDIDOS.BAJA": "CLOB"}, "MIGRATE_COLUMN_OVERRIDE_INVALID"),
        ],
    )
    def test_checked_against_the_schema_when_planning(self, overrides: dict[str, str], code: str) -> None:
        with pytest.raises(InvalidArgumentError) as info:
            _plan(column_overrides=overrides)
        assert info.value.code == code
        assert info.value.params["key"] == next(iter(overrides))

    def test_alternative_the_target_version_lacks(self) -> None:
        objects = [
            table("T"),
            col("T", "ID", 1, "int", nullable=False),
            col("T", "ACTIVO", 2, "tinyint(1)"),
            pk("T", "ID"),
        ]
        planner = MigrationPlanner(
            "mariadb",
            "oracle",
            view_strategy="passthrough",
            target_version="19",
            column_overrides={"T.ACTIVO": "BOOLEAN"},
        )
        with pytest.raises(InvalidArgumentError) as info:
            planner.plan(fake_manager("mariadb", *objects), "S")
        assert info.value.code == "MIGRATE_COLUMN_OVERRIDE_UNAVAILABLE"
