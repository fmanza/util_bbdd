"""9.2.0 (L5, TY-13 B6): ``ENUM`` de MariaDB/MySQL con sus valores en el destino.

El IR guarda los valores de ``enum(...)``/``set(...)``. Sin elección, el DDL no cambia (texto sin restricción). La
alternativa ``... CHECK`` (``type_overrides``/``column_overrides``) emite texto del largo del valor más largo con
``CHECK (columna IN (...))`` en PostgreSQL, SQL Server y Oracle. ``SET`` no tiene elección: un ``CHECK`` de conjuntos
no es fiable.
"""

from __future__ import annotations

import json

from typing import Any

import pytest

from util_bbdd.exceptions import InvalidArgumentError
from util_bbdd.migrate import MigrationPlan, MigrationPlanner
from util_bbdd.migrate.emitters._check import check_in

from ._snapshot_source import col, fake_manager, pk, table

pytestmark = pytest.mark.unit

_ENUM = "enum('a','b,c','it''s')"
_VALUES = ["a", "b,c", "it's"]


def _plan(target: str, source: str = "mariadb", data_type: str = _ENUM, **planner_kw: Any) -> MigrationPlan:
    objects = [
        table("T"),
        col("T", "id", 1, "int", "int", nullable=False),
        pk("T", "id"),
        col("T", "estado", 2, data_type, data_type.split("(")[0], nullable=False),
    ]
    planner = MigrationPlanner(source, target, view_strategy="passthrough", **planner_kw)
    return planner.plan(fake_manager(source, *objects), "S")


def _column(plan: MigrationPlan, name: str = "estado") -> Any:
    return next(c for c in plan.tables[0].columns if c.original_name == name)


def _create(plan: MigrationPlan) -> str:
    return next(s for s in plan.emit_statements() if s.lstrip().upper().startswith("CREATE TABLE"))


class TestExtractor:
    def test_values_with_quotes_and_commas(self) -> None:
        plan = _plan("postgresql")
        column = _column(plan)
        assert column.enum_values == _VALUES
        assert column.char_length == 4
        assert column.check_values is None

    def test_set_keeps_its_values(self) -> None:
        assert _column(_plan("postgresql", data_type="set('x','y')")).enum_values == ["x", "y"]

    def test_other_types_have_no_values(self) -> None:
        assert _column(_plan("postgresql"), "id").enum_values is None


class TestCatalog:
    @pytest.mark.parametrize(
        ("target", "default", "alternative"),
        [
            ("postgresql", "TEXT", "VARCHAR(n) CHECK"),
            ("sqlserver", "NVARCHAR(255)", "NVARCHAR(n) CHECK"),
            ("oracle", "VARCHAR2(255 CHAR)", "VARCHAR2(n CHAR) CHECK"),
        ],
    )
    def test_enum_choice(self, target: str, default: str, alternative: str) -> None:
        for source in ("mariadb", "mysql"):
            choice = next(c for c in MigrationPlanner.type_choices(source, target) if c.source_type == "ENUM")
            assert (choice.default, choice.alternatives) == (default, (alternative,))
            assert choice.code == "TYPE_CHOICE_ENUM_CHECK"

    def test_set_has_no_choice(self) -> None:
        with pytest.raises(InvalidArgumentError) as exc:
            MigrationPlanner("mariadb", "postgresql", type_overrides={"SET": "VARCHAR(n) CHECK"})
        assert exc.value.code == "MIGRATE_TYPE_OVERRIDE_NO_CHOICES"


class TestPlan:
    @pytest.mark.parametrize("target", ["postgresql", "sqlserver", "oracle"])
    def test_default_ddl_has_no_check(self, target: str) -> None:
        plan = _plan(target)
        assert "CHECK (" not in _create(plan)  # el comentario del mapeo ya habla de CHECK
        assert "TYPE_CHOICE_AVAILABLE" in [w.code for w in _column(plan).warnings]

    @pytest.mark.parametrize(
        ("target", "expected"),
        [
            ("postgresql", """"estado" VARCHAR(4) NOT NULL CHECK ("estado" IN ('a', 'b,c', 'it''s'))"""),
            ("sqlserver", "[estado] NVARCHAR(4) NOT NULL CHECK ([estado] IN (N'a', N'b,c', N'it''s'))"),
            ("oracle", """"ESTADO" VARCHAR2(4 CHAR) NOT NULL CHECK ("ESTADO" IN ('a', 'b,c', 'it''s'))"""),
        ],
    )
    def test_type_override_emits_check(self, target: str, expected: str) -> None:
        alternative = next(
            c for c in MigrationPlanner.type_choices("mariadb", target) if c.source_type == "ENUM"
        ).alternatives[0]
        plan = _plan(target, type_overrides={"ENUM": alternative})
        assert expected in _create(plan)
        assert _column(plan).check_values == _VALUES
        assert "TYPE_OVERRIDDEN" in [w.code for w in _column(plan).warnings]

    def test_column_override_with_length(self) -> None:
        plan = _plan("postgresql", column_overrides={"T.estado": "varchar(4) check"})
        assert "VARCHAR(4) NOT NULL CHECK" in _create(plan)

    def test_column_override_wrong_length(self) -> None:
        with pytest.raises(InvalidArgumentError) as exc:
            _plan("postgresql", column_overrides={"T.estado": "VARCHAR(10) CHECK"})
        assert exc.value.code == "MIGRATE_COLUMN_OVERRIDE_INVALID"

    def test_column_override_back_to_default(self) -> None:
        plan = _plan("postgresql", column_overrides={"T.estado": "TEXT"})
        assert _column(plan).check_values is None
        assert "CHECK (" not in _create(plan)

    def test_round_trip_keeps_the_check(self) -> None:
        plan = _plan("postgresql", type_overrides={"ENUM": "VARCHAR(n) CHECK"})
        loaded = MigrationPlan.from_dict(json.loads(json.dumps(plan.to_dict())))
        assert loaded.emit_statements() == plan.emit_statements()
        assert _column(loaded).check_values == _VALUES

    def test_plan_of_9_1_without_the_new_fields_still_loads(self) -> None:
        plan = _plan("postgresql")
        data = plan.to_dict()
        for column in data["tables"][0]["columns"]:
            column.pop("enum_values")
            column.pop("check_values")
        assert MigrationPlan.from_dict(data).emit_statements() == plan.emit_statements()


def test_check_in_helper() -> None:
    assert check_in('"c"', None) is None
    assert check_in('"c"', []) is None
    assert check_in("[c]", ["x"], national=True) == "CHECK ([c] IN (N'x'))"
