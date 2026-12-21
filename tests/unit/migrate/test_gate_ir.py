"""Puerta de equivalencia de tipos, G-1 y G-3 (IR): los dorados de integración planificados sin base de datos.

Ver ``_gate.py``. G-1 compara con la clave ``ddl`` del dorado (lo que fija la integración contra el banco); G-3 fija
además los avisos completos y la huella en ``tests/fixtures/migrate_gate/ir_plans.json``.
"""

from __future__ import annotations

from typing import Any

import pytest

from . import _gate

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(("source", "target"), _gate.golden_pairs())
def test_tables_ddl_and_warning_keys_match_golden(source: str, target: str, type_engine: str) -> None:
    plan = _gate.plan_golden(source, target)
    ddl = plan.emit_ddl().splitlines()
    expected = _gate.golden(source)["ddl"][target]
    assert _gate.tables_part(ddl) == _gate.tables_part(expected["ddl"])
    assert sorted({f"{w.code}:{w.table}:{w.column}" for w in plan.warnings}) == expected["warnings"]


def test_full_warnings_and_fingerprint(type_engine: str) -> None:
    snapshot: dict[str, Any] = {
        "cases": {
            f"{source}>{target}": _gate.plan_snapshot(_gate.plan_golden(source, target), statements=False)
            for source, target in _gate.golden_pairs()
        }
    }
    _gate.check_snapshot("ir_plans", snapshot)
