"""MariaDB sync: una escritura cuyas filas no se pueden decodificar no se ejecuta dos veces.

``ED A0 80`` (un sustituto UTF-16 suelto, habitual en datos CESU-8) es UTF-8 válido para MariaDB y no para Python.
Requiere ``UTIL_BBDD_TEST_MARIADB_URL``.
"""

from __future__ import annotations

import os
import uuid

from collections.abc import Iterator
from typing import Any

import pytest

from sqlalchemy.engine import make_url

from util_bbdd import SyncDatabaseManager
from util_bbdd.exceptions import DatabaseOperationError

pytestmark = [pytest.mark.integration]
_TEXT = "CONVERT(v USING utf8mb4)"


@pytest.fixture
def params() -> dict[str, Any]:
    raw = os.environ.get("UTIL_BBDD_TEST_MARIADB_URL")
    if not raw:
        pytest.skip("sin UTIL_BBDD_TEST_MARIADB_URL")
    url = make_url(raw)
    return {"host": url.host, "port": url.port, "user": url.username, "password": url.password,
            "database": url.database}  # fmt: skip


@pytest.fixture(params=["InnoDB", "MyISAM"])
def table(request: pytest.FixtureRequest, params: dict[str, Any]) -> Iterator[tuple[str, str]]:
    name = f"zz_ret_{uuid.uuid4().hex[:8]}"
    with SyncDatabaseManager("mariadb", params) as admin:
        admin.execute_custom_many(
            f"CREATE TABLE {name} (id INT AUTO_INCREMENT PRIMARY KEY, v VARBINARY(9)) ENGINE={request.param}"
        )
        yield name, request.param
        admin.execute_custom_many(f"DROP TABLE {name}")


def _count(params: dict[str, Any], table: str) -> int:
    with SyncDatabaseManager("mariadb", params) as other:
        row = other.execute_custom_one(f"SELECT COUNT(*) FROM {table}")
    assert row is not None
    return int(row[0])


def _insert(table: str) -> str:
    return f"INSERT INTO {table} (v) VALUES (UNHEX('EDA080')) RETURNING {_TEXT}"


@pytest.mark.parametrize("use_pool", [True, False])
def test_own_transaction_saves_one_row(params: dict[str, Any], table: tuple[str, str], use_pool: bool) -> None:
    name, engine = table
    with SyncDatabaseManager("mariadb", params, use_pool=use_pool) as manager:
        if engine == "InnoDB":
            assert len(manager.execute_custom_many(_insert(name))) == 1
        else:  # sin transacciones no se puede deshacer la primera
            with pytest.raises(DatabaseOperationError, match="Ya se ha ejecutado"):
                manager.execute_custom_many(_insert(name))
    assert _count(params, name) == 1


def test_user_transaction_keeps_one_row(params: dict[str, Any], table: tuple[str, str]) -> None:
    name, _engine = table
    with SyncDatabaseManager("mariadb", params, use_pool=False) as manager:
        manager.execute_custom_many("START TRANSACTION")
        manager.execute_custom_many(f"INSERT INTO {name} (v) VALUES ('a')")
        with pytest.raises(DatabaseOperationError, match="Ya se ha ejecutado"):
            manager.execute_custom_many(_insert(name))
        assert len(manager.execute_custom_many(f"SELECT {_TEXT} FROM {name}")) == 2  # las lecturas sí se repiten
        manager.get_connection().commit()
    assert _count(params, name) == 2
