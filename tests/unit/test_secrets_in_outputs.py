"""10.2.0 (CON-5, DC-13, DC-15, N-1): ni contraseñas ni valores de filas en logs, errores, auditoría o documentos."""

from __future__ import annotations

import logging
import sqlite3
import traceback
import zipfile

from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import Column, Identity, Integer, MetaData, Table, create_engine
from sqlalchemy.exc import OperationalError

from util_bbdd import DatabaseDocumentation, SyncDatabaseManager
from util_bbdd.bulk._support.pk_sync import PKSequenceSyncer
from util_bbdd.connection.hsqldb.connection_hsqldb import HSQLDBConnection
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
