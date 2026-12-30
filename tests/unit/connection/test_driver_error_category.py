"""Un driver que falta o no carga se distingue de un servidor al que no se llega (11.3.0): ``category == "driver"``.

La clase no cambia: quien captura ``ConnectionError`` lo sigue capturando.
"""

from __future__ import annotations

import pickle
import sys

from collections.abc import Iterator
from types import ModuleType
from typing import Any

import pytest

from util_bbdd import SyncDatabaseManager
from util_bbdd.connection.mariadb.connection_mariadb import MariaDBConnection
from util_bbdd.connection.oracle import _thick_mode, pool_connection_oracle
from util_bbdd.connection.oracle.connection_oracle import OracleConnection
from util_bbdd.connection.postgresql.connection_postgresql import PostgreSQLConnection
from util_bbdd.exceptions import ConnectionError, DatabaseConfigurationError, PoolOpeningError
from util_bbdd.factory.sqlalchemy_engine_factory import SQLAlchemyEngineFactory

CLIENT = "/data/files/instantclient_19_32"
THICK: dict[str, Any] = {
    "host": "localhost",
    "user": "u",
    "password": "clave-secreta",
    "service_name": "ORCL",
    "oracle_client_mode": "thick",
    "oracle_client_path": CLIENT,
}
DPI_1047 = "DPI-1047: Cannot locate a 64-bit Oracle Client library: libaio.so.1: cannot open shared object file"


class Error(Exception):
    """Clase base de DB-API, como la de oracledb."""


@pytest.fixture
def broken_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """oracledb instalado, pero sin poder cargar el Instant Client."""
    oracledb = pytest.importorskip("oracledb")

    def _fail(**_kwargs: Any) -> None:
        raise Error(DPI_1047)

    monkeypatch.setattr(oracledb, "init_oracle_client", _fail)
    monkeypatch.setattr(_thick_mode, "ORACLE_THICK_MODE_INITIALIZED", False)
    yield


def _assert_client_error(error: ConnectionError) -> None:
    assert (error.code, error.category) == ("ORACLE_CLIENT_INIT_FAILED", "driver")
    assert error.params == {"client_path": CLIENT}
    assert "DPI-1047" in str(error) and "clave-secreta" not in str(error)


@pytest.mark.usefixtures("broken_client")
def test_client_error_keeps_code_and_category_without_pool() -> None:
    with pytest.raises(ConnectionError) as direct:
        OracleConnection.connect(THICK)
    _assert_client_error(direct.value)

    with pytest.raises(ConnectionError) as managed:
        SyncDatabaseManager("oracle", THICK, use_pool=False)
    _assert_client_error(managed.value)


@pytest.mark.usefixtures("broken_client")
def test_client_error_keeps_code_and_category_with_pool() -> None:
    with pytest.raises(PoolOpeningError) as raised:
        SyncDatabaseManager("oracle", THICK)
    _assert_client_error(raised.value)


@pytest.mark.usefixtures("broken_client")
def test_client_error_keeps_code_and_category_in_the_sqlalchemy_engine() -> None:
    with pytest.raises(ConnectionError) as raised:
        SQLAlchemyEngineFactory.create_engine("oracle", THICK, "ORCL")
    _assert_client_error(raised.value)


@pytest.mark.parametrize(
    ("module", "connection"),
    [("oracledb", OracleConnection), ("psycopg", PostgreSQLConnection), ("mariadb", MariaDBConnection)],
)
def test_missing_module_is_a_driver_error(monkeypatch: pytest.MonkeyPatch, module: str, connection: Any) -> None:
    monkeypatch.setitem(sys.modules, module, None)  # el import falla como si no estuviera instalado
    params = {"host": "localhost", "user": "u", "password": "p", "database": "d"}

    with pytest.raises(ConnectionError, match="no disponible") as raised:
        connection.connect(params)

    assert raised.value.category == "driver"


def test_missing_pool_module_is_a_driver_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pool_connection_oracle, "HAS_ORACLEDB", False)

    with pytest.raises(DatabaseConfigurationError) as raised:
        SyncDatabaseManager("oracle", {**THICK, "oracle_client_mode": "thin"})

    assert raised.value.category == "driver"


def test_unreachable_server_is_still_a_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = ModuleType("oracledb")

    def _refused(**_kwargs: Any) -> None:
        raise Error("DPY-6005: cannot connect to database")

    fake.connect = _refused  # type: ignore[attr-defined]
    fake.makedsn = lambda **_kwargs: "dsn"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "oracledb", fake)

    with pytest.raises(ConnectionError) as raised:
        OracleConnection.connect({**THICK, "oracle_client_mode": "thin"})

    assert raised.value.category == "connection"


def test_error_category_survives_pickle_and_does_not_change_the_class() -> None:
    error = ConnectionError("sin driver", category="driver")

    assert pickle.loads(pickle.dumps(error)).category == "driver"
    assert (ConnectionError.category, ConnectionError("x").category) == ("connection", "connection")
