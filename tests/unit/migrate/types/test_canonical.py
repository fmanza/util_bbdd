"""``CanonicalType`` (R-1 de TY-11): atributos válidos por concepto e inmutabilidad."""

from __future__ import annotations

import dataclasses

import pytest

from util_bbdd.migrate._types import CanonicalType, TypeKind

pytestmark = pytest.mark.unit


class TestValid:
    @pytest.mark.parametrize(
        "kwargs",
        [
            {"kind": TypeKind.TEXT, "length": 100, "length_unit": "CHAR"},
            {"kind": TypeKind.TEXT, "unlimited": True, "national": True},
            {"kind": TypeKind.TEXT, "length": 10, "fixed": True},
            {"kind": TypeKind.BINARY, "length": 16, "fixed": True},
            {"kind": TypeKind.BITS, "length": 70, "fixed": True},
            {"kind": TypeKind.INTEGER, "byte_size": 3, "unsigned": True, "display_width": 9},
            {"kind": TypeKind.BOOLEAN, "display_width": 1},
            {"kind": TypeKind.DECIMAL, "precision": 5, "scale": -2},
            {"kind": TypeKind.DECIMAL, "scale": 0},
            {"kind": TypeKind.DECIMAL},
            {"kind": TypeKind.FLOAT, "byte_size": 8, "precision": 53},
            {"kind": TypeKind.MONEY, "precision": 19, "scale": 4},
            {"kind": TypeKind.DATETIME, "fsp": 9, "time_zone": "offset"},
            {"kind": TypeKind.TIME, "fsp": 0, "time_zone": "none"},
            {"kind": TypeKind.INTERVAL_DAY_SECOND, "precision": 2, "fsp": 6},
            {"kind": TypeKind.INTERVAL_YEAR_MONTH, "precision": 2},
            {"kind": TypeKind.ENUM, "values": ("a", "b")},
            {"kind": TypeKind.SET, "values": ("x",)},
            {"kind": TypeKind.JSON, "binary_json": True},
            {"kind": "uuid"},
        ],
    )
    def test_accepted(self, kwargs: dict[str, object]) -> None:
        canonical = CanonicalType(**kwargs, source_type="X")  # type: ignore[arg-type]
        assert canonical.kind == kwargs["kind"]

    def test_frozen_and_hashable(self) -> None:
        canonical = CanonicalType(TypeKind.ENUM, values=("a", "b"))
        with pytest.raises(dataclasses.FrozenInstanceError):
            canonical.kind = TypeKind.SET  # type: ignore[misc]
        assert hash(canonical) == hash(CanonicalType(TypeKind.ENUM, values=("a", "b")))


class TestInvalid:
    @pytest.mark.parametrize(
        ("kwargs", "detail"),
        [
            ({"kind": TypeKind.DATE, "fsp": 3}, "fsp solo en"),
            ({"kind": TypeKind.TEXT, "unsigned": True}, "unsigned solo en"),
            ({"kind": TypeKind.INTEGER, "length": 4}, "length solo en"),
            ({"kind": TypeKind.BINARY, "length_unit": "CHAR"}, "length_unit solo en"),
            ({"kind": TypeKind.BINARY, "national": True}, "national solo en"),
            ({"kind": TypeKind.DATE, "fixed": True}, "fixed solo en"),
            ({"kind": TypeKind.TEXT, "precision": 3}, "precision solo en"),
            ({"kind": TypeKind.FLOAT, "scale": 2}, "scale solo en"),
            ({"kind": TypeKind.DATE, "time_zone": "offset"}, "time_zone solo en"),
            ({"kind": TypeKind.DECIMAL, "display_width": 4}, "display_width solo en"),
            ({"kind": TypeKind.TEXT, "values": ("a",)}, "values solo en"),
            ({"kind": TypeKind.TEXT, "binary_json": True}, "binary_json solo en"),
            ({"kind": TypeKind.DECIMAL, "byte_size": 4}, "byte_size solo en"),
            ({"kind": TypeKind.TEXT, "length": 0}, "debe ser positiva"),
            ({"kind": TypeKind.TEXT, "length": 5, "unlimited": True}, "se excluyen"),
            ({"kind": TypeKind.BINARY, "unlimited": True, "fixed": True}, "se excluyen"),
            ({"kind": TypeKind.INTEGER, "byte_size": 16}, "byte_size 16"),
            ({"kind": TypeKind.FLOAT, "byte_size": 2}, "byte_size 2"),
            ({"kind": TypeKind.DECIMAL, "precision": 0}, "debe ser positiva"),
            ({"kind": TypeKind.DATETIME, "fsp": 10}, "fuera de 0..9"),
            ({"kind": TypeKind.INTEGER, "display_width": -1}, "no puede ser negativo"),
            ({"kind": TypeKind.ENUM}, "necesitan values"),
            ({"kind": TypeKind.SET, "values": ()}, "necesitan values"),
            ({"kind": TypeKind.ENUM, "values": ["a"]}, "debe ser una tupla"),
        ],
    )
    def test_rejected(self, kwargs: dict[str, object], detail: str) -> None:
        with pytest.raises(ValueError, match=detail):
            CanonicalType(**kwargs)  # type: ignore[arg-type]

    def test_unknown_kind(self) -> None:
        with pytest.raises(ValueError):
            CanonicalType("no_existe")  # type: ignore[arg-type]
