"""Charset y collation de las tablas creadas, comparados con lo que anuncia ``check_target`` (9.11.0, L9 y L10).

Usa las variables y utilidades de ``test_migrate_target_failures_e2e.py``.
"""

from __future__ import annotations

import os

from typing import Any

import pytest

from util_bbdd.metadata.model import ColumnMeta, IndexMeta, Kind, PrimaryKeyMeta, TableMeta
from util_bbdd.migrate.charset import BYTES_PER_CHAR, validate_charset, validate_collation, validate_mysql_collation

from .test_migrate_target_failures_e2e import (
    DST,
    ENGINES,
    URL_ENV,
    build_plan,
    create_namespace,
    drop_namespace,
    manager_for,
    run_sql,
)

pytestmark = pytest.mark.integration

FAMILY = ("mysql", "mariadb")


def _need(engine: str) -> None:
    if not os.environ.get(URL_ENV[engine]):
        pytest.skip(f"{URL_ENV[engine]} no definida")


def _table(length: int = 30, *indexes: IndexMeta, key: tuple[str, ...] = ("ID",), source: str = "oracle") -> list[Any]:
    name = "ZZMIGD_TXT"
    integer = ("NUMBER(9)", "NUMBER") if source == "oracle" else ("int(11)", "int")
    string = (f"VARCHAR2({length})", "VARCHAR2") if source == "oracle" else (f"varchar({length})", "varchar")
    return [
        TableMeta(name),
        ColumnMeta(name, "ID", 1, *integer, nullable=False, precision=9, scale=0),
        ColumnMeta(name, "NAME", 2, *string, nullable=False, length=length),
        PrimaryKeyMeta(name, "PK_TXT", key),
        *indexes,
    ]


def _real(engine: str) -> tuple[str | None, str | None]:
    """``(charset, collation)`` de la columna de texto creada, según el servidor."""
    sql = {
        "postgresql": "SELECT pg_encoding_to_char(d.encoding), COALESCE(NULLIF(c.collname, 'default'), d.datcollate) "
        "FROM pg_attribute a JOIN pg_collation c ON c.oid = a.attcollation, pg_database d "
        f"WHERE a.attrelid = '\"{DST}\".\"ZZMIGD_TXT\"'::regclass AND a.attname = 'NAME' "
        "AND d.datname = current_database()",
        "sqlserver": "SELECT NULL, collation_name FROM sys.columns WHERE object_id = OBJECT_ID('ZZMIGD_TXT') "
        "AND name = 'NAME'",
        "oracle": "SELECT value, NULL FROM nls_database_parameters WHERE parameter = 'NLS_CHARACTERSET'",
    }.get(
        engine,
        "SELECT CHARACTER_SET_NAME, COLLATION_NAME FROM information_schema.COLUMNS "
        f"WHERE TABLE_SCHEMA = '{DST}' AND TABLE_NAME = 'ZZMIGD_TXT' AND COLUMN_NAME = 'NAME'",
    )
    ((charset, collation),) = run_sql(engine, DST, sql)
    return charset, collation


CASES: list[tuple[str, str, dict[str, Any]]] = [
    *[(engine, "", {"charset": None, "collation": None}) for engine in ENGINES],
    ("sqlserver", "COLLATE Modern_Spanish_CI_AS", {}),
    ("sqlserver", "", {"sql_server_collation": "Modern_Spanish_CI_AS"}),
    ("postgresql", "", {"pg_collation": "C"}),
    *[
        (engine, base, options)
        for engine in FAMILY
        for base in (
            "CHARACTER SET latin1 COLLATE latin1_spanish_ci",
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_spanish_ci",
        )
        for options in (
            {"charset": None, "collation": None},
            {"charset": "latin1", "collation": None},
            {"charset": "utf8mb4", "collation": None},
            {"charset": None, "collation": "utf8mb4_bin"},
            {"charset": "utf8", "collation": "utf8_bin"},
            {},
        )
    ],
    ("mariadb", "CHARACTER SET utf8mb4 COLLATE utf8mb4_bin", {"charset": None, "collation": "uca1400_as_cs"}),
]


@pytest.mark.parametrize(("engine", "base", "options"), CASES)
def test_the_tables_have_what_was_announced(engine: str, base: str, options: dict[str, Any]) -> None:
    _need(engine)
    create_namespace(engine, DST, base)
    manager = manager_for(engine)
    try:
        extra = {"pg_schema": DST} if engine == "postgresql" else {}
        plan = build_plan(engine, _table(source="mariadb" if engine == "oracle" else "oracle"), **options, **extra)
        check = plan.check_target(manager, validate_objects=True)
        assert check.ok, check
        assert plan.execute(manager).ok
        charset, collation = _real(engine)
        assert check.text is not None
        assert _alias(check.text.charset) == charset
        if check.text.collation == "uca1400_as_cs":
            assert collation == "utf8mb4_uca1400_as_cs"
        else:
            assert _alias(check.text.collation) == collation
        chosen = any(value is not None for value in options.values()) or (not options and engine in FAMILY)
        assert (check.text.collation_origin == "database") is not chosen
        if not chosen:
            database = manager.metadata_source.snapshot(check.schema, kinds=(Kind.DATABASE,)).database()
            assert engine == "oracle" or collation == database.collation
    finally:
        manager.close()
        drop_namespace(engine)


def _alias(name: str | None) -> str | None:
    return None if name is None else name.replace("utf8_", "utf8mb3_") if name != "utf8" else "utf8mb3"


@pytest.mark.parametrize(
    ("engine", "options"),
    [
        ("mysql", {"charset": None, "collation": "utf8mb4_nada_ci"}),
        ("mariadb", {"charset": None, "collation": "utf8mb4_nada_ci"}),
        ("mysql", {"charset": "armscii8", "collation": "armscii8_nada_ci"}),
        ("sqlserver", {"sql_server_collation": "Nada_CI_AS"}),
        ("postgresql", {"pg_collation": "nada"}),
    ],
)
def test_a_collation_that_the_server_does_not_have(engine: str, options: dict[str, Any]) -> None:
    _need(engine)
    create_namespace(engine)
    manager = manager_for(engine)
    try:
        extra = {"pg_schema": DST} if engine == "postgresql" else {}
        plan = build_plan(engine, _table(), **options, **extra)
        check = plan.check_target(manager, validate_objects=True)
        assert check.text is not None
        assert check.text.exists is False
        assert not check.ok
        assert plan.execute(manager, stop_on_error=False).failures  # y es verdad: no se puede crear
    finally:
        manager.close()
        drop_namespace(engine)


@pytest.mark.parametrize("engine", FAMILY)
@pytest.mark.parametrize(
    ("length", "columns", "unique", "primary"),
    [
        (768, ("NAME",), False, False),
        (769, ("NAME",), False, False),
        (769, ("NAME",), True, False),
        (768, ("NAME", "ID"), False, False),
        (768, ("NAME", "ID"), True, False),
        (769, ("NAME",), True, True),
        (768, ("NAME",), True, True),
    ],
)
def test_long_keys_match_the_server(
    engine: str, length: int, columns: tuple[str, ...], unique: bool, primary: bool
) -> None:
    _need(engine)
    create_namespace(engine)
    manager = manager_for(engine)
    try:
        indexes = () if primary else (IndexMeta("ZZMIGD_TXT", "ZZMIGD_IX", columns, unique=unique),)
        plan = build_plan(engine, _table(length, *indexes, key=columns if primary else ("ID",)))
        check = plan.check_target(manager, validate_objects=True)
        failures = plan.execute(manager, stop_on_error=False).failures
        effects = [key.effect for key in check.long_keys]
        assert (effects == ["rejected"]) is bool(failures), (check.long_keys, failures)
        assert check.ok is not bool(failures)
        if effects and not failures:
            shown = run_sql(engine, DST, "SHOW INDEX FROM ZZMIGD_TXT WHERE Key_name = 'ZZMIGD_IX'")[0]
            assert (shown[10] == "HASH") is (effects == ["hash"])
            assert (shown[7] is not None) is (effects == ["truncated"])
    finally:
        manager.close()
        drop_namespace(engine)


@pytest.mark.parametrize("engine", FAMILY)
def test_every_name_of_the_server_is_accepted(engine: str) -> None:
    _need(engine)
    validate = validate_mysql_collation if engine == "mysql" else validate_collation
    for charset, size in run_sql(
        engine, None, "SELECT CHARACTER_SET_NAME, MAXLEN FROM information_schema.CHARACTER_SETS"
    ):
        assert BYTES_PER_CHAR[validate_charset(charset)] == size
    names = run_sql(engine, None, "SELECT * FROM information_schema.COLLATION_CHARACTER_SET_APPLICABILITY")
    assert len(names) > 200
    for row in names:
        for name in {row[0], row[2] if len(row) > 2 else None} - {None}:
            assert validate(name) == name.lower()
