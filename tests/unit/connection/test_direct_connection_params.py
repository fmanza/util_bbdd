"""La conexión directa (sin pool) recibe ``conn_params``, no kwargs ya traducidos al driver (8.0.0).

``to_driver_kwargs`` cambia nombres (``tls_mode`` → ``sslmode``/``ssl``, ``lock_timeout`` → ``options``); si el manager
le pasaba ese resultado al módulo de conexión, este lo volvía a validar y perdía lo que no era un parámetro.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

from util_bbdd import SyncDatabaseManager
from util_bbdd.connection.sqlserver.pool_connection_sqlserver import PoolConnection
from util_bbdd.managers._manager_lifecycle_sync import SyncLifecycleManager

PG: dict[str, Any] = {
    "host": "h",
    "port": 5432,
    "user": "u",
    "password": "p",
    "database": "d",
    "lock_timeout": 5,
    "tls_mode": "disable",
}


def test_sync_manager_without_pool_passes_user_params() -> None:
    with patch("util_bbdd.managers.sync_mgr.ConnectionFactory.create_connection", return_value=MagicMock()) as create:
        SyncDatabaseManager("postgresql", dict(PG), use_pool=False)
    params: dict[str, Any] = create.call_args.args[1]
    assert params["lock_timeout"] == 5
    assert params["tls_mode"] == "disable"


def test_lifecycle_create_connection_passes_user_params() -> None:
    lifecycle = SyncLifecycleManager("postgresql", dict(PG), MagicMock(), MagicMock())
    with patch(
        "util_bbdd.managers._manager_lifecycle_sync.ConnectionFactory.create_connection", return_value=MagicMock()
    ) as create:
        lifecycle.create_connection()
    assert create.call_args.args[1]["lock_timeout"] == 5


def test_sqlserver_pool_connects_with_user_params() -> None:
    params: dict[str, Any] = {
        "host": "h",
        "user": "u",
        "password": "p",
        "database": "d",
        "driver": "pyodbc",
        "tls_mode": "require",
        "query_timeout": 7,
        "pool_size": 1,
    }
    with patch(
        "util_bbdd.connection.sqlserver.pool_connection_sqlserver.SQLServerConnection.connect",
        return_value=MagicMock(),
    ) as connect:
        PoolConnection(params)
    sent: dict[str, Any] = connect.call_args.args[0]
    assert sent["tls_mode"] == "require"
    assert sent["query_timeout"] == 7
