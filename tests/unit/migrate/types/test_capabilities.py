"""``TypeCapabilities`` (R-1 de TY-11) coincide con las constantes de v1 de las que sale (D-2 de la sesión).

v1 no lee todavía ``type_capabilities`` (lo hará en R-3): si se cambia un límite en un lado y no en el otro, este test
falla y dice cuál.
"""

from __future__ import annotations

import re

import pytest

from util_bbdd.migrate._compat import identifier_rules
from util_bbdd.migrate._compat.type_choices import _MAX_FSP, normalize_type, parse_version
from util_bbdd.migrate._types import type_capabilities
from util_bbdd.migrate._types.capabilities import native_type_since
from util_bbdd.migrate._types.writers import (
    mariadb as mariadb_writer,
    oracle as oracle_writer,
    postgresql as postgresql_writer,
    sqlserver as sqlserver_writer,
)
from util_bbdd.migrate.planner import _NUMBER_FALLBACK_TYPES, _NUMERIC_FALLBACK_TYPES, MigrationPlanner
from util_bbdd.migrate.transformers import _mariadb_limits, _oracle_strings, _sqlserver_limits
from util_bbdd.migrate.transformers._base_transformer import _FRACTIONAL_TARGETS

pytestmark = pytest.mark.unit

ENGINES = ("oracle", "mariadb", "mysql", "postgresql", "sqlserver")


def _precision(type_text: str) -> int:
    match = re.search(r"\((\d+)", type_text)
    assert match is not None, type_text
    return int(match[1])


class TestOracle:
    @pytest.mark.parametrize(
        ("size", "text_max", "raw_max"),
        [
            (4000, _oracle_strings.ORACLE_VARCHAR2_MAX_BYTES, _oracle_strings.ORACLE_RAW_MAX_BYTES),
            (32767, _oracle_strings.ORACLE_EXTENDED_MAX_BYTES, _oracle_strings.ORACLE_EXTENDED_MAX_BYTES),
        ],
    )
    def test_string_limits(self, size: int, text_max: int, raw_max: int) -> None:
        caps = type_capabilities("oracle", max_string_size=size)
        national = _oracle_strings._NATIONAL_BYTES_PER_CHAR
        assert caps.max_string_size == size
        assert caps.varchar_max == text_max
        assert caps.nvarchar_max == text_max // national
        assert caps.varbinary_max == raw_max
        assert caps.char_max == _oracle_strings.ORACLE_CHAR_MAX
        assert caps.nchar_max == _oracle_strings.ORACLE_CHAR_MAX // national
        assert caps.bytes_per_char == _oracle_strings._MAX_BYTES_PER_CHAR

    def test_defaults_as_planner(self) -> None:
        caps = type_capabilities("oracle")
        assert (caps.max_string_size, caps.length_semantics) == (4000, "CHAR")
        assert type_capabilities("oracle", length_semantics="byte").length_semantics == "BYTE"


class TestMariaDBFamily:
    @pytest.mark.parametrize("engine", ["mariadb", "mysql"])
    @pytest.mark.parametrize("charset", [*_mariadb_limits._BYTES_PER_CHAR, "latin1", "ascii"])
    def test_text_by_charset(self, engine: str, charset: str) -> None:
        caps = type_capabilities(engine, charset=charset)
        assert caps.varchar_max == _mariadb_limits.varchar_max(charset)
        assert caps.bytes_per_char == _mariadb_limits._BYTES_PER_CHAR.get(charset, 1)

    @pytest.mark.parametrize("engine", ["mariadb", "mysql"])
    def test_fixed_limits(self, engine: str) -> None:
        caps = type_capabilities(engine)
        assert caps.charset == "utf8mb4"
        assert caps.char_max == _mariadb_limits.FIXED_MAX
        assert caps.bit_max == _mariadb_limits.BIT_MAX
        assert caps.varbinary_max == _mariadb_limits.VARBINARY_MAX
        assert caps.row_max_bytes == _mariadb_limits._ROW_BYTES + 3
        assert caps.family == "mariadb"


def test_sqlserver_limits() -> None:
    caps = type_capabilities("sqlserver")
    assert caps.varbinary_max == _sqlserver_limits.VARBINARY_MAX
    assert caps.nvarchar_max == _sqlserver_limits.NVARCHAR_MAX


@pytest.mark.parametrize("engine", ENGINES)
def test_fractions(engine: str) -> None:
    caps = type_capabilities(engine)
    assert caps.max_fsp == _MAX_FSP[caps.family] == _FRACTIONAL_TARGETS[caps.family][1]


@pytest.mark.parametrize(
    ("engine", "limit"),
    [
        ("oracle", identifier_rules.MAX_ORACLE_IDENTIFIER_LENGTH),
        ("mariadb", identifier_rules.MAX_MARIADB_IDENTIFIER_LENGTH),
        ("mysql", identifier_rules.MAX_MARIADB_IDENTIFIER_LENGTH),
        ("postgresql", identifier_rules.MAX_POSTGRESQL_IDENTIFIER_LENGTH),
        ("sqlserver", identifier_rules.MAX_SQLSERVER_IDENTIFIER_LENGTH),
    ],
)
def test_identifiers(engine: str, limit: int) -> None:
    caps = type_capabilities(engine)
    assert caps.identifier_max == limit
    assert caps.identifier_unit == ("BYTE" if isinstance(limit, identifier_rules.ByteLimit) else "CHAR")


@pytest.mark.parametrize(
    ("engine", "wider_sizes"),
    [
        ("oracle", {3, 8}),  # 1, 2 y 4 bytes ya caben en el NUMBER de su tipo base
        ("mariadb", None),
        ("mysql", None),
        ("postgresql", {2, 4, 8}),
        ("sqlserver", {2, 4, 8}),
    ],
)
def test_unsigned_integers(engine: str, wider_sizes: set[int] | None) -> None:
    # Los escritores de los destinos sin enteros sin signo llevan su tabla de tipos mayores por tamaño en bytes
    writers = {
        "mariadb": mariadb_writer,
        "mysql": mariadb_writer,
        "oracle": oracle_writer,
        "postgresql": postgresql_writer,
        "sqlserver": sqlserver_writer,
    }
    assert type_capabilities(engine).unsigned_integers == (engine in ("mariadb", "mysql"))
    assert type_capabilities(engine).unsigned_integers is not hasattr(writers[engine], "_UNSIGNED_WIDER")
    if wider_sizes is not None:
        assert set(writers[engine]._UNSIGNED_WIDER) == wider_sizes


def test_decimal_precision_as_fallbacks() -> None:
    assert type_capabilities("mariadb").decimal_max_precision == _precision(
        _NUMBER_FALLBACK_TYPES["mariadb"]["NUMERIC"]
    )
    assert type_capabilities("mysql").decimal_max_precision == _precision(_NUMBER_FALLBACK_TYPES["mysql"]["NUMERIC"])
    assert type_capabilities("sqlserver").decimal_max_precision == _precision(
        _NUMBER_FALLBACK_TYPES["sqlserver"]["NUMERIC"]
    )
    assert type_capabilities("oracle").decimal_max_precision == _precision(
        _NUMERIC_FALLBACK_TYPES["oracle"]["DECIMAL(38,10)"]
    )


def test_time_type_as_catalog() -> None:
    """El catálogo marca ``TYPE_CHOICE_NO_TIME_TYPE`` justo en los destinos sin tipo de hora."""
    without_time = {
        target
        for source in ENGINES
        for target in ENGINES
        if source != target
        for choice in MigrationPlanner.type_choices(source, target)
        if choice.code == "TYPE_CHOICE_NO_TIME_TYPE"
    }
    assert without_time == {e for e in ENGINES if not type_capabilities(e).has_time_type}


_FEATURE = {"JSON": "json", "BOOLEAN": "boolean", "UUID": "uuid"}


def _catalog_requires() -> dict[tuple[str, str], tuple[int, ...]]:
    """``(tipo nativo, motor)`` → versión mínima según los ``requires`` del catálogo de ``type_choices``."""
    found: dict[tuple[str, str], tuple[int, ...]] = {}
    for source in ENGINES:
        for target in ENGINES:
            if source == target:
                continue
            for choice in MigrationPlanner.type_choices(source, target):
                for alternative, requires in zip(choice.alternatives, choice._requires, strict=True):
                    feature = _FEATURE.get(normalize_type(alternative))
                    for engine, minimum in requires:
                        assert feature is not None, f"{alternative} exige versión y no es un tipo nativo conocido"
                        found[feature, engine] = parse_version(minimum)
    return found


def test_native_types_as_catalog_requires() -> None:
    catalog = _catalog_requires()
    assert catalog, "el catálogo ya no tiene versiones mínimas: revisa _catalog_requires"
    for (feature, engine), minimum in catalog.items():
        assert native_type_since(feature, engine) == minimum, (feature, engine)  # type: ignore[arg-type]
    # Lo que tiene versión mínima en capabilities viene del catálogo; () es «siempre» (no aparece en requires).
    for feature in _FEATURE.values():
        for engine in ENGINES:
            since = native_type_since(feature, engine)  # type: ignore[arg-type]
            if since:
                assert catalog.get((feature, engine)) == since, (feature, engine)


@pytest.mark.parametrize(
    ("engine", "version", "json", "boolean", "uuid"),
    [
        ("oracle", None, True, True, False),
        ("oracle", "19.3", False, False, False),
        ("oracle", "21", True, False, False),
        ("oracle", "23.4", True, True, False),
        ("mariadb", "10.6.12-MariaDB", True, False, False),
        ("mariadb", "10.7", True, False, True),
        ("mysql", "8.4", True, False, False),
        ("mysql", "5.6", False, False, False),
        ("sqlserver", "16", False, False, True),
        ("sqlserver", "17", True, False, True),
        ("postgresql", "9", True, True, True),
    ],
)
def test_native_types_by_version(engine: str, version: str | None, json: bool, boolean: bool, uuid: bool) -> None:
    caps = type_capabilities(engine, version=version)
    assert (caps.json, caps.boolean, caps.uuid) == (json, boolean, uuid)


@pytest.mark.parametrize(
    ("kwargs", "detail"),
    [
        ({"engine": "db2"}, "Motor no soportado"),
        ({"engine": "oracle", "version": "x"}, "no es una versión"),
        ({"engine": "oracle", "max_string_size": 8000}, "max_string_size 8000"),
        ({"engine": "oracle", "length_semantics": "WORD"}, "length_semantics 'WORD'"),
        ({"engine": "mariadb", "max_string_size": 4000}, "solo aplica a Oracle"),
        ({"engine": "sqlserver", "length_semantics": "CHAR"}, "solo aplica a Oracle"),
        ({"engine": "postgresql", "charset": "utf8"}, "solo aplica a MariaDB/MySQL"),
    ],
)
def test_invalid_arguments(kwargs: dict[str, object], detail: str) -> None:
    with pytest.raises(ValueError, match=detail):
        type_capabilities(**kwargs)  # type: ignore[arg-type]
