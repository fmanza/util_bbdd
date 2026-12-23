"""Proyección en el origen, políticas de valores y avisos de tipos del volcado (L3.1 y L3.2 de la ola 15).

Las piezas puras (:mod:`util_bbdd.dump._value_policies`) se prueban por dialecto sin servidor; el cableado en
:class:`DumpOrchestrator` (avisos del plan, ``type_check="strict"``, lista del ``SELECT``) con SQLite. Los valores
reales de cada motor los cubre ``tests/integration/test_dump_type_fidelity.py``.
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import math

from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from sqlalchemy import create_engine, text
from sqlalchemy.dialects import mssql, mysql, oracle, postgresql
from sqlalchemy.sql import sqltypes

from util_bbdd.bulk.normalize import dataframe_to_sql_columns
from util_bbdd.dump import DumpConfig, DumpOrchestrator
from util_bbdd.dump._value_policies import (
    as_text,
    blocks_server_copy,
    build_chunk_policy,
    is_unsupported,
    projection,
    type_warnings,
)
from util_bbdd.exceptions import DumpError, InvalidArgumentError

pytestmark = pytest.mark.unit


def _col(name: str, type_: Any, nullable: bool = True) -> dict[str, Any]:
    return {"name": name, "type": type_, "nullable": nullable}


def _policy(src: dict[str, Any], dst: dict[str, Any], source: str = "postgresql", target: str = "oracle", **kw: Any):
    options = {
        "timezone_policy": "naive",
        "empty_string_policy": "null",
        "nan_policy": "null",
        "zero_date_policy": "error",
    }
    options.update(kw)
    return build_chunk_policy("t", source, target, [(src, dst)], **options)


# ── projection ──────────────────────────────────────────────────────────────────────────────────────────────────


class TestProjection:
    def test_pg_json_and_interval_are_read_as_text(self) -> None:
        """D-15 y D-16 (9.6.0): psycopg pasaba los números por float y ``timedelta`` no tiene meses."""
        json_col, interval = _col("j", postgresql.JSONB()), _col("i", postgresql.INTERVAL())
        assert projection("postgresql", '"j"', json_col, None, "naive") == '"j"::text'
        as_text_too = projection(
            "postgresql", '"i"', interval, None, "naive", target=_col("i", sqltypes.String(50)), target_dialect="oracle"
        )
        same = projection("postgresql", '"i"', interval, None, "naive", target=interval, target_dialect="postgresql")
        other = projection(
            "postgresql", '"i"', interval, None, "naive", target=_col("i", sqltypes.Interval()), target_dialect="oracle"
        )
        assert other is None and as_text_too == same
        assert as_text_too is not None and "EXTRACT(MONTH FROM" in as_text_too

    @pytest.mark.parametrize(
        ("read", "expected"),
        [
            ("0 1 7384000000", "P1DT2H3M4S"),  # sin meses, el formato de siempre
            ("1 2 10800000005", "P1M2DT3H0M0.000005S"),
            ("-14 0 -1500000", "P-14M0DT-0H-0M-1.5S"),
            ("infinity", "infinity"),
            (None, None),
        ],
    )
    def test_interval_with_months(self, read: str | None, expected: str | None) -> None:
        policy = _policy(_col("c", postgresql.INTERVAL()), _col("c", sqltypes.String(50)))
        assert _apply(policy, [read]) == [expected]

    def test_only_conversions_block_the_server_copy(self) -> None:
        jsonb, zoned = _col("j", postgresql.JSONB()), _col("z", postgresql.TIMESTAMP(timezone=True))
        assert blocks_server_copy("x", jsonb, jsonb) is False
        assert blocks_server_copy("x", jsonb, _col("j", sqltypes.Text())) is True
        assert blocks_server_copy("x", zoned, zoned) is True
        assert blocks_server_copy(None, jsonb, _col("j", sqltypes.Text())) is False

    def test_pg_money_is_read_as_numeric(self) -> None:
        assert projection("postgresql", '"m"', _col("m", postgresql.MONEY()), None, "naive") == '"m"::numeric'

    def test_mariadb_bit_wider_than_one_is_read_as_bits(self) -> None:
        expr = projection("mariadb", "`b`", _col("b", mysql.BIT(8)), None, "naive")
        assert expr == "LPAD(BIN(`b`), 8, '0')"

    def test_bit_1_is_read_as_bits_too(self) -> None:
        """D-5 (9.3.0): antes BIT(1) llegaba como bytes ``b'\x01'``, que solo aceptaba otro ``BIT`` de MariaDB/MySQL."""
        assert projection("mysql", "`b`", _col("b", mysql.BIT(1)), None, "naive") == "LPAD(BIN(`b`), 1, '0')"

    def test_oracle_interval_year_to_month_from_the_catalog(self) -> None:
        expr = projection("oracle", '"I"', _col("i", sqltypes.NullType()), "INTERVAL YEAR(2) TO MONTH", "naive")
        assert expr is not None and "EXTRACT(YEAR" in expr and "' months'" in expr

    @pytest.mark.parametrize(
        ("policy", "expected"),
        [("naive", None), ("utc", 'SYS_EXTRACT_UTC("T")'), ("offset_text", "TO_CHAR(")],
    )
    def test_oracle_timestamp_with_time_zone(self, policy: str, expected: str | None) -> None:
        expr = projection("oracle", '"T"', _col("t", oracle.TIMESTAMP(timezone=True)), None, policy)
        if expected is None:
            assert expr is None
        else:
            assert expr is not None and expr.startswith(expected)

    def test_mssql_sql_variant_is_read_as_text(self) -> None:
        column = _col("v", mssql.SQL_VARIANT())
        expr = projection("mssql", "[v]", column, None, "naive")
        # D-6 (9.6.0): cada tipo base con el estilo que no pierde precisión
        assert expr is not None and expr.startswith("CASE CAST(SQL_VARIANT_PROPERTY([v], 'BaseType')")
        assert "WHEN 'datetime' THEN CONVERT(NVARCHAR(MAX), CAST([v] AS DATETIME), 121)" in expr
        assert expr.endswith("ELSE CONVERT(NVARCHAR(MAX), CAST([v] AS NVARCHAR(4000))) END")

    def test_ordinary_column_is_read_as_is(self) -> None:
        assert projection("postgresql", '"n"', _col("n", sqltypes.Integer()), None, "utc") is None


class TestUnsupported:
    def test_unknown_type_without_projection_is_unsupported(self) -> None:
        assert is_unsupported("oracle", _col("x", sqltypes.NullType()), "SDO_GEOMETRY")

    def test_unknown_type_with_projection_is_supported(self) -> None:
        assert not is_unsupported("oracle", _col("x", sqltypes.NullType()), "INTERVAL YEAR(2) TO MONTH")

    def test_known_type_is_supported(self) -> None:
        assert not is_unsupported("postgresql", _col("x", sqltypes.Integer()), None)

    @pytest.mark.parametrize(
        ("dialect", "expected"),
        [
            ("oracle", "TO_CHAR(c)"),
            ("mssql", "CAST(c AS NVARCHAR(MAX))"),
            ("mariadb", "CAST(c AS CHAR)"),
            ("postgresql", "CAST(c AS TEXT)"),
        ],
    )
    def test_as_text(self, dialect: str, expected: str) -> None:
        assert as_text(dialect, "c") == expected


# ── ChunkPolicy ─────────────────────────────────────────────────────────────────────────────────────────────────


def _apply(policy: Any, values: list[Any], name: str = "c") -> list[Any]:
    return list(policy.apply(pd.DataFrame({name: pd.Series(values, dtype=object)}))[name])


class TestChunkPolicy:
    def test_defaults_change_nothing(self) -> None:
        src = _col("c", postgresql.TIMESTAMP(timezone=True))
        assert _policy(src, _col("c", sqltypes.DateTime())).transforms == {}

    def test_text_targets_keep_the_offset(self) -> None:
        """D-17 (9.6.0): el texto puede guardar la zona; antes se perdía en silencio."""
        policy = _policy(_col("c", postgresql.TIMESTAMP(timezone=True)), _col("c", sqltypes.String(40)))
        value = dt.datetime(2026, 1, 1, 10, tzinfo=dt.timezone(dt.timedelta(hours=2)))
        assert _apply(policy, [value, None]) == ["2026-01-01T10:00:00+02:00", None]

    @pytest.mark.parametrize("value", [dt.timedelta(hours=-1, minutes=-30), dt.timedelta(hours=36)])
    def test_mysql_time_out_of_a_day(self, value: dt.timedelta) -> None:
        """D-18 (9.6.0): error con la columna, sin recortar; con ``isolate`` se aparta la fila."""
        src, dst = _col("c", mysql.TIME()), _col("c", sqltypes.Time())
        ok = dt.timedelta(hours=23, minutes=59, seconds=59, microseconds=5)
        policy = _policy(src, dst, source="mysql", target="postgresql")
        assert _apply(policy, [ok, None]) == [dt.time(23, 59, 59, 5), None]
        with pytest.raises(DumpError, match=r"t\.c: la hora (-01:30:00|36:00:00)") as info:
            _apply(policy, [value])
        assert info.value.code == "DUMP_TIME_OUT_OF_RANGE"
        assert _apply(_policy(src, dst, source="mysql", target="postgresql", isolate=True), [value]) == [value]

    def test_mysql_time_between_mysql_engines_is_untouched(self) -> None:
        assert (
            _policy(_col("c", mysql.TIME()), _col("c", mysql.TIME()), source="mysql", target="mariadb").transforms == {}
        )

    def test_ip_addresses_to_text(self) -> None:
        policy = _policy(_col("c", postgresql.INET()), _col("c", sqltypes.String(50)))
        assert _apply(policy, [ipaddress.ip_interface("10.0.0.1/8"), None]) == ["10.0.0.1/8", None]

    def test_infinity_for_engines_without_it(self, caplog: pytest.LogCaptureFixture) -> None:
        """D-19 (9.6.0)."""
        src, dst = _col("c", sqltypes.Numeric()), _col("c", sqltypes.Numeric(10, 2))
        values = [Decimal("Infinity"), float("-inf"), Decimal("1.5"), None]
        assert _apply(_policy(src, dst, target="mysql"), values) == [None, None, Decimal("1.5"), None]
        assert "2 valores infinitos" in caplog.text
        with pytest.raises(DumpError) as info:
            _apply(_policy(src, dst, target="mssql", nan_policy="error"), values)
        assert info.value.code == "DUMP_INFINITY_VALUE"
        assert _policy(src, dst, target="mysql", nan_policy="keep").transforms == {}
        assert _policy(src, dst, target="oracle").transforms == {}

    def test_utc_converts_aware_values_and_drops_the_zone_for_naive_targets(self) -> None:
        src = _col("c", postgresql.TIMESTAMP(timezone=True))
        policy = _policy(src, _col("c", sqltypes.DateTime()), target="mariadb", timezone_policy="utc")
        value = dt.datetime(2026, 1, 1, 10, tzinfo=dt.timezone(dt.timedelta(hours=2)))
        assert _apply(policy, [value, None]) == [dt.datetime(2026, 1, 1, 8), None]

    def test_utc_keeps_the_zone_for_targets_with_zone(self) -> None:
        src = _col("c", oracle.TIMESTAMP(timezone=True))
        dst = _col("c", postgresql.TIMESTAMP(timezone=True))
        policy = _policy(src, dst, source="oracle", target="postgresql", timezone_policy="utc")
        # SYS_EXTRACT_UTC entrega la hora UTC sin zona: se marca como UTC.
        assert _apply(policy, [dt.datetime(2026, 1, 1, 8)]) == [dt.datetime(2026, 1, 1, 8, tzinfo=dt.UTC)]

    def test_offset_text_writes_iso_with_offset(self) -> None:
        src = _col("c", mssql.DATETIMEOFFSET())
        policy = _policy(src, _col("c", sqltypes.String(35)), source="mssql", target="mariadb",
                         timezone_policy="offset_text")  # fmt: skip
        value = dt.datetime(2026, 1, 1, 10, tzinfo=dt.timezone(dt.timedelta(hours=2)))
        assert _apply(policy, [value]) == ["2026-01-01T10:00:00+02:00"]

    def test_empty_string_to_oracle_as_space(self) -> None:
        policy = _policy(_col("c", sqltypes.String(10)), _col("c", sqltypes.String(10)), empty_string_policy="space")
        assert _apply(policy, ["", "a", None]) == [" ", "a", None]

    def test_empty_string_to_oracle_as_error(self) -> None:
        policy = _policy(_col("c", sqltypes.String(10)), _col("c", sqltypes.String(10)), empty_string_policy="error")
        with pytest.raises(DumpError) as info:
            _apply(policy, ["a", ""])
        assert info.value.code == "DUMP_EMPTY_STRING_TO_ORACLE"

    def test_empty_string_policy_only_applies_to_oracle_targets(self) -> None:
        src, dst = _col("c", sqltypes.String(10)), _col("c", sqltypes.String(10))
        assert _policy(src, dst, target="postgresql", empty_string_policy="space").transforms == {}

    def test_nan_as_error(self) -> None:
        policy = _policy(_col("c", sqltypes.Float()), _col("c", sqltypes.Float()), nan_policy="error")
        assert _apply(policy, [1.5, None]) == [1.5, None]
        with pytest.raises(DumpError) as info:
            _apply(policy, [float("nan")])
        assert info.value.code == "DUMP_NAN_VALUE"

    def test_zero_dates_as_null(self) -> None:
        src, dst = _col("c", sqltypes.Date()), _col("c", sqltypes.Date())
        policy = _policy(src, dst, source="mariadb", target="postgresql", zero_date_policy="null")
        assert _apply(policy, ["0000-00-00", dt.date(2026, 1, 1)]) == [None, dt.date(2026, 1, 1)]


# ── type_warnings ───────────────────────────────────────────────────────────────────────────────────────────────


def _codes(src: Any, dst: Any, target: str = "postgresql", policy: str = "null") -> list[str]:
    return [code for code, *_ in type_warnings(src, dst, target, empty_string_policy=policy)]


class TestBitStrings:
    """D-5 (9.3.0): la cadena de bits de PostgreSQL y MariaDB/MySQL (``'0101…'``) hacia un destino booleano o numérico."""

    @pytest.mark.parametrize(
        ("source", "src_type"),
        [("postgresql", postgresql.BIT(1)), ("mariadb", mysql.BIT(1)), ("mysql", mysql.BIT(1))],
    )
    def test_to_sqlserver_bit_as_booleans(self, source: str, src_type: Any) -> None:
        policy = _policy(_col("b", src_type), _col("b", mssql.BIT()), source=source, target="mssql")
        chunk = policy.apply(pd.DataFrame({"b": pd.Series(["1", "0", None], dtype=object)}))
        assert list(chunk["b"]) == [True, False, None]

    @pytest.mark.parametrize("dst_type", [oracle.NUMBER(1, 0), sqltypes.Integer(), mysql.TINYINT(1)])
    def test_to_numbers_as_integers(self, dst_type: Any) -> None:
        policy = _policy(_col("b", mysql.BIT(12)), _col("b", dst_type), source="mariadb")
        chunk = policy.apply(pd.DataFrame({"b": pd.Series(["000000000101", "1", None], dtype=object)}))
        assert list(chunk["b"]) == [5, 1, None]

    @pytest.mark.parametrize(
        "dst_type", [sqltypes.String(12), postgresql.BIT(12), mysql.BIT(12), sqltypes.LargeBinary()]
    )
    def test_text_and_native_bits_stay_as_text(self, dst_type: Any) -> None:
        """Texto y BIT nativo: tal cual (``BulkCrud`` convierte al entero que pide ``BIT`` de MariaDB/MySQL)."""
        policy = _policy(_col("b", postgresql.BIT(12)), _col("b", dst_type), target="mariadb")
        assert "b" not in policy.transforms

    def test_a_value_that_does_not_fit_a_boolean_is_left_for_the_driver(self) -> None:
        """``'0101'`` hacia un booleano se deja como está: el driver lo rechaza en lugar de perder bits."""
        policy = _policy(_col("b", postgresql.BIT(4)), _col("b", mssql.BIT()), target="mssql")
        assert list(policy.apply(pd.DataFrame({"b": ["0101"]}))["b"]) == ["0101"]

    def test_sqlserver_bit_as_source_is_not_a_bit_string(self) -> None:
        """El ``BIT`` de SQL Server es booleano: no pasa por el paso de bits."""
        policy = _policy(_col("b", mssql.BIT()), _col("b", oracle.NUMBER(1, 0)), source="mssql")
        assert "b" not in policy.transforms


class TestTypeWarnings:
    def test_shorter_text(self) -> None:
        assert _codes(_col("c", sqltypes.String(50)), _col("c", sqltypes.String(10))) == ["TYPE_NARROWING"]

    def test_narrower_numeric(self) -> None:
        src, dst = _col("c", sqltypes.Numeric(12, 4)), _col("c", sqltypes.Numeric(10, 2))
        assert _codes(src, dst) == ["TYPE_NARROWING"]

    def test_lob_to_varchar(self) -> None:
        assert _codes(_col("c", sqltypes.Text()), _col("c", sqltypes.String(4000))) == ["TYPE_LOB_TO_VARCHAR"]

    def test_zone_loss(self) -> None:
        src, dst = _col("c", postgresql.TIMESTAMP(timezone=True)), _col("c", sqltypes.DateTime())
        assert _codes(src, dst) == ["TYPE_TZ_LOSS"]

    def test_oracle_zone_read_naive_into_zone_column(self) -> None:
        """Hotfix 9.2.1: Oracle entrega la fecha con zona sin ella; con ``"naive"`` el destino con zona la reinterpreta."""
        src = _col("c", oracle.TIMESTAMP(timezone=True))
        dst = _col("c", postgresql.TIMESTAMP(timezone=True))

        def codes(source: str, policy: str) -> list[str]:
            return [
                code
                for code, *_ in type_warnings(
                    src, dst, "postgresql", empty_string_policy="null", source_dialect=source, timezone_policy=policy
                )
            ]

        assert codes("oracle", "naive") == ["TYPE_TZ_LOSS"]
        assert codes("oracle", "utc") == []
        assert codes("postgresql", "naive") == []

    def test_oracle_empty_string_on_not_null(self) -> None:
        src, dst = _col("c", sqltypes.String(10)), _col("c", sqltypes.String(10), nullable=False)
        assert _codes(src, dst, target="oracle") == ["ORACLE_EMPTY_STRING"]
        assert _codes(src, dst, target="oracle", policy="space") == []

    def test_compatible_pair_has_no_warnings(self) -> None:
        assert _codes(_col("c", sqltypes.String(10)), _col("c", sqltypes.String(20))) == []


# ── keep_nan en la normalización de bulk ────────────────────────────────────────────────────────────────────────


def test_keep_nan_restores_nan_and_keeps_none() -> None:
    df = pd.DataFrame({"x": pd.Series([float("nan"), None, 1.5], dtype=object)})
    _, [default] = dataframe_to_sql_columns(df)
    _, [kept] = dataframe_to_sql_columns(df, keep_nan=True)

    assert default == [None, None, 1.5]
    assert math.isnan(kept[0]) and kept[1:] == [None, 1.5]


# ── DumpOrchestrator ────────────────────────────────────────────────────────────────────────────────────────────


def _config(tmp_path: Path, **kw: Any) -> DumpConfig:
    tmp_path.mkdir(parents=True, exist_ok=True)
    src = create_engine(f"sqlite:///{tmp_path / 'src.db'}")
    dst = create_engine(f"sqlite:///{tmp_path / 'dst.db'}")
    with src.begin() as conn:
        conn.execute(text("CREATE TABLE t (id INTEGER PRIMARY KEY, name VARCHAR(50))"))
        conn.execute(text("INSERT INTO t VALUES (1, 'corto')"))
    with dst.begin() as conn:
        conn.execute(text("CREATE TABLE t (id INTEGER PRIMARY KEY, name VARCHAR(10))"))
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    return DumpConfig(source_engine=src, target_engine=dst, tables=["t"], output_dir=out, **kw)


class TestOrchestrator:
    def test_plan_warns_about_narrowing(self, tmp_path: Path) -> None:
        plan = DumpOrchestrator(_config(tmp_path)).plan()
        assert [w.code for w in plan.warnings if w.code.startswith("TYPE_")] == ["TYPE_NARROWING"]

    def test_type_check_off_has_no_type_warnings(self, tmp_path: Path) -> None:
        plan = DumpOrchestrator(_config(tmp_path, type_check="off")).plan()
        assert not [w for w in plan.warnings if w.code.startswith("TYPE_")]

    def test_profile_data_drops_the_warning_when_the_data_fits(self, tmp_path: Path) -> None:
        plan = DumpOrchestrator(_config(tmp_path, profile_data=True)).plan()
        assert not [w for w in plan.warnings if w.code == "TYPE_NARROWING"]

    def test_type_warnings_do_not_change_the_fingerprint(self, tmp_path: Path) -> None:
        warn = DumpOrchestrator(_config(tmp_path / "a")).plan().fingerprint()
        off = DumpOrchestrator(_config(tmp_path / "b", type_check="off")).plan().fingerprint()
        assert warn == off

    def test_strict_fails_before_writing(self, tmp_path: Path) -> None:
        config = _config(tmp_path, type_check="strict")
        with pytest.raises(DumpError) as info:
            DumpOrchestrator(config).run()
        assert info.value.code == "DUMP_TYPE_CHECK_FAILED"
        with config.target_engine.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM t")).scalar() == 0

    def test_warn_still_dumps(self, tmp_path: Path) -> None:
        config = _config(tmp_path)
        DumpOrchestrator(config).run()
        with config.target_engine.connect() as conn:
            assert conn.execute(text("SELECT name FROM t")).scalar() == "corto"

    def test_select_list_uses_the_projection(self, tmp_path: Path) -> None:
        orchestrator = DumpOrchestrator(_config(tmp_path))
        orchestrator._read_plans = {"t": orchestrator_read_plan({"name": "UPPER(name)"})}
        assert orchestrator._select_list("t", ["id", "name"]) == "id, UPPER(name) AS name"


def orchestrator_read_plan(expressions: dict[str, str]) -> Any:
    from util_bbdd.dump.orchestrator import _ReadPlan

    return _ReadPlan(expressions=expressions)


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("type_check", "loose", "DUMP_TYPE_CHECK_INVALID"),
        ("timezone_policy", "local", "DUMP_TIMEZONE_POLICY_INVALID"),
        ("empty_string_policy", "blank", "DUMP_EMPTY_STRING_POLICY_INVALID"),
        ("nan_policy", "zero", "DUMP_NAN_POLICY_INVALID"),
        ("zero_date_policy", "min", "DUMP_ZERO_DATE_POLICY_INVALID"),
        ("unsupported_columns", "drop", "DUMP_UNSUPPORTED_COLUMNS_INVALID"),
    ],
)
def test_invalid_options_are_rejected(tmp_path: Path, field: str, value: str, code: str) -> None:
    with pytest.raises(InvalidArgumentError) as info:
        _config(tmp_path, **{field: value})
    assert info.value.code == code


# ── BFILE y XMLTYPE (L3.3d) ─────────────────────────────────────────────────────────────────────────────────────


class _FakeBfile:
    def __init__(self, data: bytes | None = None) -> None:
        self._data = data

    def getfilename(self) -> tuple[str, str]:
        return ("DIR", "a.txt")

    def read(self) -> bytes:
        if self._data is None:
            raise OSError("ORA-22285: non-existent directory or file")
        return self._data


def _bfile_policy(mode: str) -> Any:
    src = _col("f", oracle.BFILE())
    return build_chunk_policy(
        "t", "oracle", "postgresql", [(src, _col("f", sqltypes.Text()))],
        timezone_policy="naive", empty_string_policy="null", nan_policy="null", zero_date_policy="error",
        bfile_mode=mode,
    )  # fmt: skip


def test_bfile_path() -> None:
    assert _apply(_bfile_policy("path"), [_FakeBfile(), None], "f") == ["DIR/a.txt", None]


def test_bfile_content() -> None:
    assert _apply(_bfile_policy("content"), [_FakeBfile(b"abc")], "f") == [b"abc"]


def test_bfile_content_that_cannot_be_read() -> None:
    with pytest.raises(DumpError) as info:
        _apply(_bfile_policy("content"), [_FakeBfile()], "f")
    assert info.value.code == "DUMP_BFILE_READ_FAILED"


def test_bfile_skip_has_no_transform() -> None:
    assert _bfile_policy("skip").transforms == {}


def test_oracle_xmltype_is_serialized() -> None:
    column = _col("x", sqltypes.NullType())
    assert projection("oracle", '"X"', column, "XMLTYPE", "naive") == 'XMLSERIALIZE(CONTENT "X" AS CLOB)'
    assert not is_unsupported("oracle", column, "XMLTYPE")


def test_invalid_bfile_mode(tmp_path: Path) -> None:
    with pytest.raises(InvalidArgumentError) as info:
        _config(tmp_path, bfile_mode="url")
    assert info.value.code == "DUMP_BFILE_MODE_INVALID"
