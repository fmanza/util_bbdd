"""Recomendaciones de ``EngineReadinessAdvisor`` en el idioma de la salida (I-1, 6.0.0)."""

from __future__ import annotations

import ast
import json

from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

import pytest

from _leftovers import spanish_hits

from util_bbdd._core.i18n import Translator
from util_bbdd.audit.readiness import ReadinessRows
from util_bbdd.connection import EngineReadinessAdvisor
from util_bbdd.connection._advisory import AdvisoryFinding, EngineReadinessReport, ReadinessErrorCode, advice
from util_bbdd.connection._readiness_checks import CHECKS
from util_bbdd.connection.readiness_catalog import _key as _catalog_key

SRC = Path(__file__).resolve().parents[3] / "src" / "util_bbdd"
CATALOG_ES = json.loads((SRC / "data" / "i18n" / "es" / "advisor.json").read_text(encoding="utf-8"))
CATALOG_EN = json.loads((SRC / "data" / "i18n" / "en" / "advisor.json").read_text(encoding="utf-8"))


def _source_strings() -> set[str]:
    found: set[str] = set()
    for path in (SRC / "connection").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.add(node.value)
    return found


def test_every_catalog_key_is_used_and_every_used_key_exists() -> None:
    # Los motivos del informe (8.0.0) se buscan como ``error_code.lower()``: sus claves salen del Literal.
    by_error_code = {code.lower() for code in get_args(ReadinessErrorCode)}
    # Los textos del catálogo del readiness (8.0.0) se buscan por el id de cada comprobación del registro.
    by_check = {_catalog_key(check_id, part) for check_id in CHECKS for part in ("what", "why")}
    used = {key for key in _source_strings() if key in CATALOG_ES} | by_error_code | by_check
    assert used == set(CATALOG_ES)


def test_advice_builds_the_spanish_text_from_the_catalog() -> None:
    finding = AdvisoryFinding(level="WARNING", param="pool_size", current="2", **advice("mysql_pool_size_min"))

    assert finding.recommendation == CATALOG_ES["mysql_pool_size_min"]
    assert finding.recommendation_in(Translator("en")) == CATALOG_EN["mysql_pool_size_min"]
    assert advice("") == {"recommendation": "", "code": "", "params": {}}


def test_finding_without_code_keeps_its_text_in_any_language() -> None:
    finding = AdvisoryFinding(level="INFO", param="x", current="1", recommendation="texto libre")
    assert finding.recommendation_in(Translator("en")) == "texto libre"


@pytest.mark.parametrize("db_type", ["postgresql", "mysql", "sqlserver", "oracle", "sqlite"])
def test_static_findings_render_in_english_without_spanish(db_type: str) -> None:
    conn_params = {
        "pool_size": 2,
        "pool_timeout": 3,
        "max_overflow": 1,
        "write_timeout": 5,
        "read_timeout": 5,
        "keepalives": False,
        "sslmode": "disable",
        "max_lifetime": 60,
        "use_mars": False,
        "timeout": 1,
        "database": ":memory:",
        "autocommit": True,
    }
    report = EngineReadinessAdvisor().assess(db_type, conn_params)
    with_text = [f for f in report.findings if f.recommendation]
    assert with_text, db_type

    rows = ReadinessRows.from_report(report, Translator("en")).rows
    for _level, _param, _current, text in rows:
        assert not spanish_hits(text), text
    assert {f.code for f in with_text} <= set(CATALOG_EN)


def test_readiness_rows_in_spanish_keep_the_previous_text() -> None:
    finding = AdvisoryFinding(level="WARNING", param="read_timeout", current="5s", **advice("mysql_read_timeout_min"))
    report = EngineReadinessReport(
        db_type="mysql", findings=(finding,), checked_at=datetime.now(UTC), dynamic=False, supported=True
    )

    assert ReadinessRows.from_report(report).rows[0][3] == "Recomendado ≥30 s"
    assert ReadinessRows.from_report(report, Translator("en")).rows[0][3] == "≥30 s recommended"
