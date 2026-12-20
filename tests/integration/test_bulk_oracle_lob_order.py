"""INSERT y UPDATE de ``BulkCrud`` en Oracle con LOB de más de 4000 delante de otras columnas (9.3.0).

Oracle 11.2 (modo thick) daba ORA-24816 con un ``CLOB``/``NCLOB``/``BLOB`` de más de 4000 seguido de un bind de texto
ligado por tipo (``NVARCHAR2``); ahora la sentencia lleva los LOB al final (sesión ``2026-12-20-fix-oracle11-clob``). Se
ejecuta en cualquier Oracle con ``UTIL_BBDD_TEST_ORACLE_URL``; en Oracle 11 con
``.ai/sessions/2026-12-20-p09-oracle-tuplas/scripts/oracle11/run.sh``.

    UTIL_BBDD_TEST_ORACLE_URL="oracle+oracledb://usuario:clave@servidor:1521/?service_name=FREEPDB1" \\
        python -m pytest tests/integration/test_bulk_oracle_lob_order.py
"""

from __future__ import annotations

import datetime
import os
import uuid

from collections.abc import Iterator

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url

from util_bbdd.bulk import BulkCrud

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]

URL_ENV = "UTIL_BBDD_TEST_ORACLE_URL"
_BIG, _NBIG, _BBIG = "x" * 5000, "ñ€" * 3000, b"\x01\xff" * 2500


@pytest.fixture
def engine() -> Iterator[Engine]:
    if not os.environ.get(URL_ENV):
        pytest.skip(f"sin {URL_ENV}")
    eng = create_engine(make_url(os.environ[URL_ENV]).set(drivername="oracle+oracledb"))
    yield eng
    eng.dispose()


@pytest.fixture
def table(engine: Engine) -> Iterator[str]:
    name = f"ZZ_LOBORD_{uuid.uuid4().hex[:8].upper()}"
    with engine.begin() as conn:
        conn.exec_driver_sql(
            f"CREATE TABLE {name} (id NUMBER(10) PRIMARY KEY, txt CLOB, nc NCLOB, b BLOB, nv NVARCHAR2(40), d DATE)"
        )
    yield name
    with engine.begin() as conn:
        conn.exec_driver_sql(
            f"BEGIN EXECUTE IMMEDIATE 'DROP TABLE {name} PURGE'; EXCEPTION WHEN OTHERS THEN NULL; END;"
        )


def _rows(engine: Engine, name: str) -> list[tuple[object, ...]]:
    with engine.connect() as conn:
        result = conn.execute(text(f"SELECT id, txt, nc, b, nv, d FROM {name} ORDER BY id"))  # noqa: S608
        return [(r[0], r[1], r[2], bytes(r[3]) if r[3] is not None else None, r[4], r[5]) for r in result]


def test_insert_and_update_with_large_lobs_before_other_columns(engine: Engine, table: str) -> None:
    at = datetime.datetime(2026, 1, 2, 3, 4, 5)
    frame = pd.DataFrame(
        {
            "id": [1, 2, 3],
            "txt": [_BIG, "corto", None],
            "nc": [_NBIG, "ñ", None],
            "b": [_BBIG, b"\x00", None],
            "nv": ["ñ€", "a", None],
            "d": [at, at, None],
        }
    )
    crud = BulkCrud(engine)

    crud.bulk_insert_from_df(frame, table.lower(), generar_sql=False)
    assert _rows(engine, table) == [
        (1, _BIG, _NBIG, _BBIG, "ñ€", at),
        (2, "corto", "ñ", b"\x00", "a", at),
        (3, None, None, None, None, None),
    ]

    changed = frame.assign(txt=[_BIG + "y", _BIG, "z"], nv=["z", "ñ€", "€"], b=[_BBIG + b"\x02", None, _BBIG])
    crud.bulk_update_from_df(changed, table.lower(), generar_sql=False)
    assert _rows(engine, table) == [
        (1, _BIG + "y", _NBIG, _BBIG + b"\x02", "z", at),
        (2, _BIG, "ñ", None, "ñ€", at),
        (3, "z", None, _BBIG, "€", None),
    ]
