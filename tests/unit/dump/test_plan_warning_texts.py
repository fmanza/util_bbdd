"""Textos de los avisos de la vista previa del volcado en los dos idiomas (10.0.0)."""

from __future__ import annotations

import json
import re

from collections.abc import Iterable
from pathlib import Path
from typing import get_args

import pytest

from sqlalchemy import Column, ForeignKey, Integer, MetaData, String, Table, create_engine, types

from util_bbdd._core.i18n import CATALOG_ROOT
from util_bbdd.dump import DumpConfig, DumpOrchestrator, DumpPlanWarning, DumpWarningCode
from util_bbdd.dump._engine_warnings import sqlite_source_key
from util_bbdd.dump._value_policies import type_warnings

pytestmark = pytest.mark.unit

SOURCE = Path(__file__).resolve().parents[3] / "src" / "util_bbdd" / "dump"

# Los mensajes en español son los de antes de la 10.0.0, letra por letra: hay quien los muestra o los guarda.
CASES: list[tuple[str, str, dict[str, object], str, str]] = [
    (
        "CONSISTENT_READ_NON_TRANSACTIONAL",
        "consistent_read_non_transactional",
        {"storage": "MyISAM"},
        "La tabla es MyISAM, no InnoDB: queda fuera de la lectura consistente.",
        "The table is MyISAM, not InnoDB: it is left out of the consistent read.",
    ),
    (
        "CONSTRAINTS_NOT_MANAGED",
        "constraints_not_managed",
        {"engine": "hsqldb"},
        "El destino hsqldb no admite desactivar constraints: se carga con ellas activas.",
        "The hsqldb target does not support disabling constraints: data is loaded with them enabled.",
    ),
    (
        "GENERATED_TARGET_COLUMNS",
        "generated_target_columns",
        {"columns": "a, b"},
        "Columnas que calcula el motor en el destino (no se copian): a, b.",
        "Columns computed by the engine in the target (not copied): a, b.",
    ),
    (
        "TRUNCATE_OUTSIDE_CHILDREN",
        "truncate_children_blocked",
        {"tables": "h"},
        "Tablas del destino que no se vuelcan y dependen de ella por FK: h; si el destino no deja vaciarla, o al "
        "vaciarla cambiarían filas de esas tablas, no se vacía ni se carga.",
        "Target tables that are not dumped and depend on it through FKs: h; if the target refuses to empty it, or "
        "emptying it would change rows in those tables, it is neither emptied nor loaded.",
    ),
    (
        "TRUNCATE_CHILDREN_UNKNOWN",
        "truncate_children_unknown",
        {},
        "El usuario no ve todas las tablas de la base de destino: si alguna que no ve depende por FK de una que se vacía, "
        "sus filas quedan huérfanas y este plan no lo dice.",
        "The user cannot see every table in the target database: if one it cannot see depends through an FK on a table "
        "that is emptied, its rows are orphaned and this plan does not say so.",
    ),
    (
        "TYPE_UNSUPPORTED_SOURCE",
        "unsupported_source",
        {"column": "c", "policy": "error"},
        "c: tipo que el volcado no sabe leer (unsupported_columns='error').",
        "c: type that the dump cannot read (unsupported_columns='error').",
    ),
]


@pytest.mark.parametrize(("code", "key", "params", "spanish", "english"), CASES)
def test_texts(code: DumpWarningCode, key: str, params: dict[str, object], spanish: str, english: str) -> None:
    warning = DumpPlanWarning.from_catalog(code, key, "t", **params)

    assert (warning.code, warning.table, warning.message) == (code, "t", spanish)
    assert warning.localized() == warning.localized("es") == spanish
    assert warning.localized("en") == english


@pytest.mark.parametrize(
    ("source", "target", "dialect", "spanish"),
    [
        (types.String(200), types.String(50), "mysql", "c: texto de 200 a 50 caracteres."),
        (types.Numeric(10, 2), types.Numeric(8, 2), "mysql", "c: NUMERIC(10,2) a NUMERIC(8,2)."),
        (types.LargeBinary(), types.String(50), "mysql", "c: LOB a una columna de 50."),
        (types.DateTime(timezone=True), types.DateTime(), "mysql", "c: fecha con zona a una columna sin zona."),
        (
            types.DateTime(timezone=True),
            types.DateTime(timezone=True),
            "postgresql",
            "c: Oracle entrega la fecha con zona sin ella (timezone_policy='naive'); el destino la guarda en la zona de "
            "su sesión. timezone_policy='utc' conserva el instante.",
        ),
        (types.String(5), types.String(5), "oracle", "c: Oracle guarda '' como NULL y la columna es NOT NULL."),
    ],
)
def test_type_warning_texts(source: object, target: object, dialect: str, spanish: str) -> None:
    (code, key, params) = type_warnings(
        {"name": "c", "type": source},
        {"name": "c", "type": target, "nullable": False},
        dialect,
        empty_string_policy="null",
        source_dialect="oracle" if dialect == "postgresql" else "mysql",
    )[0]

    warning = DumpPlanWarning.from_catalog(code, key, "t", **params)

    assert warning.message == spanish
    assert warning.localized("en") != spanish and "{" not in warning.localized("en")


def test_every_catalog_text_is_used_and_every_code_has_one() -> None:
    catalog = json.loads((CATALOG_ROOT / "es" / "dump.json").read_text(encoding="utf-8"))
    keys = {key.removeprefix("warning.") for key in catalog if key.startswith("warning.")}
    code = "".join(
        (SOURCE / name).read_text(encoding="utf-8")
        for name in ("_planning.py", "_value_policies.py", "_engine_warnings.py")
    )

    assert {key for key in keys if f'"{key}"' not in code} == set()
    assert {value for value in get_args(DumpWarningCode) if f'"{value}"' not in code} == set()
    assert not re.search(r"\bDumpPlanWarning\(", code), "los avisos se construyen con from_catalog"


def test_warning_with_only_message_keeps_it() -> None:
    warning = DumpPlanWarning("MISSING_TARGET", "texto propio", "t")

    assert warning.localized("en") == "texto propio"
    assert warning == DumpPlanWarning("MISSING_TARGET", "texto propio", "t")
    with pytest.raises(ValueError, match="Idioma no soportado"):
        warning.localized("fr")  # type: ignore[arg-type]


def test_warnings_stay_hashable() -> None:
    first, second = (DumpPlanWarning.from_catalog("FK_CYCLE", "fk_cycle", tables="a, b") for _ in range(2))

    assert len({first, second}) == 1


def test_braces_in_names_are_not_placeholders() -> None:
    warning = DumpPlanWarning.from_catalog("SKIPPED_COLUMNS", "skipped_columns", "t", columns="{raro}, %s")

    assert "{raro}, %s" in warning.message and "{raro}, %s" in warning.localized("en")


def _names(warnings: Iterable[DumpPlanWarning]) -> dict[str, DumpPlanWarning]:
    return {warning.code: warning for warning in warnings}


def test_real_plan_can_be_read_in_english(tmp_path: Path) -> None:
    source, target = (create_engine(f"sqlite:///{tmp_path / name}.db") for name in ("a", "b"))
    origin = MetaData()
    Table("p", origin, Column("id", Integer, primary_key=True), Column("n", String(200)), Column("x", Integer))
    Table("h", origin, Column("id", Integer, primary_key=True), Column("p", ForeignKey("p.id")))
    origin.create_all(source)
    destination = MetaData()
    Table("p", destination, Column("id", Integer, primary_key=True), Column("n", String(50)))
    destination.create_all(target)

    plan = DumpOrchestrator(DumpConfig(source, target, output_dir=tmp_path)).plan()

    found = _names(plan.warnings)
    assert {"MISSING_TARGET", "SKIPPED_COLUMNS", "TYPE_NARROWING", "SQLITE_SOURCE"} <= set(found)
    assert found["TYPE_NARROWING"].localized("en") == "n: text from 200 to 50 characters."
    assert all(warning.localized("en") != warning.message for warning in plan.warnings)
    assert found["SQLITE_SOURCE"].key == f"dump.warning.{sqlite_source_key('sqlite')}"
    source.dispose()
    target.dispose()
