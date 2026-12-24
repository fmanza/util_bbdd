"""UPDATE y DELETE exigen la clave primaria completa (BK-02, 10.1.0)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pandas as pd
import pytest

from sqlalchemy import Engine, create_engine, text

from util_bbdd._core.exceptions import InvalidArgumentError
from util_bbdd.bulk import BulkCrud

pytestmark = pytest.mark.unit


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    current = create_engine(f"sqlite:///{tmp_path / 'pk.db'}")
    with current.begin() as conn:
        conn.execute(text("CREATE TABLE t (a INTEGER, b INTEGER, v TEXT, PRIMARY KEY (a, b))"))
        conn.execute(text("INSERT INTO t VALUES (1, 1, 'x'), (1, 2, 'x'), (2, 1, 'x')"))
    yield current
    current.dispose()


@pytest.mark.parametrize("operation", ["update", "delete"])
def test_half_a_key_is_rejected(engine: Engine, operation: str) -> None:
    """Con solo ``a``, se cambiaban (1, 1) y (1, 2)."""
    crud = BulkCrud(engine)
    df = pd.DataFrame({"a": [1], "v": ["NEW"]})
    with pytest.raises(InvalidArgumentError) as info:
        getattr(crud, f"bulk_{operation}_from_df")(df, "t")
    assert info.value.code == "BULK_INCOMPLETE_PRIMARY_KEY"
    assert info.value.params == {"table": "t", "columns": ["b"]}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM t WHERE v = 'x'")).scalar() == 3


def test_the_whole_key_still_works(engine: Engine) -> None:
    crud = BulkCrud(engine)
    crud.bulk_update_from_df(pd.DataFrame({"b": [2], "a": [1], "v": ["NEW"]}), "t")
    crud.bulk_delete_from_df(pd.DataFrame({"b": [1], "a": [2]}), "t")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT a, b, v FROM t ORDER BY a, b")).all() == [(1, 1, "x"), (1, 2, "NEW")]
