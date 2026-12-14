"""Readiness en el idioma pedido y ``error_code`` (8.0.0, U-14.3)."""

from __future__ import annotations

import asyncio
import json

from pathlib import Path
from typing import get_args

import pytest

from util_bbdd import SyncDatabaseManager
from util_bbdd._core.i18n import CATALOG_ROOT
from util_bbdd.connection._advisory import EngineReadinessReport, ReadinessErrorCode
from util_bbdd.connection.performance_advisor import EngineReadinessAdvisor
from util_bbdd.exceptions import InvalidArgumentError


def _catalog(locale: str) -> dict[str, str]:
    return json.loads(Path(CATALOG_ROOT / locale / "advisor.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("locale", ["es", "en"])
def test_every_error_code_has_text(locale: str) -> None:
    catalog = _catalog(locale)
    assert all(code.lower() in catalog for code in get_args(ReadinessErrorCode))


def test_static_only_report_in_english() -> None:
    report = EngineReadinessAdvisor().assess("mysql", {"pool_size": 2}, locale="en")
    assert (report.locale, report.error_code, report.error_params) == ("en", "READINESS_STATIC_ONLY", {})
    assert report.error == "No engine: static checks only"
    finding = next(f for f in report.findings if f.code == "mysql_pool_size_min")
    assert finding.recommendation == _catalog("en")["mysql_pool_size_min"]


def test_default_locale_is_spanish() -> None:
    report = EngineReadinessAdvisor().assess("mysql", {"pool_size": 2})
    assert report.locale == "es"
    assert report.error == "Sin engine: solo checks estáticos"


def test_in_locale_round_trip_keeps_codes() -> None:
    report = EngineReadinessAdvisor().assess("postgresql", {"pool_size": 2})
    back = report.in_locale("en").in_locale("es")
    assert [f.recommendation for f in back.findings] == [f.recommendation for f in report.findings]


def test_unsupported_locale() -> None:
    with pytest.raises(InvalidArgumentError) as info:
        EngineReadinessAdvisor().assess("mysql", {}, locale="fr")
    assert info.value.code == "LOCALE_UNSUPPORTED"


def test_unsupported_locale_async() -> None:
    with pytest.raises(InvalidArgumentError):
        asyncio.run(EngineReadinessAdvisor().assess_async("mysql", {}, locale="fr"))


def test_no_connection_keeps_only_exception_type() -> None:
    from sqlalchemy import create_engine

    engine = create_engine("postgresql+psycopg://u:secreto@127.0.0.1:1/db", connect_args={"connect_timeout": 1})
    report = EngineReadinessAdvisor().assess("postgresql", {}, engine=engine, locale="en")
    assert report.error_code == "READINESS_NO_CONNECTION"
    assert set(report.error_params) == {"exception"}
    assert "secreto" not in (report.error or "")
    assert report.error == f"No connection for the dynamic checks ({report.error_params['exception']})"


def test_manager_readiness_in_english() -> None:
    with SyncDatabaseManager("sqlite", {"database": ":memory:"}) as manager:
        report = manager.get_engine_readiness(locale="en")
    assert (report.locale, report.dynamic, report.error_code, report.error) == ("en", True, None, None)


def test_manager_readiness_rejects_locale() -> None:
    with SyncDatabaseManager("sqlite", {"database": ":memory:"}) as manager, pytest.raises(InvalidArgumentError):
        manager.get_engine_readiness(locale="xx")


def test_current_carries_no_sentence() -> None:
    report = EngineReadinessAdvisor().assess("oracle", {"service_name": "x"})
    assert all(not any(ch.isspace() for ch in f.current) for f in report.findings), report.findings


def test_report_is_frozen_and_error_is_derived() -> None:
    report = EngineReadinessReport(
        db_type="mysql",
        findings=(),
        checked_at=EngineReadinessAdvisor().assess("mysql", {}).checked_at,
        dynamic=False,
        supported=True,
        error_code="READINESS_INTERNAL_ERROR",
        error_params={"exception": "KeyError"},
        locale="en",
    )
    assert report.error == "The engine could not be checked (KeyError)"
