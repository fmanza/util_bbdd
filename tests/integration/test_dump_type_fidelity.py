"""TY-12 (ola 15, 9.1.0): fidelidad de tipos del volcado entre motores distintos (Anexo A del informe de propuestas).

Cada caso crea en el origen y en el destino una tabla ``(id, v)``: ``v`` con el tipo del origen y, en el destino, con el
tipo que emite hoy ``MigrationPlanner`` para ese par. Inserta un valor de referencia con SQL en el origen, vuelca la
tabla con ``DumpOrchestrator`` y compara lo que lee del destino con el valor esperado. Un volcado con error o un valor
distinto es un fallo.

Los casos que hoy fallan llevan ``xfail(strict=True)`` con la historia que los arregla (``.ai/sessions/
2026-12-18-ola15-rendimiento-tipos/PLAN_AUDIT_PLAN.md``): al arreglarse, el test pasa a XPASS y falla hasta que la
historia quite la marca. Así la matriz es también la lista de pendientes.

Conexiones: ``UTIL_BBDD_TEST_<MOTOR>_URL`` (``source scripts/bench_env.example.sh`` con el banco). Un caso sin la URL de
su origen o de su destino se salta. Las tablas (``zzfid_*``) se borran al terminar.
"""

from __future__ import annotations

import datetime as dt
import os
import uuid

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from util_bbdd.dump import DumpConfig, DumpOrchestrator

pytestmark = [pytest.mark.integration, pytest.mark.cross_db]

URL_ENV = {
    "oracle": "UTIL_BBDD_TEST_ORACLE_URL",
    "postgresql": "UTIL_BBDD_TEST_POSTGRESQL_URL",
    "mssql": "UTIL_BBDD_TEST_MSSQL_URL",
    "mariadb": "UTIL_BBDD_TEST_MARIADB_URL",
}
BIG = 2**53 + 1
TEXT_NN = "Año, niño, acción y pingüino. " * 4000  # ~120 KB con tildes y eñes
BLOB_1MB = bytes(range(256)) * 4096
UUID_1 = uuid.UUID("8f14e45f-ceea-467a-9575-6f4a5b5c8b7e")


def _same(expected: Any) -> Callable[[Any], bool]:
    return lambda got: got == expected


def _decimal(expected: str) -> Callable[[Any], bool]:
    return lambda got: got is not None and Decimal(str(got)) == Decimal(expected)


def _instant(expected: dt.datetime) -> Callable[[Any], bool]:
    """Mismo instante y con zona (un valor sin zona no cuenta como el mismo instante)."""
    return lambda got: isinstance(got, dt.datetime) and got.tzinfo is not None and got == expected


def _text(expected: str) -> Callable[[Any], bool]:
    return lambda got: got is not None and str(got).strip().lower() == expected.lower()


@dataclass(frozen=True)
class Case:
    id: str
    source: str
    target: str
    source_type: str
    target_type: str
    value_sql: str
    check: Callable[[Any], bool]
    #: Historia que lo arregla si hoy falla (``xfail(strict=True)``); ``None`` si hoy funciona.
    xfail: str | None = None
    source_setup: list[str] = field(default_factory=list)
    #: Opciones de ``DumpConfig`` del caso (las políticas de L3.2 no cambian el comportamiento por defecto).
    config: dict[str, Any] = field(default_factory=dict)


UTC = dt.UTC
TZ2 = dt.timezone(dt.timedelta(hours=2))

CASES: list[Case] = [
    # ── Oracle como origen ──────────────────────────────────────────────────────────────────────────────────────
    Case("ora-number-int-pg", "oracle", "postgresql", "NUMBER(*,0)", "NUMERIC(38,0)", str(BIG), _same(BIG)),
    Case("ora-number-free-pg", "oracle", "postgresql", "NUMBER", "NUMERIC", "1234567890.123456789",
         _decimal("1234567890.123456789")),
    Case("ora-blob-pg", "oracle", "postgresql", "BLOB", "BYTEA", "TO_BLOB(HEXTORAW('00FF10'))",
         lambda got: bytes(got) == b"\x00\xff\x10"),
    Case("ora-clob-mssql", "oracle", "mssql", "CLOB", "NVARCHAR(MAX)", "TO_CLOB('Año ñandú')", _same("Año ñandú")),
    Case("ora-raw16-pg", "oracle", "postgresql", "RAW(16)", "BYTEA", f"HEXTORAW('{UUID_1.hex}')",
         lambda got: bytes(got) == UUID_1.bytes),
    Case("ora-tstz-pg", "oracle", "postgresql", "TIMESTAMP WITH TIME ZONE", "TIMESTAMPTZ",
         "TIMESTAMP '2026-01-01 10:00:00 +02:00'", _instant(dt.datetime(2026, 1, 1, 8, tzinfo=UTC)),
         xfail="TY-03 (L3.2): la zona se pierde al leer de Oracle; timezone_policy='utc'"),
    Case("ora-tstz-mssql", "oracle", "mssql", "TIMESTAMP WITH TIME ZONE", "DATETIMEOFFSET",
         "TIMESTAMP '2026-01-01 10:00:00 +02:00'", _instant(dt.datetime(2026, 1, 1, 8, tzinfo=UTC)),
         xfail="TY-03 (L3.2): la zona se pierde al leer de Oracle; timezone_policy='utc'"),
    Case("ora-intervalds-pg", "oracle", "postgresql", "INTERVAL DAY TO SECOND", "INTERVAL",
         "INTERVAL '1 02:03:04' DAY TO SECOND", _same(dt.timedelta(days=1, hours=2, minutes=3, seconds=4))),
    Case("ora-intervalym-pg", "oracle", "postgresql", "INTERVAL YEAR TO MONTH", "INTERVAL",
         "INTERVAL '1-2' YEAR TO MONTH", lambda got: got is not None,
         xfail="D-02 (L3.1): IntervalYM de oracledb sin proyección en el origen"),
    Case("ora-binary-double-nan-pg", "oracle", "postgresql", "BINARY_DOUBLE", "DOUBLE PRECISION",
         "BINARY_DOUBLE_NAN", lambda got: got is not None and got != got,
         xfail="L3.2: NaN pasa a NULL; nan_policy='keep' hacia destinos con NaN"),
    # ── SQL Server como origen ──────────────────────────────────────────────────────────────────────────────────
    Case("ss-time-ora", "mssql", "oracle", "TIME", "VARCHAR2(15)", "CAST('10:20:30' AS TIME)",
         _text("10:20:30"),
         xfail="D-01 (L1.2): oracledb rechaza datetime.time; time → ISO hacia texto"),
    Case("ss-dto-mdb", "mssql", "mariadb", "DATETIMEOFFSET", "VARCHAR(35)",
         "CAST('2026-01-01 10:00:00 +02:00' AS DATETIMEOFFSET)", lambda got: got is not None and "+02:00" in str(got),
         xfail="TY-03 (L3.2): la zona se pierde hacia texto; timezone_policy='offset_text'"),
    Case("ss-uuid-ora", "mssql", "oracle", "UNIQUEIDENTIFIER", "CHAR(36)", f"CAST('{UUID_1}' AS UNIQUEIDENTIFIER)",
         _text(str(UUID_1)),
         xfail="D-01 (L1.2): oracledb rechaza uuid.UUID; UUID → str"),
    Case("ss-datetime2-pg", "mssql", "postgresql", "DATETIME2(7)", "TIMESTAMP(6)",
         "CAST('2026-01-01 10:20:30.123456' AS DATETIME2(7))", _same(dt.datetime(2026, 1, 1, 10, 20, 30, 123456))),
    Case("ss-nvarcharmax-mdb", "mssql", "mariadb", "NVARCHAR(MAX)", "LONGTEXT", "N'Año ñandú'", _same("Año ñandú")),
    Case("ss-varbinarymax-pg", "mssql", "postgresql", "VARBINARY(MAX)", "BYTEA", "0x00FF10",
         lambda got: bytes(got) == b"\x00\xff\x10"),
    # ── PostgreSQL como origen ──────────────────────────────────────────────────────────────────────────────────
    Case("pg-uuid-ora", "postgresql", "oracle", "UUID", "CHAR(36)", f"'{UUID_1}'::uuid", _text(str(UUID_1)),
         xfail="D-01 (L1.2): oracledb rechaza uuid.UUID; UUID → str"),
    Case("pg-uuid-mssql", "postgresql", "mssql", "UUID", "UNIQUEIDENTIFIER", f"'{UUID_1}'::uuid",
         _text(str(UUID_1))),
    Case("pg-jsonb-ora", "postgresql", "oracle", "JSONB", "CLOB", """'{"a": 1}'::jsonb""",
         lambda got: got is not None and str(got).replace(" ", "") == '{"a":1}'),
    Case("pg-tstz-mdb", "postgresql", "mariadb", "TIMESTAMPTZ", "DATETIME(6)",
         "'2026-01-01 10:00:00+02'::timestamptz", _same(dt.datetime(2026, 1, 1, 8))),
    Case("pg-numeric-free-ora", "postgresql", "oracle", "NUMERIC", "NUMBER", "1.23456789012345678901",
         _decimal("1.23456789012345678901"),
         xfail="D-01 (L1.2): NUMBER sin precisión se refleja con asdecimal=False y el Decimal pasa a float"),
    Case("pg-money-ora", "postgresql", "oracle", "MONEY", "NUMBER(19,4)", "12.34::money", _decimal("12.34"),
         xfail="D-02 (L3.1): MONEY llega como texto con símbolo; proyección en el origen"),
    Case("pg-empty-string-ora", "postgresql", "oracle", "VARCHAR(10) NOT NULL", "VARCHAR2(10 CHAR) NOT NULL", "''",
         lambda got: got is not None,
         xfail="TY-09 (L3.2): Oracle guarda '' como NULL; empty_string_policy='space'"),
    Case("pg-time-ora", "postgresql", "oracle", "TIME", "VARCHAR2(15)", "'10:20:30'::time", _text("10:20:30"),
         xfail="D-01 (L1.2): oracledb rechaza datetime.time; time → ISO hacia texto"),
    Case("pg-bytea-mdb", "postgresql", "mariadb", "BYTEA", "LONGBLOB", "'\\x00ff10'::bytea",
         lambda got: bytes(got) == b"\x00\xff\x10"),
    Case("pg-text-ora", "postgresql", "oracle", "TEXT", "CLOB", "'Año ñandú'", _same("Año ñandú")),
    # ── MariaDB como origen ─────────────────────────────────────────────────────────────────────────────────────
    Case("mdb-bit8-pg", "mariadb", "postgresql", "BIT(8)", "BIT(8)", "b'10100101'", _text("10100101"),
         xfail="D-02 (L3.1): BIT de MariaDB llega como bytes; proyección en el origen"),
    Case("mdb-int-unsigned-pg", "mariadb", "postgresql", "INT UNSIGNED", "BIGINT", "4000000000", _same(4_000_000_000)),
    Case("mdb-bigint-unsigned-pg", "mariadb", "postgresql", "BIGINT UNSIGNED", "NUMERIC(20,0)",
         "18446744073709551615", _same(18446744073709551615)),
    Case("mdb-zero-date-pg", "mariadb", "postgresql", "DATE", "DATE", "'0000-00-00'", lambda got: got is None,
         source_setup=["SET SESSION sql_mode = ''"],
         xfail="L3.2: fecha cero de MariaDB; zero_date_policy='null'"),
    Case("mdb-datetime6-ora", "mariadb", "oracle", "DATETIME(6)", "TIMESTAMP(6)", "'2026-01-01 10:20:30.123456'",
         _same(dt.datetime(2026, 1, 1, 10, 20, 30, 123456))),
    Case("mdb-longblob-ora", "mariadb", "oracle", "LONGBLOB", "BLOB", "x'00FF10'",
         lambda got: bytes(got) == b"\x00\xff\x10"),
]  # fmt: skip


def _engine(key: str) -> Engine:
    return create_engine(os.environ[URL_ENV[key]])


def _int_type(key: str) -> str:
    return "NUMBER(10)" if key == "oracle" else "INT"


def _drop(engine: Engine, name: str) -> None:
    with engine.connect() as conn:
        try:
            conn.exec_driver_sql(f"DROP TABLE {name}")
            conn.commit()
        except Exception:  # noqa: BLE001 — no existe
            conn.rollback()


def _value(raw: Any) -> Any:
    return raw.read() if hasattr(raw, "read") else raw


def _params() -> Iterator[Any]:
    for case in CASES:
        missing = [URL_ENV[k] for k in (case.source, case.target) if not os.environ.get(URL_ENV[k])]
        marks: list[Any] = []
        if missing:
            marks.append(pytest.mark.skip(reason=f"{', '.join(missing)} no definida"))
        elif case.xfail:
            marks.append(pytest.mark.xfail(strict=True, reason=case.xfail))
        yield pytest.param(case, id=case.id, marks=marks)


@pytest.mark.parametrize("case", list(_params()))
def test_dump_value_fidelity(case: Case, tmp_path: Path) -> None:
    name = f"zzfid_{uuid.uuid4().hex[:8]}"
    source, target = _engine(case.source), _engine(case.target)
    try:
        with source.connect() as conn:
            for statement in case.source_setup:
                conn.exec_driver_sql(statement)
            conn.exec_driver_sql(f"CREATE TABLE {name} (id {_int_type(case.source)} PRIMARY KEY, v {case.source_type})")
            conn.exec_driver_sql(f"INSERT INTO {name} (id, v) VALUES (1, {case.value_sql})")
            conn.commit()
        with target.begin() as conn:
            conn.exec_driver_sql(f"CREATE TABLE {name} (id {_int_type(case.target)} PRIMARY KEY, v {case.target_type})")

        result = DumpOrchestrator(
            DumpConfig(source_engine=source, target_engine=target, tables=[name], output_dir=tmp_path,
                       truncate_target=True, **case.config)
        ).run()  # fmt: skip

        statuses = [(r.status, r.error_msg) for r in result.table_results]
        assert [s for s, _ in statuses] == ["success"], statuses
        with target.connect() as conn:
            got = _value(conn.execute(text(f"SELECT v FROM {name} WHERE id = 1")).scalar_one())
        assert case.check(got), f"valor leído en el destino: {got!r}"
    finally:
        _drop(source, name)
        _drop(target, name)
        source.dispose()
        target.dispose()
