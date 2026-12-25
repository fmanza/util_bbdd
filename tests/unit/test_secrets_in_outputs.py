"""10.2.0 (CON-5, DC-13, DC-15, N-1): ni contraseñas ni valores de filas en logs, errores, auditoría o documentos."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
import traceback
import zipfile

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import Column, Identity, Integer, MetaData, Table, create_engine
from sqlalchemy.exc import OperationalError

from util_bbdd import DatabaseDocumentation, SyncDatabaseManager
from util_bbdd._core.sanitize import (
    mask_connection_error,
    mask_connection_string,
    mask_credentials,
    sanitize_error_message,
)
from util_bbdd.bulk._support.pk_sync import PKSequenceSyncer
from util_bbdd.connection.config import OraclePoolConfig
from util_bbdd.connection.hsqldb.connection_hsqldb import HSQLDBConnection
from util_bbdd.connection.oracle.async_connection_oracle import AsyncOracleConnection
from util_bbdd.connection.oracle.async_pool_connection_oracle import AsyncOraclePool
from util_bbdd.connection.oracle.connection_oracle import OracleConnection
from util_bbdd.connection.oracle.pool_connection_oracle import PoolConnection
from util_bbdd.connection.params import ConnectionParamsManager
from util_bbdd.dump._audit_events import DumpAuditEvents
from util_bbdd.exceptions import ConnectionError

SECRET = "S3cr3t p4ss"
HSQLDB: dict[str, Any] = {
    "user": "SA",
    "password": SECRET,
    "jdbc_url": f"jdbc:hsqldb:hsql://db/t;password={SECRET};ifexists=true",
    "jdbc_jar": "hsqldb.jar",
    "connection_properties": {"password": SECRET, "crypt_key": SECRET},
}


def test_hsqldb_config_repr() -> None:
    config = ConnectionParamsManager.get_connection_config("hsqldb", HSQLDB)
    assert SECRET not in repr(config)
    assert config.to_driver_kwargs()["jdbc_url"] == HSQLDB["jdbc_url"]


def test_hsqldb_error_does_not_show_the_url_password(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    jaydebeapi = pytest.importorskip("jaydebeapi")

    def fail(_driver: str, url: str, *_args: Any) -> None:
        raise RuntimeError(f"No suitable driver found for {url}")

    monkeypatch.setattr(jaydebeapi, "connect", fail)
    with caplog.at_level(logging.DEBUG), pytest.raises(ConnectionError) as raised:
        HSQLDBConnection.connect(HSQLDB)

    shown = "".join(traceback.format_exception(raised.value)) + caplog.text
    assert SECRET not in shown
    assert "No suitable driver found for jdbc:hsqldb:hsql://db/t;password=***;ifexists=true" in shown


def test_hsqldb_error_without_secrets_keeps_its_cause(monkeypatch: pytest.MonkeyPatch) -> None:
    jaydebeapi = pytest.importorskip("jaydebeapi")
    cause = RuntimeError("Connection refused")
    monkeypatch.setattr(jaydebeapi, "connect", lambda *_args: (_ for _ in ()).throw(cause))
    with pytest.raises(ConnectionError) as raised:
        HSQLDBConnection.connect(HSQLDB)
    assert raised.value.__cause__ is cause


def test_redact_secrets_inside_url_and_dsn() -> None:
    shown = ConnectionParamsManager.redact_secrets("hsqldb", HSQLDB)
    assert SECRET not in str(shown)
    assert shown["jdbc_url"].endswith(";password=***;ifexists=true")

    dsn = "scott/tiger@db:1521/ventas"
    assert ConnectionParamsManager.redact_secrets("oracle", {"dsn": dsn}) == {"dsn": "scott/***@db:1521/ventas"}
    plain = {"dsn": "db:1521/ventas"}
    assert ConnectionParamsManager.redact_secrets("oracle", plain) == plain


def test_dump_run_event_is_sanitized() -> None:
    event = DumpAuditEvents.run(
        engine="oracle",
        namespace=None,
        run_id=None,
        elapsed_s=0.0,
        result=None,
        error=OperationalError(
            "INSERT INTO t VALUES (?)", {"a": SECRET}, Exception(f"no conecta a oracle://u:{SECRET}@h/db")
        ),
    )
    assert event.message is not None
    assert "S3cr3t" not in event.message and "INSERT" not in event.message


def test_pk_sync_warning_is_sanitized(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    engine = create_engine("sqlite://")
    table = Table("t", MetaData(), Column("id", Integer, Identity(), primary_key=True))
    synchronizer = PKSequenceSyncer(engine)

    def fail(*_args: Any) -> None:
        raise OperationalError("SELECT MAX(id)", {}, Exception(f"Duplicate entry '{SECRET}' for key 'PRIMARY'"))

    monkeypatch.setattr(synchronizer, "_dialect", "mysql")
    monkeypatch.setattr(synchronizer, "_get_handler", lambda: fail)
    results = synchronizer.sync_table(table)

    assert [r.status for r in results] == ["error"]
    assert "PK sync error en t.id" in caplog.text
    assert SECRET not in caplog.text and "SELECT MAX" not in caplog.text


def test_sqlite_documentation_shows_only_the_file_name(tmp_path: Path) -> None:
    folder = tmp_path / "carpeta-privada"
    folder.mkdir()
    database = folder / "ventas.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    connection.close()
    out = tmp_path / "salida"
    with SyncDatabaseManager("sqlite", {"database": str(database)}, use_pool=False) as manager:
        DatabaseDocumentation(manager, out, Path("demo"), formatos=["markdown", "html", "excel", "word"]).generate()

    found: list[str] = []
    named = False
    for path in (p for p in out.rglob("*") if p.is_file()):
        parts = [path.read_bytes()]
        if path.suffix in {".docx", ".xlsx"}:
            with zipfile.ZipFile(path) as package:
                parts = [package.read(name) for name in package.namelist()]
        named = named or any(b"ventas.db" in part for part in parts)
        if any(b"carpeta-privada" in part for part in parts):
            found.append(path.name)
    assert named
    assert found == []


ORACLE: dict[str, Any] = {"user": "u", "password": "x", "dsn": "scott/tigreSecreto@127.0.0.1:1/ventas"}


def _open_sync() -> None:
    OracleConnection.connect(ORACLE)


def _open_sync_pool() -> None:
    PoolConnection(ORACLE)


def _open_async() -> None:
    asyncio.run(AsyncOracleConnection.connect(ORACLE))


def _open_async_pool() -> None:
    asyncio.run(AsyncOraclePool.create(ORACLE))


@pytest.mark.parametrize("open_connection", [_open_sync, _open_sync_pool, _open_async, _open_async_pool])
def test_oracle_error_does_not_show_the_dsn_password(
    caplog: pytest.LogCaptureFixture, open_connection: Callable[[], None]
) -> None:
    """python-oracledb copia el dsn en su error (DPY-4018)."""
    with caplog.at_level(logging.DEBUG), pytest.raises(ConnectionError) as raised:
        open_connection()
    shown = "".join(traceback.format_exception(raised.value)) + caplog.text + str(raised.value.details)
    assert "tigreSecreto" not in shown
    assert "scott/***@127.0.0.1:1/ventas" in shown


@pytest.mark.parametrize("pool", [False, True])
def test_oracle_config_repr_does_not_show_the_dsn(pool: bool) -> None:
    config = ConnectionParamsManager.get_connection_config("oracle", ORACLE)
    assert "tigreSecreto" not in repr(OraclePoolConfig.from_params(ORACLE) if pool else config)


@pytest.mark.parametrize("user", ["usr[app]", '"Usr"[app]', "usr"])
def test_proxy_login_is_masked(user: str) -> None:
    assert mask_credentials(f"{user}/clave@h:1/s") == f"{user}/***@h:1/s"


BAD_LOGINS = [
    "scott/a tigreSecreto",
    "scott/a\ntigreSecreto",
    'scott/x"y tigreSecreto"',
    "app-user/tigreSecreto",
    "/tigreSecreto",
    "tcps://scott/tigreSecreto",
    "DOM\\user/tigreSecreto",
    "scott / tigreSecreto",
    "scott:tigreSecreto",
    "tigreSecreto",
    "scott/tigreSecreto@x",
]


@pytest.mark.parametrize("login", BAD_LOGINS)
@pytest.mark.parametrize("open_connection", ["connect", "pool"])
def test_a_malformed_dsn_does_not_show_its_password(
    caplog: pytest.LogCaptureFixture, login: str, open_connection: str
) -> None:
    """El driver copia el ``dsn`` justo cuando no lo entiende."""
    params = {**ORACLE, "dsn": f"{login}@127.0.0.1:1/ventas"}
    with caplog.at_level(logging.DEBUG), pytest.raises(Exception) as raised:
        OracleConnection.connect(params) if open_connection == "connect" else PoolConnection(params)
    assert "tigreSecreto" not in "".join(traceback.format_exception(raised.value)) + caplog.text
    assert "tigreSecreto" not in str(ConnectionParamsManager.redact_secrets("oracle", params))


@pytest.mark.parametrize("text", ["{dsn}", "parte: {login}", "repr: {dsn!r}"])
def test_connection_error_hides_the_login_in_any_form(text: str) -> None:
    login = "scott/a\ntigreSecreto"
    error = RuntimeError(text.format(dsn=f"{login}@h:1/s", login=login))
    message, leaked = mask_connection_error(error, f"{login}@h:1/s")
    assert leaked and "tigreSecreto" not in message


@pytest.mark.parametrize(
    "dsn",
    ["db:1521/ventas", "tcps://db:2484/ventas", "ALIAS", "(DESCRIPTION=(ADDRESS=(PROTOCOL=tcp)(HOST=h)(PORT=1)))"],
)
def test_dsn_without_secrets_is_kept(dsn: str) -> None:
    assert mask_connection_string(dsn) == dsn
    error = RuntimeError(f"a: no responde {dsn}")
    assert mask_connection_error(error, dsn) == (str(error), False)
    assert mask_connection_error(RuntimeError("base caída"), "a@h") == ("base caída", False)


def test_wallet_password_with_spaces_is_masked() -> None:
    assert mask_connection_string("(X=(WALLET_PASSWORD=a b)(Y=1))") == "(X=(WALLET_PASSWORD=***)(Y=1))"
    assert mask_connection_string('(X=(WALLET_PASSWORD="a)b&c")(Y=1))') == "(X=(WALLET_PASSWORD=***)(Y=1))"


@pytest.mark.parametrize("value", ["a/b," * 10_000, "a[" * 20_000, '"a/' * 13_000, "password={" * 4_000])
def test_sanitizing_a_long_error_is_not_quadratic(value: str) -> None:
    started = time.perf_counter()
    sanitize_error_message(f'invalid input syntax for type integer: "{value}"')
    assert time.perf_counter() - started < 0.5
