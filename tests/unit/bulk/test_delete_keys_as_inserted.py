"""El DELETE busca la clave con la misma conversión con la que el INSERT la guardó (BK-05, 10.6.0).

Antes, con ``UUID`` en una clave ``BINARY(16)``, MySQL borraba 0 filas sin error y SQLite fallaba. MySQL y MariaDB reales:
``tests/integration/test_bulk_uuid_keys.py``.
"""

from __future__ import annotations

import datetime as dt
import uuid

from collections.abc import Callable
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from util_bbdd.bulk import BulkCrud

pytestmark = pytest.mark.unit

IDS = [uuid.UUID(int=n) for n in (1, 2**64 + 5, 2**127 + 9)]
KEPT = uuid.UUID(int=77)


def _engine(key_type: str) -> Engine:
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text(f"CREATE TABLE d (id {key_type} PRIMARY KEY, v TEXT)"))
    return engine


def _remaining(engine: Engine) -> list[Any]:
    with engine.connect() as conn:
        return [row[0] for row in conn.execute(text("SELECT id FROM d"))]


@pytest.mark.parametrize("key_type", ["BLOB", "VARCHAR(36)", "CHAR(36)"])
@pytest.mark.parametrize("form", [lambda u: u, str], ids=["uuid", "texto"])
def test_delete_finds_the_keys_the_insert_stored(key_type: str, form: Callable[[uuid.UUID], Any]) -> None:
    engine = _engine(key_type)
    crud = BulkCrud(engine)
    crud.bulk_insert_from_df(pd.DataFrame({"id": [form(u) for u in [*IDS, KEPT]], "v": "a"}), "d")
    keys = pd.DataFrame({"id": [form(u) for u in IDS]})

    assert crud.preview(keys, "d", operation="delete").matches == 3
    crud.bulk_delete_from_df(keys, "d")

    assert _remaining(engine) == [KEPT.bytes if key_type == "BLOB" else str(KEPT)]


def test_binary_keys_that_are_valid_text_are_found() -> None:
    engine = _engine("BLOB")
    crud = BulkCrud(engine)
    crud.bulk_insert_from_df(pd.DataFrame({"id": [b"abc", b"\xff\x00", b" x "], "v": "a"}), "d")

    crud.bulk_delete_from_df(pd.DataFrame({"id": [b"abc", b"\xff\x00"]}), "d")

    assert _remaining(engine) == [b" x "]


@pytest.mark.parametrize(
    "keys",
    [
        pd.Series([dt.time(10, 30), dt.timedelta(hours=1)], dtype=object),
        pd.Series([b"abc", " x "], dtype=object),  # el INSERT guarda 'abc' y 'x'
        pd.Series(pd.to_timedelta(["1h", "2h"])),
    ],
    ids=["hora y duración", "bytes", "timedelta64"],
)
def test_other_adapted_keys_are_found(keys: pd.Series) -> None:
    engine = _engine("VARCHAR(20)")
    crud = BulkCrud(engine)
    crud.bulk_insert_from_df(pd.DataFrame({"id": keys, "v": "a"}), "d")

    crud.bulk_delete_from_df(pd.DataFrame({"id": keys}), "d")

    assert _remaining(engine) == []
