"""SQL Server con el driver oficial de Microsoft, ``mssql-python`` (B-4, 9.3.0; ``sql_server_driver="mssql_python"``).

Sin servidor: la cadena de conexión (sin ``Driver=``, TLS como pyodbc), los tiempos de espera, el pool interno del
driver desactivado, la URL del engine, el ``paramstyle``, las etiquetas por driver, los reintentos por ``sqlstate``, el
INSERT por OPENJSON y los ``DATETIME`` truncados a milisegundos en el ``executemany`` (D-3).
"""

from __future__ import annotations

import datetime

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, create_engine, insert
from sqlalchemy.dialects.mssql import DATETIME2
from sqlalchemy.exc import OperationalError

from util_bbdd.bulk._execution.insert_strategies import DefaultInsertStrategy, InsertStrategyResolver
from util_bbdd.bulk._execution.mssql_insert import MSSQLOpenJsonInsertStrategy
from util_bbdd.bulk._execution.mssql_update import legacy_datetimes_as_driver
from util_bbdd.bulk._support.retry import is_retriable
from util_bbdd.connection.config import SQLServerConnectionConfig
from util_bbdd.connection.sqlserver.connection_sqlserver import SQLServerConnection
from util_bbdd.factory.sqlalchemy_engine_factory import SQLAlchemyEngineFactory
from util_bbdd.managers._catalog_executor import driver_paramstyle

pytestmark = pytest.mark.unit

PARAMS: dict[str, Any] = {"host": "db.local", "port": 1444, "user": "u", "password": "p;w}d", "database": "app"}


def _kwargs(tls_mode: str = "prefer", **extra: Any) -> dict[str, Any]:
    config = SQLServerConnectionConfig.from_params({**PARAMS, "tls_mode": tls_mode, **extra}, driver="mssql_python")
    return config.to_driver_kwargs()


def test_config_accepts_the_driver_without_odbc_driver_name() -> None:
    kwargs = _kwargs()
    assert kwargs["sql_server_driver"] == "mssql_python"
    assert "driver_name" not in kwargs


@pytest.mark.parametrize(
    ("tls_mode", "encrypt", "trust"),
    [("disable", "no", "no"), ("prefer", "no", "no"), ("require", "yes", "yes"), ("verify-full", "yes", "no")],
)
def test_connection_string_has_no_driver_and_maps_tls_like_pyodbc(tls_mode: str, encrypt: str, trust: str) -> None:
    conn_str = SQLServerConnection.mssql_python_connection_string(_kwargs(tls_mode))

    assert conn_str == (
        "Server={db.local,1444};Database={app};UID={u};PWD={p;w}}d};"
        f"Encrypt={encrypt};TrustServerCertificate={trust};"
    )
    assert "Driver=" not in conn_str and "Timeout" not in conn_str


def _fake_module(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    module = MagicMock()
    monkeypatch.setitem(__import__("sys").modules, "mssql_python", module)
    monkeypatch.setattr(SQLServerConnection, "_mssql_python_pooling_off", False)
    return module


def test_connect_uses_login_timeout_query_timeout_and_disables_the_driver_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _fake_module(monkeypatch)

    conn = SQLServerConnection.connect(
        {**PARAMS, "connect_timeout": 7, "query_timeout": 30, "tls_mode": "verify-full"}, driver="mssql_python"
    )
    SQLServerConnection.connect({**PARAMS}, driver="mssql_python")

    first = module.connect.call_args_list[0]
    assert first.args[0].startswith("Server={db.local,1444};")
    assert first.kwargs == {"timeout": 7}
    assert conn.timeout == 30
    module.pooling.assert_called_once_with(enabled=False)  # una vez por proceso


def test_connect_without_the_module_is_a_connection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from util_bbdd._core.exceptions import ConnectionError as LibConnectionError

    monkeypatch.setitem(__import__("sys").modules, "mssql_python", None)  # import → ImportError
    with pytest.raises(LibConnectionError, match="mssql_python no disponible"):
        SQLServerConnection.connect(dict(PARAMS), driver="mssql_python")


def test_engine_url_uses_the_mssqlpython_dialect() -> None:
    url = SQLAlchemyEngineFactory._build_sqlserver_connection_string(PARAMS, "app", "mssql_python")
    assert url.startswith("mssql+mssqlpython://")
    assert SQLAlchemyEngineFactory._build_sqlserver_connection_string(PARAMS, "app", "pyodbc").startswith(
        "mssql+pyodbc://"
    )
    assert SQLAlchemyEngineFactory._build_sqlserver_connection_string(PARAMS, "app").startswith("mssql+pymssql://")


def test_catalog_paramstyle_is_pyformat() -> None:
    connection = type("Connection", (), {"__module__": "mssql_python.connection"})()
    assert driver_paramstyle(connection) == "pyformat"


def test_performance_advisor_labels_the_driver() -> None:
    pytest.importorskip("mssql_python")
    from util_bbdd.connection.performance_advisor import EngineReadinessAdvisor

    engine = create_engine("mssql+mssqlpython://u:p@127.0.0.1:1/app")  # no conecta
    assert EngineReadinessAdvisor._conn_params_from_engine(engine)["driver"] == "mssql_python"


def test_bulk_crud_labels_the_driver_and_uses_openjson() -> None:
    pytest.importorskip("mssql_python")
    from util_bbdd.bulk import BulkCrud

    crud = BulkCrud(create_engine("mssql+mssqlpython://u:p@127.0.0.1:1/app"))
    assert crud.db_info == "MSSQL (mssql_python)"
    assert isinstance(crud._batch_statement_executor.insert_strategy, MSSQLOpenJsonInsertStrategy)


def test_resolver_uses_openjson_with_mssqlpython_unless_disabled() -> None:
    assert isinstance(InsertStrategyResolver().resolve("mssql", "mssql+mssqlpython"), MSSQLOpenJsonInsertStrategy)
    assert isinstance(
        InsertStrategyResolver(mssql_openjson=False).resolve("mssql", "mssql+mssqlpython"), DefaultInsertStrategy
    )


class _DriverError(Exception):
    """Como las excepciones de mssql-python: ``sqlstate``, ``driver_error`` y ``ddbc_error``."""

    def __init__(self, sqlstate: str, ddbc_error: str) -> None:
        super().__init__(f"Driver Error: x; DDBC Error: {ddbc_error}")
        self.sqlstate = sqlstate
        self.driver_error = "x"
        self.ddbc_error = ddbc_error


@pytest.mark.parametrize(
    ("sqlstate", "message", "expected"),
    [
        ("HYT00", "[Microsoft]Query timeout expired", True),
        ("08S01", "[Microsoft]Communication link failure", True),
        ("40001", "[Microsoft][SQL Server]Transaction (Process ID 55) was deadlocked … (1205)", True),
        ("HY000", "[Microsoft][SQL Server]… victim (1205)", True),
        ("23000", "[Microsoft][SQL Server]Violation of PRIMARY KEY constraint", False),
        ("42S02", "[Microsoft][SQL Server]Invalid object name 'x'.", False),
    ],
)
def test_retry_classification_by_odbc_sqlstate(sqlstate: str, message: str, expected: bool) -> None:
    error = OperationalError("INSERT", {}, _DriverError(sqlstate, message))
    assert is_retriable(error) is expected


_LEGACY = Table(
    "t",
    MetaData(),
    Column("id", Integer, primary_key=True),
    Column("at", DateTime),  # DateTime genérico: SQL Server lo crea como DATETIME
    Column("at2", DATETIME2),
    Column("name", String(10)),
)
_VALUE = datetime.datetime(2026, 1, 2, 3, 4, 5, 998999)


def test_legacy_datetimes_are_truncated_to_milliseconds_only_with_mssqlpython() -> None:
    records = [{"id": 1, "at": _VALUE, "at2": _VALUE, "name": "a"}, {"id": 2, "at": None, "at2": None, "name": None}]

    sent = legacy_datetimes_as_driver(_LEGACY, records, SimpleNamespace(driver="mssqlpython"))

    assert sent[0]["at"] == _VALUE.replace(microsecond=998000)
    assert sent[0]["at2"] == _VALUE  # DATETIME2 conserva los microsegundos
    assert sent[1] == records[1]
    assert records[0]["at"] == _VALUE  # no muta la entrada
    # pymssql ya trunca DATETIME él mismo; DATETIME2 va como texto para no perder los microsegundos (B-1, 9.5.0)
    [first, _] = legacy_datetimes_as_driver(_LEGACY, records, SimpleNamespace(driver="pymssql"))
    assert first == {**records[0], "at2": _VALUE.isoformat()}


def test_legacy_datetimes_include_the_update_pk_aliases() -> None:
    records = [{"pk_at": _VALUE, "pk_at_1": _VALUE, "name": "a"}]
    sent = legacy_datetimes_as_driver(_LEGACY, records, SimpleNamespace(driver="mssqlpython"))
    assert sent[0]["pk_at"] == sent[0]["pk_at_1"] == _VALUE.replace(microsecond=998000)


def test_openjson_insert_fallback_sends_milliseconds_with_mssqlpython() -> None:
    pytest.importorskip("mssql_python")
    connection = MagicMock()
    connection.dialect = create_engine("mssql+mssqlpython://u:p@127.0.0.1:1/app").dialect  # no conecta
    record = {"id": 1, "at": _VALUE, "at2": _VALUE, "name": b"\x00"}  # bytes: el lote va por executemany

    MSSQLOpenJsonInsertStrategy().execute(connection=connection, stmt=insert(_LEGACY), records=[record])

    stmt, sent = connection.execute.call_args.args
    assert sent == [{"id": 1, "at": _VALUE.replace(microsecond=998000), "at2": _VALUE, "name": b"\x00"}]
