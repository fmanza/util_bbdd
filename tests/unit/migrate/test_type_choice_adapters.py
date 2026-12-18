"""TY-13 C (9.1.0, L3.4): alternativas de tipo con conversión de valores.

Contrato: cada ``TypeChoice.value_adapters`` del catálogo de ``migrate`` existe en
``util_bbdd.bulk.normalize.VALUE_ADAPTERS``, que es donde se aplica al copiar. ``migrate`` no importa ``bulk``: el
contrato lo comprueba este test.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

from util_bbdd.bulk.normalize import VALUE_ADAPTERS, _adapt_values
from util_bbdd.migrate._compat.type_choices import _CATALOG

pytestmark = pytest.mark.unit


def test_every_value_adapter_of_the_catalog_exists_in_bulk() -> None:
    used = {
        adapter
        for pair in _CATALOG.values()
        for choice in pair.values()
        for adapter in choice.value_adapters
        if adapter
    }
    assert used, "el catálogo debería tener alternativas con conversión"
    assert used <= set(VALUE_ADAPTERS), used - set(VALUE_ADAPTERS)


def test_value_adapters_are_parallel_to_alternatives() -> None:
    for pair in _CATALOG.values():
        for choice in pair.values():
            assert len(choice.value_adapters) == len(choice.alternatives), choice.source_type


UUID_1 = uuid.UUID("12345678-1234-5678-1234-567812345678")


@pytest.mark.parametrize(
    ("target", "values", "expected"),
    [
        ("uuid", [UUID_1.bytes, None, b"short"], [str(UUID_1), None, b"short"]),
        ("binary", [UUID_1], [UUID_1.bytes]),
        ("char1", [True, False, None, "x"], ["1", "0", None, "x"]),
        ("integer", [dt.timedelta(seconds=1, microseconds=5)], [1_000_005]),
        ("text", [dt.timedelta(days=1, hours=2, minutes=3, seconds=4)], ["P1DT2H3M4S"]),
        ("text", [dt.timedelta(seconds=1.5)], ["P0DT0H0M1.5S"]),
        ("text", [-dt.timedelta(seconds=1)], ["-P0DT0H0M1S"]),
        ("text", [True], [True]),  # el booleano solo se convierte hacia CHAR(1)
    ],
)
def test_adapt_values(target: str, values: list[object], expected: list[object]) -> None:
    assert _adapt_values(values, target) == expected  # type: ignore[arg-type]
