"""COPY binario de PostgreSQL (L2.4 de la ola 15, P-05): cuándo un bloque va en binario y cuándo en texto.

Con ``ExecutionOptions(pg_copy_format="auto")`` (por defecto), un bloque va en ``FORMAT BINARY`` solo si cada columna
es de un tipo con conversión exacta y todos sus valores son del tipo Python que le corresponde. Si no, el COPY de texto
de siempre. La equivalencia con el servidor real está en ``tests/integration/test_bulk_insert_pg_copy.py``.
"""

from __future__ import annotations

import datetime as dt
import decimal
import uuid

from typing import Any
from unittest.mock import MagicMock

import pytest

from util_bbdd._core.exceptions import InvalidArgumentError
from util_bbdd.bulk._execution.insert_strategies import InsertStrategyResolver, PostgresCopyStrategy

pytestmark = pytest.mark.unit

OIDS = {
    "i": 23,
    "big": 20,
    "f": 701,
    "n": 1700,
    "s": 1043,
    "c": 1042,  # char(n)
    "b": 17,
    "d": 1082,
    "ts": 1114,
    "tstz": 1184,
    "flag": 16,
    "u": 2950,
    "js": 3802,  # jsonb
}
UTC = dt.UTC


def _oids(columns: dict[str, list[Any]]) -> list[int] | None:
    strategy = PostgresCopyStrategy("auto")
    strategy._oids['"t"'] = OIDS
    return strategy._binary_oids(MagicMock(), '"t"', list(columns), list(columns.values()))


def test_safe_columns_go_binary_with_their_oids() -> None:
    columns = {
        "i": [1, None],
        "big": [2**40, 3],
        "f": [1.5, 2],
        "n": [decimal.Decimal("1.10"), None],
        "s": ["ñ", None],
        "c": ["ab", None],
        "b": [b"\x00", None],
        "d": [dt.date(2026, 1, 1), None],
        "ts": [dt.datetime(2026, 1, 1, 10), None],
        "tstz": [dt.datetime(2026, 1, 1, 10, tzinfo=UTC), None],
        "flag": [True, None],
        "u": [uuid.uuid4(), None],
    }
    # psycopg no convierte ``bpchar``: se envía como ``text``, que en binario es lo mismo.
    assert _oids(columns) == [25 if name == "c" else OIDS[name] for name in columns]


@pytest.mark.parametrize("oid", sorted(PostgresCopyStrategy._BINARY_SAFE))
def test_the_driver_can_write_every_binary_type(oid: int) -> None:
    """Un tipo sin conversor binario en psycopg hacía fallar la carga entera (``CHAR(n)``, hasta 10.0.2)."""
    psycopg = pytest.importorskip("psycopg")
    strategy = PostgresCopyStrategy("auto")
    strategy._oids['"t"'] = {"x": oid}
    sent = strategy._binary_oids(MagicMock(), '"t"', ["x"], [[None]])
    assert sent is not None
    assert psycopg.adapters.get_dumper_by_oid(sent[0], psycopg.pq.Format.BINARY)


@pytest.mark.parametrize(
    "columns",
    [
        {"js": ['{"a": 1}']},  # JSON: siempre texto (llega ya serializado)
        {"i": [True]},  # bool no vale como entero
        {"n": [1.5]},  # float en numeric
        {"n": [1]},  # int en numeric
        {"s": [1]},  # tipos mezclados en texto
        {"d": [dt.datetime(2026, 1, 1)]},  # datetime en date
        {"ts": [dt.datetime(2026, 1, 1, tzinfo=UTC)]},  # con zona en timestamp
        {"tstz": [dt.datetime(2026, 1, 1)]},  # sin zona en timestamptz
        {"missing": [1]},  # columna que no está en la tabla
    ],
)
def test_blocks_that_would_change_a_value_go_by_text(columns: dict[str, list[Any]]) -> None:
    assert _oids(columns) is None


def test_table_oids_are_read_once_per_table() -> None:
    connection = MagicMock()
    connection.exec_driver_sql.return_value = [("i", 23)]
    strategy = PostgresCopyStrategy("auto")

    assert strategy._table_oids(connection, '"t"') == {"i": 23}
    assert strategy._table_oids(connection, '"t"') == {"i": 23}
    connection.exec_driver_sql.assert_called_once()


def test_resolver_passes_the_format_and_rejects_unknown_ones() -> None:
    resolver = InsertStrategyResolver(pg_copy_format="auto")
    strategy = resolver.resolve("postgresql", "postgresql+psycopg")
    assert isinstance(strategy, PostgresCopyStrategy) and strategy.copy_format == "auto"
    assert InsertStrategyResolver().resolve("postgresql", "postgresql+psycopg").copy_format == "text"  # type: ignore[attr-defined]
    with pytest.raises(InvalidArgumentError, match="pg_copy_format"):
        PostgresCopyStrategy("binary")  # type: ignore[arg-type]


def test_text_format_never_reads_the_catalog() -> None:
    connection = MagicMock()
    strategy = PostgresCopyStrategy("text")
    stmt = MagicMock()
    strategy._insert(
        connection=connection, stmt=stmt, records=[{"i": 1}], cols=["i"], quoted_table='"t"', quoted_cols='"i"'
    )
    connection.exec_driver_sql.assert_not_called()
