"""Registro de comprobaciones, propósitos, hechos del catálogo y comprobaciones de escritura (8.0.0, U-14.4)."""

from __future__ import annotations

import json
import re

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from util_bbdd._core.i18n import CATALOG_ROOT
from util_bbdd.connection._advisory import AdvisoryFinding
from util_bbdd.connection._readiness_checks import CHECKS, FAMILIES, check_for, checks_for, classify
from util_bbdd.connection._readiness_facts_checks import facts_findings
from util_bbdd.connection.mariadb._readiness import MySQLReadinessValidator
from util_bbdd.connection.oracle._variables import OracleVariableValidator
from util_bbdd.connection.performance_advisor import EngineReadinessAdvisor
from util_bbdd.connection.postgresql._variables import PostgreSQLVariableValidator
from util_bbdd.connection.sqlserver._variables import SQLServerVariableValidator
from util_bbdd.exceptions import InvalidArgumentError

SRC = Path(__file__).resolve().parents[3] / "src" / "util_bbdd" / "connection"
ADVISOR_ES: dict[str, str] = json.loads((CATALOG_ROOT / "es" / "advisor.json").read_text(encoding="utf-8"))


class _Rows:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


class _Conn:
    """Responde por la primera regla cuyo patrón aparece en el SQL; el resto, sin filas."""

    def __init__(self, rules: list[tuple[str, list[tuple[Any, ...]]]]) -> None:
        self.rules = rules

    def execute(self, statement: Any, params: dict[str, Any] | None = None) -> _Rows:
        sql = " ".join(str(statement).split()).lower()
        for pattern, rows in self.rules:
            if re.search(pattern, sql):
                return _Rows(rows)
        return _Rows([])


def _by_param(findings: list[AdvisoryFinding]) -> dict[str, AdvisoryFinding]:
    return {f.param: f for f in findings}


# ---------------------------------------------------------------- registro


def test_check_ids_are_unique_and_prefixed_by_family() -> None:
    for check_id, check in CHECKS.items():
        family = check_id.split(".", 1)[0]
        assert family in set(FAMILIES.values())
        assert check.id == check_id
        assert check.db_types


@pytest.mark.parametrize("db_type", ["mysql", "mariadb", "postgresql", "sqlserver", "oracle", "sqlite"])
def test_every_engine_has_checks(db_type: str) -> None:
    assert checks_for(db_type)


def test_unknown_engine_has_no_checks() -> None:
    assert checks_for("hsqldb") == ()


def test_every_advice_code_in_source_has_text() -> None:
    codes: set[str] = set()
    for path in SRC.rglob("*.py"):
        codes |= set(re.findall(r'advice\(\s*"([a-z0-9_]+)"', path.read_text(encoding="utf-8")))
    assert codes <= set(ADVISOR_ES), codes - set(ADVISOR_ES)


def test_invalid_value_findings_go_to_param_value() -> None:
    finding = AdvisoryFinding(
        level="CRITICAL", param="pool_size", current="x", recommendation="", code="connection_param_not_integer"
    )
    assert check_for("postgresql", finding).id == "postgresql.param_value"


def test_unregistered_finding_raises() -> None:
    with pytest.raises(KeyError):
        check_for("postgresql", AdvisoryFinding(level="OK", param="no_existe", current="", recommendation=""))


def test_classify_copies_category_and_purposes() -> None:
    finding = classify("mariadb", AdvisoryFinding(level="OK", param="sql_mode", current="", recommendation=""))
    assert (finding.check, finding.category, finding.purposes) == (
        "mysql.sql_mode",
        "session",
        frozenset({"write", "bulk"}),
    )


# ---------------------------------------------------------------- propósito


def test_purpose_filters_findings() -> None:
    advisor = EngineReadinessAdvisor()
    every = advisor.assess("postgresql", {"pool_size": 1, "tls_mode": "disable"})
    read = advisor.assess("postgresql", {"pool_size": 1, "tls_mode": "disable"}, purpose="read")
    assert {f.param for f in read.findings} < {f.param for f in every.findings}
    assert all("read" in f.purposes for f in read.findings)


def test_invalid_purpose() -> None:
    with pytest.raises(InvalidArgumentError) as info:
        EngineReadinessAdvisor().assess("postgresql", {}, purpose="delete")  # type: ignore[arg-type]
    assert info.value.code == "READINESS_PURPOSE_INVALID"


# ---------------------------------------------------------------- hechos


@dataclass
class _Facts:
    temp: bool | None = True
    level: int | None = 160
    log: Any = None
    quota: Any = None

    def temp_tables_privilege(self) -> bool | None:
        return self.temp

    def compatibility_level(self) -> int | None:
        return self.level

    def log_space(self) -> Any:
        return self.log

    def tablespace_quota(self) -> Any:
        return self.quota


@dataclass(frozen=True)
class _Log:
    used_percent: float
    percent_growth: bool


@dataclass(frozen=True)
class _Quota:
    tablespace: str
    unlimited: bool
    max_bytes: int | None
    used_bytes: int


def test_without_facts_checks_are_skipped() -> None:
    findings = facts_findings("sqlserver", None)
    assert {(f.level, f.code, f.check) for f in findings} == {
        ("INFO", "readiness_check_skipped", "sqlserver.compatibility_level"),
        ("INFO", "readiness_check_skipped", "sqlserver.log_space"),
    }


@pytest.mark.parametrize(("temp", "level"), [(True, "OK"), (False, "WARNING"), (None, "INFO")])
def test_temp_tables_privilege(temp: bool | None, level: str) -> None:
    (finding,) = facts_findings("mysql", _Facts(temp=temp))
    assert finding.level == level


def test_sqlserver_facts() -> None:
    findings = _by_param(facts_findings("sqlserver", _Facts(level=120, log=_Log(85.0, True))))
    assert findings["compatibility_level"].level == "WARNING"
    assert (findings["log_space"].level, findings["log_space"].current) == ("WARNING", "85%")
    growth = _by_param(facts_findings("sqlserver", _Facts(log=_Log(10.0, True))))["log_space"]
    assert growth.code == "sqlserver_log_growth_info"
    no_permission = _by_param(facts_findings("sqlserver", _Facts(log=None)))["log_space"]
    assert no_permission.code == "sqlserver_log_space_no_permission"


@pytest.mark.parametrize(
    ("quota", "level", "code"),
    [
        (_Quota("USERS", True, None, 0), "OK", ""),
        (_Quota("USERS", False, None, 0), "WARNING", "oracle_tablespace_quota_warning"),
        (_Quota("USERS", False, 100, 95), "WARNING", "oracle_tablespace_quota_full_warning"),
        (_Quota("USERS", False, 100, 10), "OK", ""),
    ],
)
def test_oracle_quota(quota: _Quota, level: str, code: str) -> None:
    (finding,) = facts_findings("oracle", _Facts(quota=quota))
    assert (finding.level, finding.code) == (level, code)


def test_facts_error_is_logged_and_skipped() -> None:
    class _Broken(_Facts):
        def temp_tables_privilege(self) -> bool | None:
            raise RuntimeError("x")

    (finding,) = facts_findings("postgresql", _Broken())
    assert finding.code == "readiness_check_skipped"


def test_advisor_uses_facts_factory_with_connection() -> None:
    seen: list[Any] = []

    def factory(connection: Any) -> _Facts:
        seen.append(connection)
        return _Facts(temp=False)

    conn = _Conn([])
    findings = EngineReadinessAdvisor().check("postgresql", {}, connection=conn, facts=factory)
    assert seen == [conn]
    assert _by_param(findings)["temp_tables_privilege"].level == "WARNING"


# ---------------------------------------------------------------- comprobaciones de escritura


def test_postgresql_write_checks() -> None:
    conn = _Conn(
        [
            (r"pg_is_in_recovery", [(True,)]),
            (r"show transaction_read_only", [("off",)]),
            (r"show max_wal_size", [("1GB",)]),
            (r"show statement_timeout", [("30s",)]),
            (r"show lock_timeout", [("0",)]),
            (r"show server_encoding", [("LATIN1",)]),
            (r"show datestyle", [("SQL, DMY",)]),
            (r"show timezone", [("UTC",)]),
        ]
    )
    found = _by_param(PostgreSQLVariableValidator().check_dynamic(conn, {}))
    assert (found["transaction_read_only"].level, found["transaction_read_only"].current) == ("CRITICAL", "recovery")
    assert found["max_wal_size"].level == "INFO"
    assert found["statement_timeout"].level == "WARNING"
    assert found["lock_timeout"].level == "OK"
    assert found["server_encoding"].level == "WARNING"
    assert found["DateStyle"].level == "INFO"
    assert found["TimeZone"].level == "OK"


def test_mysql_write_checks() -> None:
    conn = _Conn(
        [
            (r"variable_name = 'max_allowed_packet'", [("max_allowed_packet", str(32 * 1_048_576))]),
            (
                r"variable_name in \(",
                [
                    ("read_only", "OFF"),
                    ("super_read_only", "ON"),
                    ("sql_mode", "NO_ENGINE_SUBSTITUTION"),
                    ("character_set_server", "latin1"),
                    ("wait_timeout", "60"),
                    ("innodb_lock_wait_timeout", "50"),
                    ("log_bin", "ON"),
                ],
            ),
        ]
    )
    found = _by_param(MySQLReadinessValidator().check_dynamic(conn, {}))
    assert (found["read_only"].level, found["read_only"].current) == ("CRITICAL", "super_read_only")
    assert found["sql_mode"].level == "WARNING"
    assert found["character_set_server"].level == "INFO"
    assert found["wait_timeout"].level == "INFO"
    assert found["innodb_lock_wait_timeout"].level == "OK"
    assert found["log_bin"].level == "INFO"
    assert (found["max_allowed_packet"].level, found["max_allowed_packet"].code) == (
        "INFO",
        "mysql_max_allowed_packet_info",
    )


def test_sqlserver_write_checks() -> None:
    conn = _Conn([(r"databasepropertyex", [("READ_ONLY",)]), (r"is_read_committed_snapshot_on", [(0,)])])
    found = _by_param(SQLServerVariableValidator().check_dynamic(conn, {}))
    assert found["updateability"].level == "CRITICAL"
    assert found["is_read_committed_snapshot_on"].level == "INFO"


def test_oracle_nls_checks() -> None:
    conn = _Conn(
        [
            (
                r"nls_session_parameters",
                [
                    ("NLS_DATE_FORMAT", "DD-MON-RR"),
                    ("NLS_TIMESTAMP_FORMAT", "YYYY-MM-DD"),
                    ("NLS_NUMERIC_CHARACTERS", ",."),
                ],
            ),
            (r"nls_database_parameters", [("WE8MSWIN1252",)]),
        ]
    )
    found = _by_param(OracleVariableValidator().check_dynamic(conn, {}))
    assert found["nls_date_format"].level == "WARNING"
    assert found["nls_timestamp_format"].level == "OK"
    assert found["nls_numeric_characters"].level == "INFO"
    assert found["nls_characterset"].level == "INFO"


def test_oracle_open_mode_and_max_string_size() -> None:
    conn = _Conn(
        [
            (r"rownum = 1", [(1,)]),
            (r"v\$database", [("READ ONLY",)]),
            (r"v\$parameter", [("STANDARD",)]),
        ]
    )
    validator = OracleVariableValidator()
    found = _by_param(validator._privileged_write_findings(conn))
    assert found["open_mode"].level == "CRITICAL"
    assert found["max_string_size"].level == "INFO"


def test_sqlite_query_only_and_foreign_keys(tmp_path: Path) -> None:
    from sqlalchemy import create_engine, event

    engine = create_engine(f"sqlite:///{tmp_path / 'r.db'}")

    @event.listens_for(engine, "connect")
    def _query_only(dbapi_conn: Any, _record: Any) -> None:
        dbapi_conn.execute("PRAGMA query_only = 1")

    report = EngineReadinessAdvisor().assess(
        "sqlite", {"database": str(tmp_path / "r.db")}, engine=engine, purpose="write"
    )
    found = _by_param(list(report.findings))
    assert found["query_only"].level == "CRITICAL"
    assert found["foreign_keys"].level == "INFO"
    engine.dispose()
