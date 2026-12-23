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
    "mysql": "UTIL_BBDD_TEST_MYSQL_URL",
}
BIG = 2**53 + 1
TEXT_NN = "Año, niño, acción y pingüino. " * 4000  # ~120 KB con tildes y eñes
BLOB_1MB = bytes(range(256)) * 4096
UUID_1 = uuid.UUID("8f14e45f-ceea-467a-9575-6f4a5b5c8b7e")
BITS_12 = "000000000101"  # 12 bits con ceros a la izquierda (D-5)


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
    #: Expresión con que se lee ``v`` del destino (para mirar el texto exacto que guardó el motor).
    read: str = "v"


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
         config={"timezone_policy": "utc"}),
    Case("ora-tstz-mssql", "oracle", "mssql", "TIMESTAMP WITH TIME ZONE", "DATETIMEOFFSET",
         "TIMESTAMP '2026-01-01 10:00:00 +02:00'", _instant(dt.datetime(2026, 1, 1, 8, tzinfo=UTC)),
         config={"timezone_policy": "utc"}),
    Case("ora-intervalds-pg", "oracle", "postgresql", "INTERVAL DAY TO SECOND", "INTERVAL",
         "INTERVAL '1 02:03:04' DAY TO SECOND", _same(dt.timedelta(days=1, hours=2, minutes=3, seconds=4))),
    Case("ora-intervalym-pg", "oracle", "postgresql", "INTERVAL YEAR TO MONTH", "INTERVAL",
         "INTERVAL '1-2' YEAR TO MONTH", lambda got: got is not None),
    Case("ora-binary-double-nan-pg", "oracle", "postgresql", "BINARY_DOUBLE", "DOUBLE PRECISION",
         "BINARY_DOUBLE_NAN", lambda got: got is not None and got != got,
         config={"nan_policy": "keep"}),
    # TY-07/TY-10 (L3.3d): BFILE como ruta (bfile_mode="path", por defecto) y XMLTYPE como texto.
    Case("ora-bfile-path-pg", "oracle", "postgresql", "BFILE", "TEXT", "BFILENAME('DATA_PUMP_DIR', 'a.txt')",
         _same("DATA_PUMP_DIR/a.txt")),
    Case("ora-xmltype-pg", "oracle", "postgresql", "XMLTYPE", "TEXT", "XMLTYPE('<a>1</a>')",
         lambda got: got is not None and "<a>1</a>" in got),
    # TY-13 C (L3.4): alternativas con conversión de valores (TypeChoice.value_adapters).
    Case("ora-raw16-uuid-pg", "oracle", "postgresql", "RAW(16)", "UUID", f"HEXTORAW('{UUID_1.hex}')", _text(str(UUID_1))),
    Case("ora-raw16-uuid-mssql", "oracle", "mssql", "RAW(16)", "UNIQUEIDENTIFIER", f"HEXTORAW('{UUID_1.hex}')",
         _text(str(UUID_1))),
    Case("ora-raw16-uuid-mdb", "oracle", "mariadb", "RAW(16)", "UUID", f"HEXTORAW('{UUID_1.hex}')",
         _text(str(UUID_1))),
    Case("ora-intervalds-text-mssql", "oracle", "mssql", "INTERVAL DAY TO SECOND", "VARCHAR(30)",
         "INTERVAL '1 02:03:04' DAY TO SECOND", _same("P1DT2H3M4S")),
    # Hotfix 9.2.1: el tipo por defecto de migrate para INTERVAL DAY TO SECOND hacia SQL Server y MariaDB (microsegundos).
    Case("ora-intervalds-bigint-mssql", "oracle", "mssql", "INTERVAL DAY TO SECOND", "BIGINT",
         "INTERVAL '1 02:03:04.5' DAY TO SECOND", _same(93_784_500_000)),
    Case("ora-intervalds-bigint-mdb", "oracle", "mariadb", "INTERVAL DAY TO SECOND", "BIGINT",
         "INTERVAL '1 02:03:04.5' DAY TO SECOND", _same(93_784_500_000)),
    # ── SQL Server como origen ──────────────────────────────────────────────────────────────────────────────────
    Case("ss-time-ora", "mssql", "oracle", "TIME", "VARCHAR2(15)", "CAST('10:20:30' AS TIME)",
         _text("10:20:30")),
    Case("ss-dto-mdb", "mssql", "mariadb", "DATETIMEOFFSET", "VARCHAR(35)",
         "CAST('2026-01-01 10:00:00 +02:00' AS DATETIMEOFFSET)", lambda got: got is not None and "+02:00" in str(got),
         config={"timezone_policy": "offset_text"}),
    Case("ss-uuid-ora", "mssql", "oracle", "UNIQUEIDENTIFIER", "CHAR(36)", f"CAST('{UUID_1}' AS UNIQUEIDENTIFIER)",
         _text(str(UUID_1))),
    Case("ss-datetime2-pg", "mssql", "postgresql", "DATETIME2(7)", "TIMESTAMP(6)",
         "CAST('2026-01-01 10:20:30.123456' AS DATETIME2(7))", _same(dt.datetime(2026, 1, 1, 10, 20, 30, 123456))),
    Case("ss-nvarcharmax-mdb", "mssql", "mariadb", "NVARCHAR(MAX)", "LONGTEXT", "N'Año ñandú'", _same("Año ñandú")),
    # 9.3.0 (C-17 y C-12 de R-0): texto nacional sin límite → NCLOB; UNIQUEIDENTIFIER → RAW(16) (texto con pyodbc)
    Case("ss-nvarcharmax-ora", "mssql", "oracle", "NVARCHAR(MAX)", "NCLOB", "N'Año ñandú 漢字'", _same("Año ñandú 漢字")),
    Case("ss-uuid-raw16-ora", "mssql", "oracle", "UNIQUEIDENTIFIER", "RAW(16)", f"CAST('{UUID_1}' AS UNIQUEIDENTIFIER)",
         lambda got: bytes(got) == UUID_1.bytes),
    Case("ss-varbinarymax-pg", "mssql", "postgresql", "VARBINARY(MAX)", "BYTEA", "0x00FF10",
         lambda got: bytes(got) == b"\x00\xff\x10"),
    # ── PostgreSQL como origen ──────────────────────────────────────────────────────────────────────────────────
    Case("pg-uuid-ora", "postgresql", "oracle", "UUID", "CHAR(36)", f"'{UUID_1}'::uuid", _text(str(UUID_1))),
    Case("pg-uuid-mssql", "postgresql", "mssql", "UUID", "UNIQUEIDENTIFIER", f"'{UUID_1}'::uuid",
         _text(str(UUID_1))),
    Case("pg-jsonb-ora", "postgresql", "oracle", "JSONB", "CLOB", """'{"a": 1}'::jsonb""",
         lambda got: got is not None and str(got).replace(" ", "") == '{"a":1}'),
    Case("pg-tstz-mdb", "postgresql", "mariadb", "TIMESTAMPTZ", "DATETIME(6)",
         "'2026-01-01 10:00:00+02'::timestamptz", _same(dt.datetime(2026, 1, 1, 8))),
    Case("pg-numeric-free-ora", "postgresql", "oracle", "NUMERIC", "NUMBER", "1.23456789012345678901",
         _decimal("1.23456789012345678901")),
    Case("pg-money-ora", "postgresql", "oracle", "MONEY", "NUMBER(19,4)", "12.34::money", _decimal("12.34")),
    Case("pg-empty-string-ora", "postgresql", "oracle", "VARCHAR(10) NOT NULL", "VARCHAR2(10 CHAR) NOT NULL", "''",
         lambda got: got is not None,
         config={"empty_string_policy": "space"}),
    Case("pg-uuid-raw16-ora", "postgresql", "oracle", "UUID", "RAW(16)", f"'{UUID_1}'::uuid",
         lambda got: bytes(got) == UUID_1.bytes),
    Case("pg-bool-char1-ora", "postgresql", "oracle", "BOOLEAN", "CHAR(1)", "true", _same("1")),
    Case("pg-interval-bigint-mdb", "postgresql", "mariadb", "INTERVAL", "BIGINT", "'1 second'::interval",
         _same(1_000_000)),
    Case("pg-interval-text-mdb", "postgresql", "mariadb", "INTERVAL", "VARCHAR(30)", "'1 day 02:03:04'::interval",
         _same("P1DT2H3M4S")),
    Case("pg-time-ora", "postgresql", "oracle", "TIME", "VARCHAR2(15)", "'10:20:30'::time", _text("10:20:30")),
    # 9.3.0 (C-19 de R-0): la cadena de bits llega como texto; BIT(n) de MariaDB la recibe como entero y por encima
    # de BIT(64), que MariaDB/MySQL rechazan, va como texto
    Case("pg-bit8-mdb", "postgresql", "mariadb", "BIT(8)", "BIT(8)", "B'10100101'",
         lambda got: got is not None and int.from_bytes(bytes(got), "big") == 0b10100101),
    Case("pg-bit70-mdb", "postgresql", "mariadb", "BIT(70)", "CHAR(70)", "B'" + "10" * 35 + "'", _same("10" * 35)),
    # 9.3.0 (D-5): cadena de bits sin tipo nativo en el destino → texto '0'/'1'; BIT(1) → booleano o número. Con el
    # plan y el volcado de 9.2.x, todos estos casos fallaban.
    Case("pg-bit1-mssql", "postgresql", "mssql", "BIT(1)", "BIT", "B'1'", lambda got: got in (True, 1)),
    Case("pg-bit1-null-mssql", "postgresql", "mssql", "BIT(1)", "BIT", "NULL", _same(None)),
    Case("pg-bit12-mssql", "postgresql", "mssql", "BIT(12)", "CHAR(12)", f"B'{BITS_12}'", _same(BITS_12)),
    Case("pg-varbit12-mssql", "postgresql", "mssql", "BIT VARYING(12)", "VARCHAR(12)", f"B'{BITS_12}'",
         _same(BITS_12)),
    Case("pg-varbit12-mdb", "postgresql", "mariadb", "BIT VARYING(12)", "VARCHAR(12)", f"B'{BITS_12}'",
         _same(BITS_12)),
    # 9.3.0 (D-6): BIT(1) hacia Oracle, el tipo por defecto (CHAR(1)) y las alternativas de type_choices
    Case("pg-bit1-char1-ora", "postgresql", "oracle", "BIT(1)", "CHAR(1)", "B'1'", _same("1")),
    Case("pg-bit1-number-ora", "postgresql", "oracle", "BIT(1)", "NUMBER(1,0)", "B'1'", _same(1)),
    Case("pg-bit1-bool-ora", "postgresql", "oracle", "BIT(1)", "BOOLEAN", "B'0'", lambda got: got in (False, 0)),
    Case("pg-bytea-mdb", "postgresql", "mariadb", "BYTEA", "LONGBLOB", "'\\x00ff10'::bytea",
         lambda got: bytes(got) == b"\x00\xff\x10"),
    Case("pg-text-ora", "postgresql", "oracle", "TEXT", "CLOB", "'Año ñandú'", _same("Año ñandú")),
    # ── MariaDB como origen ─────────────────────────────────────────────────────────────────────────────────────
    Case("mdb-bit8-pg", "mariadb", "postgresql", "BIT(8)", "BIT(8)", "b'10100101'", _text("10100101")),
    # 9.3.0 (D-5): BIT(1) se lee como '0'/'1' (antes bytes b'\x01'); BIT(n > 1) → CHAR(n) en SQL Server y Oracle
    Case("mdb-bit1-pg", "mariadb", "postgresql", "BIT(1)", "BIT(1)", "b'1'", _text("1")),
    Case("mdb-bit1-mssql", "mariadb", "mssql", "BIT(1)", "BIT", "b'1'", lambda got: got in (True, 1)),
    Case("mdb-bit1-zero-mssql", "mariadb", "mssql", "BIT(1)", "BIT", "b'0'", lambda got: got in (False, 0)),
    Case("mdb-bit1-ora", "mariadb", "oracle", "BIT(1)", "NUMBER(1,0)", "b'1'", _same(1)),
    Case("mdb-bit12-mssql", "mariadb", "mssql", "BIT(12)", "CHAR(12)", f"b'{BITS_12}'", _same(BITS_12)),
    Case("mdb-bit12-ora", "mariadb", "oracle", "BIT(12)", "CHAR(12)", f"b'{BITS_12}'", _same(BITS_12)),
    # 9.3.0 (D-6): alternativas de la elección BIT(1) hacia Oracle (type_choices)
    Case("mdb-bit1-bool-ora", "mariadb", "oracle", "BIT(1)", "BOOLEAN", "b'1'", lambda got: got in (True, 1)),
    Case("mdb-bit1-char1-ora", "mariadb", "oracle", "BIT(1)", "CHAR(1)", "b'1'", _same("1")),
    # TY-13 B1 (L3.3b): TINYINT(1) hacia el tipo lógico elegido con type_overrides.
    Case("mdb-tinyint1-bool-pg", "mariadb", "postgresql", "TINYINT(1)", "BOOLEAN", "1", _same(True)),
    Case("mdb-tinyint1-bit-mssql", "mariadb", "mssql", "TINYINT(1)", "BIT", "1", lambda got: got in (True, 1)),
    Case("mdb-tinyint1-bool-ora", "mariadb", "oracle", "TINYINT(1)", "BOOLEAN", "1", lambda got: got in (True, 1)),
    # 9.3.0 (C-11b y C-12 de R-0): TINYINT(1) → CHAR(1) '1'/'0'; UUID (texto en el driver) → RAW(16)
    Case("mdb-tinyint1-char1-ora", "mariadb", "oracle", "TINYINT(1)", "CHAR(1)", "1", _same("1")),
    Case("mdb-uuid-raw16-ora", "mariadb", "oracle", "UUID", "RAW(16)", f"'{UUID_1}'",
         lambda got: bytes(got) == UUID_1.bytes),
    Case("mdb-int-unsigned-pg", "mariadb", "postgresql", "INT UNSIGNED", "BIGINT", "4000000000", _same(4_000_000_000)),
    Case("mdb-bigint-unsigned-pg", "mariadb", "postgresql", "BIGINT UNSIGNED", "NUMERIC(20,0)",
         "18446744073709551615", _same(18446744073709551615)),
    Case("mdb-zero-date-pg", "mariadb", "postgresql", "DATE", "DATE", "'0000-00-00'", lambda got: got is None,
         source_setup=["SET SESSION sql_mode = ''"],
         config={"zero_date_policy": "null"}),
    Case("mdb-datetime6-ora", "mariadb", "oracle", "DATETIME(6)", "TIMESTAMP(6)", "'2026-01-01 10:20:30.123456'",
         _same(dt.datetime(2026, 1, 1, 10, 20, 30, 123456))),
    Case("mdb-longblob-ora", "mariadb", "oracle", "LONGBLOB", "BLOB", "x'00FF10'",
         lambda got: bytes(got) == b"\x00\xff\x10"),
    # 9.3.0 (corrección F-2): TINYBLOB cabe en línea, como TINYTEXT; antes BLOB
    Case("mdb-tinyblob-ora", "mariadb", "oracle", "TINYBLOB", "RAW(255)", "x'00FF10'",
         lambda got: bytes(got) == b"\x00\xff\x10"),
    # ── 9.6.0 (plan de correcciones, 02_DUMP): D-6 y D-15 a D-19 ────────────────────────────────────────────────
    Case("pg-jsonb-digits-text", "postgresql", "postgresql", "JSONB", "TEXT", """'{"n": 12345678901234567890.123456789}'""",
         _same('{"n": 12345678901234567890.123456789}')),
    Case("pg-jsonb-digits-jsonb", "postgresql", "postgresql", "JSONB", "JSONB",
         """'{"n": 12345678901234567890.123456789}'""", _same('{"n": 12345678901234567890.123456789}'), read="v::text"),
    Case("pg-json-null-jsonb", "postgresql", "postgresql", "JSON", "JSONB", "'null'", _same("null"), read="v::text"),
    Case("pg-json-string-jsonb", "postgresql", "postgresql", "JSON", "JSONB", """'"abc"'""", _same('"abc"'), read="v::text"),
    Case("pg-jsonb-mdb", "postgresql", "mariadb", "JSONB", "JSON", """'{"n": 1234567890123456789.5}'""",
         lambda got: "1234567890123456789.5" in got),
    Case("pg-interval-months", "postgresql", "postgresql", "INTERVAL", "INTERVAL", "'1 mon 2 days 03:00:00'",
         _same("1 mon 2 days 03:00:00"), read="v::text"),
    Case("pg-interval-text", "postgresql", "mssql", "INTERVAL", "NVARCHAR(60)", "'1 mon 2 days'", _same("P1M2DT0H0M0S")),
    Case("pg-inet-mssql", "postgresql", "mssql", "INET", "NVARCHAR(60)", "'10.0.0.1/8'", _same("10.0.0.1/8")),
    Case("pg-inf-float-mysql", "postgresql", "mysql", "FLOAT8", "DOUBLE", "'Infinity'", lambda got: got is None),
    Case("pg-inf-numeric-mssql", "postgresql", "mssql", "NUMERIC", "DECIMAL(10,2)", "'-Infinity'", lambda got: got is None),
    Case("pg-tstz-text-mdb", "postgresql", "mariadb", "TIMESTAMPTZ", "VARCHAR(60)", "'2026-01-01 10:00:00+02'",
         lambda got: dt.datetime.fromisoformat(got) == dt.datetime(2026, 1, 1, 8, tzinfo=UTC)),
    Case("ora-tstz-text-pg", "oracle", "postgresql", "TIMESTAMP WITH TIME ZONE", "TEXT",
         "TIMESTAMP '2026-01-01 10:00:00 +02:00'",
         lambda got: dt.datetime.fromisoformat(got.replace(" +", "+")) == dt.datetime(2026, 1, 1, 8, tzinfo=UTC)),
    Case("mysql-time-pg", "mysql", "postgresql", "TIME(6)", "TIME(6)", "'23:59:58.000005'", _same(dt.time(23, 59, 58, 5))),
    Case("mdb-time-mssql", "mariadb", "mssql", "TIME", "TIME", "'10:20:30'", _same(dt.time(10, 20, 30))),
    Case("ms-variant-datetime-pg", "mssql", "postgresql", "SQL_VARIANT", "TEXT",
         "CAST('2026-01-02T03:04:05.123' AS DATETIME)", _same("2026-01-02 03:04:05.123")),
    Case("ms-variant-float-pg", "mssql", "postgresql", "SQL_VARIANT", "TEXT", "CAST(0.1234567890123456 AS FLOAT)",
         lambda got: float(got) == 0.1234567890123456),
    Case("ms-variant-money-pg", "mssql", "postgresql", "SQL_VARIANT", "TEXT", "CAST(1234.5678 AS MONEY)", _same("1234.5678")),
    Case("ms-variant-binary-pg", "mssql", "postgresql", "SQL_VARIANT", "TEXT", "CAST(0x00FF10 AS VARBINARY(3))",
         _same("0x00FF10")),
    Case("ms-variant-text-pg", "mssql", "postgresql", "SQL_VARIANT", "TEXT", "N'Año'", _same("Año")),
    Case("ms-variant-decimal-pg", "mssql", "postgresql", "SQL_VARIANT", "TEXT", "CAST(12345678901234.567 AS DECIMAL(20,3))",
         _same("12345678901234.567")),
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
        options = dict(case.config)
        target_name = name
        if case.source == case.target:  # misma base: el destino va en su propio esquema
            options["target_schema"], target_name = name, f"{name}.{name}"
        with target.begin() as conn:
            if case.source == case.target:
                conn.exec_driver_sql(f"CREATE SCHEMA {name}")
            conn.exec_driver_sql(
                f"CREATE TABLE {target_name} (id {_int_type(case.target)} PRIMARY KEY, v {case.target_type})"
            )

        result = DumpOrchestrator(
            DumpConfig(source_engine=source, target_engine=target, tables=[name], output_dir=tmp_path,
                       truncate_target=True, **options)
        ).run()  # fmt: skip

        statuses = [(r.status, r.error_msg) for r in result.table_results]
        assert [s for s, _ in statuses] == ["success"], statuses
        with target.connect() as conn:
            got = _value(conn.execute(text(f"SELECT {case.read} FROM {target_name} WHERE id = 1")).scalar_one())
        assert case.check(got), f"valor leído en el destino: {got!r}"
    finally:
        if case.source == case.target:
            with target.begin() as conn:
                conn.exec_driver_sql(f"DROP SCHEMA IF EXISTS {name} CASCADE")
        _drop(source, name)
        _drop(target, name)
        source.dispose()
        target.dispose()
