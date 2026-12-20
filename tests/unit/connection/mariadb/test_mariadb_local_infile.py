"""S-1 del security-review de B-5 (9.3.0): las conexiones MariaDB apagan siempre ``local_infile``.

MariaDB Connector/Python anuncia ``CLIENT_LOCAL_FILES`` por defecto; con él, un servidor hostil puede llevarse otro
fichero del cliente durante un ``LOAD DATA LOCAL INFILE``. La librería envía ``local_infile=False`` en todas las vías
(``connect``, ``ConnectionPool`` y aiomysql) y no lo admite en ``conn_params``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from util_bbdd.connection._aiomysql import build_aiomysql_connect_kwargs
from util_bbdd.connection.config import MariaDBConnectionConfig, MariaDBPoolConfig
from util_bbdd.connection.mariadb import pool_connection_mariadb
from util_bbdd.connection.mariadb.connection_mariadb import MariaDBConnection
from util_bbdd.connection.params import ConnectionParamsManager

PARAMS: dict[str, Any] = {"host": "h", "user": "u", "password": "p", "database": "d"}


def test_driver_kwargs_turn_local_infile_off() -> None:
    assert MariaDBConnectionConfig.from_params(PARAMS).to_driver_kwargs()["local_infile"] is False


def test_pool_driver_kwargs_turn_local_infile_off() -> None:
    assert MariaDBPoolConfig.from_params(PARAMS).to_driver_kwargs()["local_infile"] is False


@pytest.mark.parametrize("found_rows", [False, True])
def test_connect_params_turn_local_infile_off(found_rows: bool) -> None:
    pytest.importorskip("mariadb")
    assert MariaDBConnection._driver_params(PARAMS, found_rows)["local_infile"] is False


def test_conn_params_cannot_turn_local_infile_on() -> None:
    sanitized = ConnectionParamsManager.sanitize_for_connection("mariadb", {**PARAMS, "local_infile": True})
    assert sanitized["local_infile"] is False


def test_native_pool_receives_local_infile_off() -> None:
    fake = MagicMock()
    with patch.object(pool_connection_mariadb, "mariadb", fake):
        pool_connection_mariadb.PoolConnection(PARAMS)
    assert fake.ConnectionPool.call_args.kwargs["local_infile"] is False


def test_aiomysql_keeps_local_infile_off() -> None:
    def connect(host: str, user: str, password: str, db: str, local_infile: bool = False, **_: Any) -> None: ...

    kwargs = build_aiomysql_connect_kwargs(MariaDBConnectionConfig.from_params(PARAMS).to_driver_kwargs(), connect)
    assert kwargs["local_infile"] is False
