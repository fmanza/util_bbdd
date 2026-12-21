"""S-1 del security-review de B-5 (9.3.0): MariaDB real rechaza ``LOAD DATA LOCAL INFILE`` desde la librería.

Sin ``local_infile=False``, MariaDB Connector/Python anuncia ``CLIENT_LOCAL_FILES`` y la carga sube el fichero
(comprobado con MariaDB 11.4, que trae ``@@local_infile=1``). Se salta sin servidor configurado::

    UTIL_BBDD_TEST_MARIADB_URL="mariadb+pymysql://usuario:clave@servidor:3306/basedatos" \\
        python -m pytest tests/integration/test_mariadb_local_infile.py
"""

from __future__ import annotations

import os

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from sqlalchemy.engine import make_url

pytestmark = pytest.mark.integration

ENV = "UTIL_BBDD_TEST_MARIADB_URL"
TABLE = "zz_util_bbdd_local_infile"


@pytest.fixture
def params() -> dict[str, Any]:
    if not os.environ.get(ENV):
        pytest.skip(f"{ENV} no definida")
    pytest.importorskip("mariadb")
    url = make_url(os.environ[ENV])
    return {
        "host": url.host or "localhost",
        "port": url.port or 3306,
        "user": url.username,
        "password": url.password,
        "database": url.database,
    }


def _direct(params: dict[str, Any]) -> Iterator[Any]:
    from util_bbdd.connection.mariadb.connection_mariadb import MariaDBConnection

    conn = MariaDBConnection.connect(params)
    yield conn
    conn.close()


def _pooled(params: dict[str, Any]) -> Iterator[Any]:
    from util_bbdd.connection.mariadb.pool_connection_mariadb import PoolConnection

    pool = PoolConnection(params)
    conn = pool.get_connection()
    yield conn
    conn.close()
    pool.close()


@pytest.mark.parametrize("open_conn", [_direct, _pooled], ids=["connect", "pool"])
def test_load_data_local_is_refused(
    params: dict[str, Any], tmp_path: Path, open_conn: Callable[[dict[str, Any]], Iterator[Any]]
) -> None:
    import mariadb

    from mariadb.constants import CLIENT

    data = tmp_path / "rows.csv"
    data.write_text("1,uno\n2,dos\n", encoding="utf-8")
    for conn in open_conn(params):
        assert not conn.client_capabilities & CLIENT.LOCAL_FILES
        cur = conn.cursor()
        cur.execute(f"DROP TABLE IF EXISTS {TABLE}")
        cur.execute(f"CREATE TABLE {TABLE} (id INT, v VARCHAR(10))")
        try:
            with pytest.raises(mariadb.Error, match="local infile"):
                cur.execute(f"LOAD DATA LOCAL INFILE '{data.as_posix()}' INTO TABLE {TABLE} FIELDS TERMINATED BY ','")
            cur.execute(f"SELECT COUNT(*) FROM {TABLE}")
            assert cur.fetchone()[0] == 0
        finally:
            cur.execute(f"DROP TABLE IF EXISTS {TABLE}")
