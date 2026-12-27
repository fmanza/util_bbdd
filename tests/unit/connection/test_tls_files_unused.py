"""CON-4: un fichero TLS que no protege lo que parece se rechaza antes de conectar (11.0.0); el asesor lo explica."""

from __future__ import annotations

from typing import Any

import pytest

from util_bbdd import AsyncDatabaseManager, SyncDatabaseManager
from util_bbdd.connection import EngineReadinessAdvisor, build_conn_params
from util_bbdd.connection._tls import tls_file_findings
from util_bbdd.connection.config import (
    MariaDBConnectionConfig,
    MySQLConnectionConfig,
    OracleConnectionConfig,
    PostgreSQLConnectionConfig,
)
from util_bbdd.exceptions import InvalidArgumentError
from util_bbdd.factory import AsyncSQLAlchemyEngineFactory, SQLAlchemyEngineFactory

BASE: dict[str, dict[str, Any]] = {
    **{e: {"host": "db.example", "user": "u", "password": "p", "database": "d"} for e in ("mariadb", "mysql")},
    "oracle": {"host": "db.example", "user": "u", "password": "p", "service_name": "S"},
    "postgresql": {"host": "db.example", "user": "u", "password": "p", "database": "d"},
}
CONFIGS: dict[str, Any] = {
    "mariadb": MariaDBConnectionConfig,
    "mysql": MySQLConnectionConfig,
    "oracle": OracleConnectionConfig,
    "postgresql": PostgreSQLConnectionConfig,
}
CA = {"tls_ca": "ca.pem"}
CLIENT = {"tls_cert": "c.pem", "tls_key": "k.pem"}
CODE = "CONNECTION_TLS_FILES_UNUSED"

REJECTED = [
    ("mariadb", CA, "disable", ["tls_ca"]),
    ("mariadb", {**CA, "tls_mode": "require"}, "require", ["tls_ca"]),
    ("mariadb", {"tls_key": "k.pem", "tls_mode": "verify-ca"}, "verify-ca", ["tls_key"]),
    ("mysql", CA, "prefer", ["tls_ca"]),
    ("mysql", {**CLIENT, "tls_mode": "PREFER"}, "prefer", ["tls_cert", "tls_key"]),
    ("mysql", {**CA, "tls_mode": "require"}, "require", ["tls_ca"]),
    ("mysql", {**CA, "tls_key": "k.pem", "tls_mode": "require"}, "require", ["tls_ca", "tls_key"]),
    ("postgresql", CA, "prefer", ["tls_ca"]),
    ("postgresql", {**CA, "tls_mode": "disable"}, "disable", ["tls_ca"]),
    ("postgresql", {"tls_key": "k.pem"}, "prefer", ["tls_key"]),
    ("oracle", CA, "disable", ["tls_ca"]),
]
ACCEPTED = [
    ("mariadb", {}),
    ("mariadb", {**CA, "tls_mode": "verify-ca"}),
    ("mariadb", {**CA, **CLIENT, "tls_mode": "verify-full"}),
    ("mysql", {**CA, **CLIENT, "tls_mode": "verify-full"}),
    ("mysql", {**CLIENT, "tls_mode": "require"}),
    ("postgresql", {**CA, "tls_mode": "require"}),  # libpq valida la CA
    ("postgresql", CLIENT),
    ("oracle", {**CA, "tls_mode": "verify-full"}),
    ("oracle", {"tls_ca": "  "}),
]


def _check(error: InvalidArgumentError, db_type: str, mode: str, files: list[str]) -> None:
    assert (error.code, error.params) == (CODE, {"db_type": db_type, "mode": mode, "files": files})
    message = str(error)
    assert all(name in message for name in files)
    assert "quita" in message
    assert ".pem" not in message  # las rutas no se muestran


@pytest.mark.parametrize(("db_type", "params", "mode", "files"), REJECTED)
def test_config_and_builder_reject(db_type: str, params: dict[str, Any], mode: str, files: list[str]) -> None:
    given = {**BASE[db_type], **params}
    with pytest.raises(InvalidArgumentError) as config_error:
        CONFIGS[db_type].from_params(given)
    _check(config_error.value, db_type, mode, files)
    with pytest.raises(InvalidArgumentError) as builder_error:
        build_conn_params(db_type, **given)
    _check(builder_error.value, db_type, mode, files)


def test_the_message_tells_the_way_out() -> None:
    with pytest.raises(InvalidArgumentError, match="tls_mode='verify-ca' o 'verify-full'"):
        build_conn_params("mysql", **BASE["mysql"], **CA)
    with pytest.raises(InvalidArgumentError, match="indica también el certificado de cliente"):
        build_conn_params("mysql", **BASE["mysql"], tls_key="k.pem", tls_mode="require")


@pytest.mark.parametrize("db_type", ["mariadb", "mysql", "oracle", "postgresql"])
@pytest.mark.parametrize("use_pool", [True, False])
def test_sync_manager_and_engine_keep_the_code(db_type: str, use_pool: bool) -> None:
    params = {**BASE[db_type], **CA}
    with pytest.raises(InvalidArgumentError) as manager_error:
        manager = SyncDatabaseManager(db_type, params, use_pool=use_pool)
        manager.get_connection()
    assert manager_error.value.code == CODE
    with pytest.raises(InvalidArgumentError) as engine_error:
        SQLAlchemyEngineFactory.create_engine(db_type, params, "d")
    assert engine_error.value.code == CODE


@pytest.mark.asyncio
@pytest.mark.parametrize("db_type", ["mariadb", "mysql", "oracle", "postgresql"])
@pytest.mark.parametrize("use_pool", [True, False])
async def test_async_manager_and_engine_keep_the_code(db_type: str, use_pool: bool) -> None:
    params = {**BASE[db_type], **CA}
    with pytest.raises(InvalidArgumentError) as manager_error:
        manager = AsyncDatabaseManager(db_type, params, use_pool=use_pool)
        await manager.init()
        await manager.get_connection()
    assert manager_error.value.code == CODE
    with pytest.raises(InvalidArgumentError) as engine_error:
        await AsyncSQLAlchemyEngineFactory.create_engine(db_type, params, "d")
    assert engine_error.value.code == CODE


@pytest.mark.parametrize(("db_type", "params"), ACCEPTED)
def test_accepted(db_type: str, params: dict[str, Any]) -> None:
    given = {**BASE[db_type], **params}
    assert tls_file_findings(db_type, given) == []
    CONFIGS[db_type].from_params(given)
    assert build_conn_params(db_type, **given)["user"] == "u"


@pytest.mark.parametrize("mode", ["prefer", "nope"])
def test_an_unsupported_mode_keeps_its_own_error(mode: str) -> None:
    with pytest.raises(InvalidArgumentError) as error:
        MariaDBConnectionConfig.from_params({**BASE["mariadb"], **CA, "tls_mode": mode})
    assert (error.value.code, error.value.params["param"]) == ("CONNECTION_PARAM_INVALID", "tls_mode")


@pytest.mark.parametrize(
    ("db_type", "params", "codes"),
    [
        ("mariadb", CA, ["tls_files_unused"]),
        ("mysql", {**CA, "tls_mode": "require"}, ["tls_ca_not_enforced"]),
        ("postgresql", {"tls_key": "k.pem"}, ["tls_key_without_cert"]),
        ("oracle", CA, ["tls_files_unused"]),
    ],
)
def test_the_advisor_still_explains_it(db_type: str, params: dict[str, Any], codes: list[str]) -> None:
    report = EngineReadinessAdvisor().report(db_type, {**BASE[db_type], **params})
    assert [(f.level, f.code) for f in report if f.param == "tls_files"] == [("WARNING", code) for code in codes]
