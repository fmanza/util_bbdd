"""Un ``DOMAIN`` de PostgreSQL se lee y se avisa como su tipo base (DP-10, 10.6.0).

Antes no casaba con ninguna regla: un ``DOMAIN`` sobre ``interval`` guardaba ``32 days`` por ``1 mon 2 days`` y uno sobre
JSON perdía dígitos, con ``success``. Los valores reales, en ``tests/integration/test_dump_exact_column_names.py``.
"""

from __future__ import annotations

import datetime as dt

from typing import Any

import pytest

from sqlalchemy import Date, String
from sqlalchemy.dialects import postgresql as pg

from util_bbdd.dump._source_reader import _sqlite_temporal_parsers
from util_bbdd.dump._value_policies import blocks_server_copy, build_chunk_policy, projection, type_warnings

pytestmark = pytest.mark.unit

BASES = [pg.JSON(), pg.JSONB(), pg.INTERVAL(), pg.MONEY(), pg.TIMESTAMP(timezone=True), pg.INET(), pg.BIT(3), String(5)]


def _col(type_: Any) -> dict[str, Any]:
    return {"name": "c", "type": type_, "nullable": True}


def _domain(base: Any) -> pg.DOMAIN[Any]:
    return pg.DOMAIN("d", pg.DOMAIN("interior", base))  # un DOMAIN puede estar definido sobre otro


def _steps(src: Any, dst: Any, policy: str) -> bool:
    built = build_chunk_policy(
        "t",
        "postgresql",
        "postgresql",
        [(_col(src), _col(dst))],
        timezone_policy=policy,
        empty_string_policy="null",
        nan_policy="null",
        zero_date_policy="error",
    )
    return bool(built.transforms)


@pytest.mark.parametrize("base", BASES, ids=lambda t: type(t).__name__)
def test_domain_follows_the_rules_of_its_base_type(base: Any) -> None:
    text_type = pg.TEXT()
    for target, domain_target in ((base, _domain(base)), (text_type, _domain(text_type))):
        for policy in ("naive", "utc"):
            args = ("postgresql", "c")
            expected = projection(*args, _col(base), None, policy, target=_col(target), target_dialect="postgresql")
            for src, dst in ((_domain(base), target), (base, domain_target), (_domain(base), domain_target)):
                got = projection(*args, _col(src), None, policy, target=_col(dst), target_dialect="postgresql")
                assert got == expected
                assert _steps(src, dst, policy) == _steps(base, target, policy)
                assert blocks_server_copy(got, _col(src), _col(dst)) == blocks_server_copy(
                    expected, _col(base), _col(target)
                )


def test_domain_with_months_is_read_by_parts() -> None:
    column = _col(_domain(pg.INTERVAL()))

    assert "EXTRACT(MONTH" in str(
        projection("postgresql", "c", column, None, "naive", target=column, target_dialect="postgresql")
    )


def test_narrowing_is_reported_through_a_domain() -> None:
    found = type_warnings(_col(String(10)), _col(_domain(String(5))), "postgresql", empty_string_policy="null")

    assert [code for code, _key, _params in found] == ["TYPE_NARROWING"]


def test_sqlite_dates_are_converted_for_a_domain_target() -> None:
    parsers = _sqlite_temporal_parsers([_col(Date())], [_col(_domain(Date()))])

    assert parsers["c"]("2026-12-25") == dt.date(2026, 12, 25)
