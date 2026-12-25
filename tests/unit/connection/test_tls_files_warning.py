"""CON-4 (10.2.0): aviso, en el log y en el asesor, si un fichero TLS indicado no protege lo que parece."""

from __future__ import annotations

import logging

from collections.abc import Iterator
from typing import Any

import pytest

from util_bbdd.connection import EngineReadinessAdvisor
from util_bbdd.connection._advisory import reset_warned
from util_bbdd.connection._tls import tls_file_findings
from util_bbdd.connection.config import (
    MariaDBConnectionConfig,
    MySQLConnectionConfig,
    OracleConnectionConfig,
    PostgreSQLConnectionConfig,
)

BASE = {"host": "db.example", "user": "u", "password": "p", "database": "d", "service_name": "S"}
CONFIGS: dict[str, Any] = {
    "mariadb": MariaDBConnectionConfig,
    "mysql": MySQLConnectionConfig,
    "oracle": OracleConnectionConfig,
    "postgresql": PostgreSQLConnectionConfig,
}
CA = {"tls_ca": "ca.pem"}
CLIENT = {"tls_cert": "c.pem", "tls_key": "k.pem"}


@pytest.fixture(autouse=True)
def _forget_warnings() -> Iterator[None]:
    reset_warned()
    yield
    reset_warned()


@pytest.mark.parametrize(
    ("db_type", "params", "code"),
    [
        ("mariadb", CA, "tls_files_unused"),
        ("mariadb", {**CA, "tls_mode": "require"}, "tls_ca_not_enforced"),
        ("mariadb", {"tls_key": "k.pem", "tls_mode": "verify-ca"}, "tls_key_without_cert"),
        ("mysql", CA, "tls_files_unused"),
        ("mysql", {**CLIENT, "tls_mode": "PREFER"}, "tls_files_unused"),
        ("mysql", {**CA, "tls_mode": "require"}, "tls_ca_not_enforced"),
        ("postgresql", CA, "tls_ca_not_enforced"),
        ("postgresql", {**CA, "tls_mode": "disable"}, "tls_files_unused"),
        ("oracle", CA, "tls_files_unused"),
    ],
)
def test_warning_in_log_and_advisor(
    db_type: str, params: dict[str, Any], code: str, caplog: pytest.LogCaptureFixture
) -> None:
    findings = [f for f in EngineReadinessAdvisor().report(db_type, {**BASE, **params}) if f.param == "tls_files"]
    assert [(f.level, f.code, f.check.split(".")[1]) for f in findings] == [("WARNING", code, "tls_files")]

    with caplog.at_level(logging.WARNING, logger="util_bbdd.connection._tls"):
        for _ in range(3):
            CONFIGS[db_type].from_params({**BASE, **params})
    assert [r.getMessage() for r in caplog.records if r.name == "util_bbdd.connection._tls"] == [
        f"⚠️ {db_type}: {findings[0].recommendation}"
    ]
    assert "ca.pem" not in caplog.text


@pytest.mark.parametrize(
    ("db_type", "params"),
    [
        ("mariadb", {}),
        ("mariadb", {**CA, "tls_mode": "verify-ca"}),
        ("mysql", {**CA, **CLIENT, "tls_mode": "verify-full"}),
        ("mysql", {**CLIENT, "tls_mode": "require"}),
        ("postgresql", {**CA, "tls_mode": "require"}),  # libpq valida la CA
        ("postgresql", CLIENT),
        ("oracle", {**CA, "tls_mode": "verify-full"}),
        ("oracle", {"tls_ca": "  "}),
        ("sqlite", CA),
    ],
)
def test_no_warning(db_type: str, params: dict[str, Any]) -> None:
    assert tls_file_findings(db_type, params) == []
