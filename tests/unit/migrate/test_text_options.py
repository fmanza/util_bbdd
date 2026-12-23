"""Charset y collation opcionales y los que tendrán las tablas en el destino (10.0.0, L9 y L10)."""

from __future__ import annotations

import json

from typing import Any

import pytest

from util_bbdd.exceptions import InvalidArgumentError
from util_bbdd.migrate import MigrationPlan, MigrationPlanner, PostgreSQLDDLEmitter, SQLServerDDLEmitter
from util_bbdd.migrate._text_settings import long_keys
from util_bbdd.migrate.charset import BYTES_PER_CHAR, charset_of_collation, validate_text_options

from ._snapshot_source import col, fake_manager, index, pk, table
from .test_missing_references import Target

APPLICABILITY = [
    ("latin1_swedish_ci", "latin1", "latin1_swedish_ci"),
    ("latin1_spanish_ci", "latin1", "latin1_spanish_ci"),
    ("utf8mb3_bin", "utf8mb3", "utf8mb3_bin"),
    ("utf8mb4_bin", "utf8mb4", "utf8mb4_bin"),
    ("uca1400_ai_ci", "utf8mb4", "utf8mb4_uca1400_ai_ci"),
    ("uca1400_ai_ci", None, None),
]


def _objects(name_type: str = "VARCHAR2(30)", length: int = 30) -> list[Any]:
    return [
        table("T"),
        col("T", "ID", 1, "NUMBER(9)", "NUMBER", nullable=False, precision=9, scale=0),
        col("T", "NOMBRE", 2, name_type, name_type.split("(")[0], length=length),
        pk("T", "ID"),
    ]


def _plan(target: str = "mariadb", objects: list[Any] | None = None, **options: Any) -> MigrationPlan:
    manager = fake_manager("oracle", *(objects or _objects()))
    return MigrationPlanner(source_engine="oracle", target_engine=target, **options).plan(manager, "S")


def _create(plan: MigrationPlan) -> str:
    return next(s for s in plan.emit_statements() if "CREATE TABLE" in s)


# ─── L9: opcionales ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("target", ["mariadb", "mysql"])
@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({"charset": None, "collation": None}, ") ENGINE=InnoDB"),
        ({"charset": "latin1", "collation": None}, ") ENGINE=InnoDB DEFAULT CHARSET=latin1"),
        ({"charset": None, "collation": "latin1_spanish_ci"}, ") ENGINE=InnoDB COLLATE=latin1_spanish_ci"),
        ({"charset": "utf8mb3", "collation": "utf8_bin"}, ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb3 COLLATE=utf8_bin"),
        (
            {"charset": "utf8mb4", "collation": "utf8mb4_polish_ci"},
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_polish_ci",
        ),
    ],
)
def test_only_what_is_chosen_is_written(target: str, options: dict[str, Any], expected: str) -> None:
    assert _create(_plan(target, **options)).splitlines()[-1].rstrip(";") == expected


def test_by_default_the_database_decides() -> None:
    assert _create(_plan()).endswith(") ENGINE=InnoDB")
    assert _create(_plan("mysql")).endswith(") ENGINE=InnoDB")


def test_the_sql_of_9_10_is_still_available() -> None:
    both = {"charset": "utf8mb4", "collation": "utf8mb4_uca1400_ai_ci"}
    assert _create(_plan(**both)).endswith(") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_uca1400_ai_ci")
    with pytest.raises(InvalidArgumentError):
        _plan("mysql", **both)


def test_uca1400_without_charset_only_in_mariadb() -> None:
    assert _create(_plan(charset=None, collation="uca1400_ai_ci")).endswith("COLLATE=uca1400_ai_ci")
    with pytest.raises(InvalidArgumentError) as raised:
        _plan("mysql", charset=None, collation="uca1400_ai_ci")
    assert raised.value.code == "MIGRATE_COLLATION_NOT_IN_MYSQL"


@pytest.mark.parametrize(
    ("charset", "collation", "code"),
    [
        ("latin1", "utf8mb4_bin", "MIGRATE_COLLATION_CHARSET_MISMATCH"),
        ("latin1", "uca1400_ai_ci", "MIGRATE_COLLATION_CHARSET_MISMATCH"),
        ("nada", None, "MIGRATE_CHARSET_UNSUPPORTED"),
        (None, "nada_ci", "MIGRATE_COLLATION_UNSUPPORTED"),
        (None, "utf8mb4_x; DROP TABLE t; _ci", "MIGRATE_COLLATION_UNSUPPORTED"),
        ("", None, "MIGRATE_CHARSET_UNSUPPORTED"),
    ],
)
def test_impossible_options(charset: str | None, collation: str | None, code: str) -> None:
    with pytest.raises(InvalidArgumentError) as raised:
        validate_text_options(charset, collation, mysql=False)
    assert raised.value.code == code


def test_sizes_use_the_known_charset_or_the_widest() -> None:
    long_text = _objects("VARCHAR2(20000)", 20000)
    assert "TEXT" in _create(_plan(objects=long_text, charset=None, collation=None))  # como utf8mb4
    assert "VARCHAR(20000)" in _create(_plan(objects=long_text, charset=None, collation="latin1_bin"))


def test_national_text_inherits_only_when_nothing_is_chosen() -> None:
    national = _objects("NVARCHAR2(30)")
    assert "CHARACTER SET" not in _create(_plan(objects=national, charset=None, collation=None))
    assert "CHARACTER SET utf8mb4" in _create(_plan(objects=national, charset=None, collation="latin1_bin"))


def test_postgresql_collation_goes_in_text_columns() -> None:
    sql = _create(_plan("postgresql", pg_collation='es"x'))
    assert sql.count('COLLATE "es""x"') == 1
    assert '"NOMBRE" VARCHAR(30) COLLATE' in sql
    assert "COLLATE" not in _create(_plan("postgresql"))


@pytest.mark.parametrize(
    ("column_type", "expected"),
    [("TEXT", True), ("CHAR(3)", True), ("CHARACTER VARYING(9)", True), ("TEXT[]", False), ("INTEGER", False),
     ("CITEXT", False), ("BYTEA", False), ("JSONB", False)],
)  # fmt: skip
def test_postgresql_types_with_collation(column_type: str, expected: bool) -> None:
    plan = _plan("postgresql", pg_collation="C")
    plan.tables[0].columns[1].target_type = column_type
    assert ('COLLATE "C"' in _create(plan)) is expected


@pytest.mark.parametrize("collation", ["x y", "a]b", "Modern_Spanish_CI_AS; DROP TABLE t", "1a"])
def test_sqlserver_collation_must_be_a_name(collation: str) -> None:
    for build in (
        lambda: SQLServerDDLEmitter(collation),
        lambda: MigrationPlanner(target_engine="sqlserver", sql_server_collation=collation),
    ):
        with pytest.raises(InvalidArgumentError) as raised:
            build()
        assert raised.value.code == "MIGRATE_TEXT_NAME_INVALID"


@pytest.mark.parametrize(
    ("target", "options"),
    [("mariadb", {"charset": None, "collation": None}), ("mysql", {"charset": "latin1", "collation": None}),
     ("postgresql", {"pg_collation": "C"})],
)  # fmt: skip
def test_a_saved_plan_keeps_the_choice(target: str, options: dict[str, Any]) -> None:
    plan = _plan(target, **options)
    loaded = MigrationPlan.from_dict(json.loads(json.dumps(plan.to_dict())))
    assert loaded.emit_statements() == plan.emit_statements()


def test_a_plan_without_postgresql_collation_is_saved_as_before() -> None:
    assert _plan("postgresql").to_dict()["emitter"] == {"pg_schema": None}
    assert PostgreSQLDDLEmitter("s")._pg_collation is None


def test_charset_of_collation() -> None:
    assert [charset_of_collation(c) for c in ("binary", "UTF8MB3_bin", "nada_ci")] == ["binary", "utf8mb3", None]


# ─── L10: lo que tendrán las tablas ──────────────────────────────────────────


def _check(plan: MigrationPlan, engine: str = "mariadb", base: str = "utf8mb4", **answers: Any) -> Any:
    target = Target(engine, answers={"APPLICABILITY": APPLICABILITY, "CONVERT": [("latin1_swedish_ci",)], **answers})
    target.charset = base
    return plan.check_target(target, validate_objects=True)


@pytest.mark.parametrize(
    ("options", "charset", "collation", "origins", "exists", "unicode"),
    [
        ({"charset": None, "collation": None}, "utf8mb4", "utf8mb4_bin", ("database", "database"), True, True),
        ({"charset": "latin1", "collation": None}, "latin1", "latin1_swedish_ci", ("plan", "server"), True, False),
        ({"charset": None, "collation": "latin1_spanish_ci"}, "latin1", "latin1_spanish_ci", ("plan", "plan"), True, False),
        ({"charset": None, "collation": "uca1400_ai_ci"}, "utf8mb4", "uca1400_ai_ci", ("database", "plan"), True, True),
        ({}, "utf8mb4", "utf8mb4_bin", ("database", "database"), True, True),
        ({"charset": "utf8mb4", "collation": "utf8mb4_uca1400_ai_ci"}, "utf8mb4", "utf8mb4_uca1400_ai_ci",
         ("plan", "plan"), True, True),
        ({"charset": "utf8", "collation": "utf8_bin"}, "utf8", "utf8_bin", ("plan", "plan"), True, False),
        ({"collation": "utf8mb4_polish_ci"}, "utf8mb4", "utf8mb4_polish_ci", ("plan", "plan"), False, True),
        ({"charset": "gbk", "collation": None}, "gbk", None, ("plan", "server"), False, False),
    ],
)  # fmt: skip
def test_text_settings(
    options: dict[str, Any], charset: str, collation: str | None, origins: tuple[str, str], exists: bool, unicode: bool
) -> None:
    check = _check(_plan(**options))
    text = check.text
    assert (text.charset, text.collation) == (charset, collation)
    assert (text.charset_origin, text.collation_origin) == origins
    assert (text.exists, text.unicode) == (exists, unicode)
    assert (text.database_charset, text.database_collation) == ("utf8mb4", "utf8mb4_bin")
    assert check.ok is exists  # que no sea Unicode solo se avisa


def test_a_database_that_is_not_unicode_is_told() -> None:
    check = _check(_plan(charset=None, collation=None), base="latin1")
    assert check.text.unicode is False
    assert check.ok


def test_without_validate_objects_nothing_is_read() -> None:
    target = Target("mariadb")
    check = _plan().check_target(target)
    assert (check.text, check.database, check.long_keys) == (None, None, ())
    assert target.asked == []


def test_the_database_is_named() -> None:
    assert _check(_plan(), **{"SELECT DATABASE()": [("ventas",)]}).database == "ventas"


# ─── L10: claves largas ──────────────────────────────────────────────────────


def _keys(target: str, charset: str, length: int, *, unique: bool, columns: int = 1) -> list[tuple[str, int, str]]:
    objects = _objects(f"VARCHAR2({length})", length)
    names = ("NOMBRE", "ID")[:columns]
    plan = _plan(target, [*objects, index("T", "IX", *names, unique=unique)])
    return [(key.key, key.size, key.effect) for key in long_keys(plan, charset)]


def test_long_keys_follow_the_engine() -> None:
    assert _keys("mysql", "utf8mb4", 768, unique=False) == []  # 3072 justos
    assert _keys("mysql", "utf8mb4", 769, unique=False) == [("IX", 3076, "rejected")]
    assert _keys("mysql", "utf8mb3", 769, unique=False) == []
    assert _keys("mysql", "utf8mb4", 768, unique=False, columns=2) == [("IX", 3076, "rejected")]
    assert _keys("mariadb", "utf8mb4", 769, unique=False) == [("IX", 3076, "truncated")]
    assert _keys("mariadb", "utf8mb4", 768, unique=False, columns=2) == [("IX", 3076, "rejected")]
    assert _keys("mariadb", "utf8mb4", 769, unique=True) == [("IX", 3076, "hash")]


def test_long_keys_only_apply_to_innodb() -> None:
    plan = _plan(objects=[*_objects("VARCHAR2(900)", 900), index("T", "IX", "NOMBRE")], engine="Aria")
    assert list(long_keys(plan, "utf8mb4")) == []
    assert list(long_keys(_plan("postgresql"), "utf8mb4")) == []


def test_every_charset_has_its_size() -> None:
    assert set(BYTES_PER_CHAR.values()) == {1, 2, 3, 4}
