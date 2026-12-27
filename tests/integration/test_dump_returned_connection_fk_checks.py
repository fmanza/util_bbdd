"""Una conexión que otro hilo tiene durante un volcado vuelve al pool comprobando las claves foráneas (MariaDB y MySQL).

Requiere ``UTIL_BBDD_TEST_MARIADB_URL`` o ``UTIL_BBDD_TEST_MYSQL_URL``.
"""

from __future__ import annotations

import os

import pytest

from sqlalchemy import text
from sqlalchemy.engine import make_url

from util_bbdd import SyncDatabaseManager
from util_bbdd.dump import ConstraintManager

pytestmark = [pytest.mark.integration]


@pytest.mark.parametrize("db_type", ["mariadb", "mysql"])
def test_connection_returned_after_the_dump_checks_fks(db_type: str) -> None:
    raw = os.environ.get(f"UTIL_BBDD_TEST_{db_type.upper()}_URL")
    if not raw:
        pytest.skip(f"sin UTIL_BBDD_TEST_{db_type.upper()}_URL")
    url = make_url(raw)
    params = {"host": url.host, "port": url.port, "user": url.username, "password": url.password,
              "database": url.database}  # fmt: skip
    query = text("SELECT @@SESSION.foreign_key_checks")
    with SyncDatabaseManager(db_type, params) as manager:
        engine = manager.get_sqlalchemy_engine()
        with ConstraintManager(engine, validate_fks_after=False) as constraints:
            constraints.disable_all(tables=[])
            other = engine.connect()
            assert other.execute(query).scalar() == 0
        other.close()
        with engine.connect() as first, engine.connect() as second:
            assert [first.execute(query).scalar(), second.execute(query).scalar()] == [1, 1]
