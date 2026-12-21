"""Elección del tipo destino en la migración (util_bbdd_web G59, 6.0.0): ``type_overrides`` y ``type_choices``."""

from __future__ import annotations

import json
import re

from typing import Any

import pytest

from util_bbdd.migrate import MigrationPlan, MigrationPlanner, TypeChoice
from util_bbdd.migrate._compat.type_choices import normalize_type

from ._snapshot_source import col, fake_manager, fk, pk, table

_OVERFLOW = re.compile(r"(.+)\(>(\d+)\)")
ENGINES = ["oracle", "mariadb", "mysql", "sqlserver", "postgresql"]
PAIRS = [(s, t) for s in ENGINES for t in ENGINES if s != t]


def _type_col(engine: str, table_name: str, name: str, ordinal: int, source_type: str, **kw: Any) -> Any:
    """Columna con el tipo origen como lo da el catálogo de cada motor (minúsculas salvo Oracle)."""
    data_type = source_type if engine == "oracle" else source_type.lower()
    base = data_type.split("(")[0]
    return col(table_name, name, ordinal, data_type, base, **kw)


def _id_col(engine: str, table_name: str) -> Any:
    data_type = "NUMBER(10)" if engine == "oracle" else "int"
    base = "NUMBER" if engine == "oracle" else "int"
    extra = {"precision": 10, "scale": 0} if engine == "oracle" else {}
    return col(table_name, "ID", 1, data_type, base, nullable=False, **extra)


def _plan(source: str, target: str, *columns: tuple[str, str], **planner_kw: Any) -> MigrationPlan:
    """Plan de una tabla ``T`` con ``ID`` y las columnas ``(nombre, data_type origen)``.

    Una clave por desbordamiento (``NVARCHAR(>2000)``, 9.2.0) da una columna de ese tipo 1000 por encima del umbral.
    """
    objects: list[Any] = [table("T"), _id_col(source, "T"), pk("T", "ID")]
    for ordinal, (name, data_type) in enumerate(columns, 2):
        if (overflow := _OVERFLOW.fullmatch(data_type)) is not None:
            length = int(overflow[2]) + 1000
            objects.append(_type_col(source, "T", name, ordinal, overflow[1], length=length))
            continue
        objects.append(_type_col(source, "T", name, ordinal, data_type))
    planner = MigrationPlanner(source_engine=source, target_engine=target, view_strategy="passthrough", **planner_kw)
    return planner.plan(fake_manager(source, *objects), "S")


def _target_type(plan: MigrationPlan, column: str) -> str:
    return next(c.target_type for c in plan.tables[0].columns if c.original_name == column)


# ── type_choices ─────────────────────────────────────────────────────────────


def test_type_choices_mariadb_to_oracle() -> None:
    choices = MigrationPlanner.type_choices("mariadb", "oracle")

    assert [c.source_type for c in choices] == [
        "BIT(1)", "DATETIME", "ENUM", "JSON", "LONGTEXT", "MEDIUMTEXT", "TEXT", "TIME", "TIMESTAMP", "TINYINT(1)",
        "UUID",
    ]  # fmt: skip
    datetime = choices[1]
    assert isinstance(datetime, TypeChoice)
    assert (datetime.default, datetime.alternatives) == ("DATE", ("TIMESTAMP",))
    assert datetime.code == "TYPE_CHOICE_FRACTIONAL_SECONDS"
    assert datetime.reason


def test_mysql_shares_the_mariadb_choices_and_mysql_mariadb_has_none() -> None:
    assert MigrationPlanner.type_choices("mysql", "oracle") == MigrationPlanner.type_choices("mariadb", "oracle")
    # 9.1.0: RAW(16) → UUID solo existe en MariaDB 10.7+ (MySQL no tiene UUID).
    to_mariadb = [c for c in MigrationPlanner.type_choices("oracle", "mariadb") if c.source_type != "RAW(16)"]
    assert MigrationPlanner.type_choices("oracle", "mysql") == tuple(to_mariadb)
    assert MigrationPlanner.type_choices("mysql", "mariadb") == ()
    assert MigrationPlanner.type_choices("mariadb", "mysql") == ()


@pytest.mark.parametrize(("source", "target"), [("oracle", "oracle"), ("db2", "oracle"), ("oracle", "sqlite")])
def test_type_choices_rejects_unsupported_pairs(source: str, target: str) -> None:
    with pytest.raises(ValueError, match="no soportado"):
        MigrationPlanner.type_choices(source, target)


@pytest.mark.parametrize(("source", "target"), PAIRS)
def test_catalog_default_is_what_the_planner_emits_without_overrides(source: str, target: str) -> None:
    """El ``default`` de cada elección es el tipo que sale sin ``type_overrides`` (columna sin fracciones)."""
    choices = MigrationPlanner.type_choices(source, target)
    if not choices:
        pytest.skip("par sin elecciones")
    plan = _plan(source, target, *((f"C{i}", c.source_type) for i, c in enumerate(choices)))

    for i, choice in enumerate(choices):
        emitted = _target_type(plan, f"C{i}")
        assert normalize_type(emitted) == normalize_type(choice.default), (choice.source_type, emitted)


# ── Validación ───────────────────────────────────────────────────────────────


def test_overrides_are_normalized_and_accept_the_default() -> None:
    planner = MigrationPlanner("mariadb", "oracle", type_overrides={" datetime ": "timestamp", "TIME": "VARCHAR2(15)"})

    assert planner._type_overrides == {"DATETIME": "timestamp", "TIME": "VARCHAR2(15)"}


def test_override_of_a_type_without_choices_is_rejected() -> None:
    with pytest.raises(ValueError, match="'VARCHAR' no tiene alternativas de mariadb a oracle"):
        MigrationPlanner("mariadb", "oracle", type_overrides={"VARCHAR": "CLOB"})


def test_override_with_an_unknown_alternative_is_rejected() -> None:
    with pytest.raises(ValueError, match="Válidos: DATE, TIMESTAMP"):
        MigrationPlanner("mariadb", "oracle", type_overrides={"DATETIME": "VARCHAR2(30)"})


def test_override_on_a_pair_without_choices_is_rejected() -> None:
    with pytest.raises(ValueError, match=r"Tipos con alternativas: \(ninguno\)"):
        MigrationPlanner("mysql", "mariadb", type_overrides={"DATETIME": "DATETIME"})


# ── Versión mínima y motor destino (9.1.0) ──────────────────────────────────


def _choice(source: str, target: str, source_type: str, **kw: Any) -> TypeChoice | None:
    return next((c for c in MigrationPlanner.type_choices(source, target, **kw) if c.source_type == source_type), None)


def test_alternatives_carry_their_min_version() -> None:
    uuid = _choice("postgresql", "mariadb", "UUID")
    assert uuid is not None
    assert (uuid.default, uuid.alternatives, uuid.min_version) == ("CHAR(36)", ("UUID",), ("10.7",))
    jsonb = _choice("postgresql", "mysql", "JSONB")
    assert jsonb is not None and jsonb.min_version == ("5.7",)
    text = _choice("postgresql", "oracle", "TEXT")
    assert text is not None and text.min_version == (None, None)


def test_a_type_the_target_engine_does_not_have_is_not_offered() -> None:
    assert _choice("postgresql", "mysql", "UUID") is None
    assert _choice("sqlserver", "mysql", "UNIQUEIDENTIFIER") is None
    assert _choice("sqlserver", "mariadb", "UNIQUEIDENTIFIER") is not None


@pytest.mark.parametrize(("version", "offered"), [("19", False), ("21.3.0", False), ("23.4", True), ("23", True)])
def test_target_version_filters_the_alternatives(version: str, offered: bool) -> None:
    boolean = _choice("postgresql", "oracle", "BOOLEAN", target_version=version)
    # 9.1.0: CHAR(1) (con conversión) vale en cualquier versión; BOOLEAN solo desde 23ai.
    assert boolean is not None and ("BOOLEAN" in boolean.alternatives) is offered
    json_choice = _choice("postgresql", "oracle", "JSON", target_version=version)
    assert (json_choice is not None) is (version != "19")


def test_override_the_target_engine_does_not_have_is_rejected() -> None:
    with pytest.raises(ValueError, match="no existe en mysql") as info:
        MigrationPlanner("postgresql", "mysql", type_overrides={"UUID": "UUID"})
    assert info.value.code == "MIGRATE_TYPE_OVERRIDE_UNAVAILABLE"  # type: ignore[attr-defined]


def test_override_that_needs_a_newer_version_is_rejected() -> None:
    with pytest.raises(ValueError, match="exige mariadb 10.7 o posterior"):
        MigrationPlanner("postgresql", "mariadb", type_overrides={"UUID": "UUID"}, target_version="10.6.15-MariaDB")
    MigrationPlanner("postgresql", "mariadb", type_overrides={"UUID": "UUID"}, target_version="10.11")
    MigrationPlanner("postgresql", "mariadb", type_overrides={"UUID": "UUID"})  # sin versión no se comprueba


def test_the_default_is_accepted_even_when_no_alternative_is_available() -> None:
    planner = MigrationPlanner("postgresql", "mysql", type_overrides={"UUID": "CHAR(36)"})
    assert planner._type_overrides == {"UUID": "CHAR(36)"}


def test_invalid_target_version_is_rejected() -> None:
    with pytest.raises(ValueError, match="no es una versión"):
        MigrationPlanner("postgresql", "oracle", target_version="latest")


# ── DDL ──────────────────────────────────────────────────────────────────────


def test_datetime_with_fractions_defaults_to_timestamp_n() -> None:
    """D3: ``DATETIME(n)`` → ``TIMESTAMP(n)``; sin fracciones, ``DATE`` como antes."""
    plan = _plan("mariadb", "oracle", ("CON", "datetime(3)"), ("SIN", "datetime"))

    assert _target_type(plan, "CON") == "TIMESTAMP(3)"
    assert _target_type(plan, "SIN") == "DATE"


def test_sqlserver_datetime_defaults_to_timestamp_3() -> None:
    assert _target_type(_plan("sqlserver", "oracle", ("F", "datetime")), "F") == "TIMESTAMP(3)"


@pytest.mark.parametrize(
    ("source", "target", "data_type", "override", "expected"),
    [
        ("mariadb", "oracle", "datetime", "TIMESTAMP", "TIMESTAMP(0)"),
        ("mariadb", "oracle", "datetime(6)", "TIMESTAMP", "TIMESTAMP(6)"),
        ("mariadb", "oracle", "datetime(6)", "DATE", "DATE"),
        ("mysql", "oracle", "datetime(3)", "TIMESTAMP", "TIMESTAMP(3)"),
        ("mariadb", "oracle", "time(2)", "INTERVAL DAY TO SECOND", "INTERVAL DAY TO SECOND(2)"),
        ("mariadb", "oracle", "timestamp", "TIMESTAMP WITH LOCAL TIME ZONE", "TIMESTAMP(0) WITH LOCAL TIME ZONE"),
        ("sqlserver", "oracle", "datetime", "DATE", "DATE"),
        ("sqlserver", "oracle", "time(7)", "INTERVAL DAY TO SECOND", "INTERVAL DAY TO SECOND(7)"),
        ("oracle", "mariadb", "DATE", "DATE", "DATE"),
        ("oracle", "mysql", "DATE", "DATE", "DATE"),
        ("oracle", "postgresql", "DATE", "TIMESTAMP(0)", "TIMESTAMP(0)"),
        ("oracle", "sqlserver", "DATE", "DATETIME2(0)", "DATETIME2(0)"),
        ("mariadb", "postgresql", "timestamp(3)", "TIMESTAMP", "TIMESTAMP(3)"),
        ("mariadb", "sqlserver", "timestamp", "DATETIMEOFFSET", "DATETIMEOFFSET(0)"),
        ("mariadb", "sqlserver", "tinyint", "TINYINT", "TINYINT"),  # 9.1.0: SMALLINT por defecto
        ("sqlserver", "mariadb", "datetimeoffset(7)", "DATETIME", "DATETIME(6)"),  # acotado al máximo de MariaDB
        # 9.1.0 (L1.5, TY-13 nivel A)
        ("postgresql", "oracle", "text", "VARCHAR2(4000 CHAR)", "VARCHAR2(4000 CHAR)"),
        ("mariadb", "oracle", "longtext", "VARCHAR2(4000 CHAR)", "VARCHAR2(4000 CHAR)"),
        ("sqlserver", "oracle", "ntext", "VARCHAR2(4000 CHAR)", "VARCHAR2(4000 CHAR)"),
        ("oracle", "sqlserver", "CLOB", "VARCHAR(MAX)", "VARCHAR(MAX)"),
        ("postgresql", "sqlserver", "text", "VARCHAR(MAX)", "VARCHAR(MAX)"),
        ("mariadb", "sqlserver", "mediumtext", "VARCHAR(MAX)", "VARCHAR(MAX)"),
        ("postgresql", "mariadb", "uuid", "UUID", "UUID"),
        ("sqlserver", "mariadb", "uniqueidentifier", "UUID", "UUID"),
        ("postgresql", "mariadb", "jsonb", "JSON", "JSON"),
        ("postgresql", "sqlserver", "jsonb", "JSON", "JSON"),
        ("mariadb", "sqlserver", "json", "JSON", "JSON"),
        ("postgresql", "oracle", "boolean", "BOOLEAN", "BOOLEAN"),
        ("sqlserver", "oracle", "bit", "BOOLEAN", "BOOLEAN"),
    ],
)
def test_override_changes_the_ddl(source: str, target: str, data_type: str, override: str, expected: str) -> None:
    source_key = normalize_type(data_type)
    plan = _plan(source, target, ("F", data_type), type_overrides={source_key: override})

    column = next(c for c in plan.tables[0].columns if c.original_name == "F")
    assert column.target_type == expected
    assert column.ddl_comment is None
    assert [(w.code, w.severity) for w in column.warnings if w.category == "TYPE"] == [
        ("TYPE_OVERRIDDEN", "INFO"),
        ("TYPE_CHOICE_AVAILABLE", "INFO"),  # 9.1.0 (L3.6)
    ]
    assert any(expected in statement for statement in plan.emit_statements())
    assert plan.type_overrides == {source_key: override}


def test_fk_gets_the_same_overridden_type() -> None:
    objects = [
        table("PADRE"),
        col("PADRE", "F", 1, "datetime(3)", "datetime", nullable=False),
        pk("PADRE", "F"),
        table("HIJO"),
        col("HIJO", "ID", 1, "int", "int", nullable=False),
        col("HIJO", "PADRE_F", 2, "datetime(3)", "datetime"),
        pk("HIJO", "ID"),
        fk("HIJO", "FK_HIJO_PADRE", ("PADRE_F",), "PADRE", ("F",), ref_schema="S"),
    ]
    planner = MigrationPlanner("mariadb", "oracle", view_strategy="passthrough", type_overrides={"DATETIME": "DATE"})
    plan = planner.plan(fake_manager("mariadb", *objects), "S")

    types = {(t.name, c.original_name): c.target_type for t in plan.tables for c in t.columns}
    assert types[("PADRE", "F")] == types[("HIJO", "PADRE_F")] == "DATE"
    assert not [w for w in plan.warnings if w.code == "FK_TYPE_UNRESOLVED"]


def test_plan_round_trip_keeps_overrides_and_fractional_precision() -> None:
    plan = _plan("mariadb", "oracle", ("F", "datetime(3)"), type_overrides={"DATETIME": "TIMESTAMP"})

    data = json.loads(json.dumps(plan.to_dict()))
    restored = MigrationPlan.from_dict(data)

    assert data["type_overrides"] == {"DATETIME": "TIMESTAMP"}
    assert restored.type_overrides == plan.type_overrides
    assert restored.statements_sha256() == plan.statements_sha256()
    assert next(c for c in restored.tables[0].columns if c.original_name == "F").fractional_precision == 3


def test_plan_written_before_6_0_without_overrides_still_loads() -> None:
    data = _plan("mariadb", "oracle", ("F", "datetime")).to_dict()
    del data["type_overrides"]
    for column in data["tables"][0]["columns"]:
        del column["fractional_precision"]

    assert MigrationPlan.from_dict(data).type_overrides == {}


# ── Precisión fraccionaria en el IR (P3) ─────────────────────────────────────


@pytest.mark.parametrize(
    ("engine", "data_type", "base_type", "expected"),
    [
        ("mariadb", "datetime(3)", "datetime", 3),
        ("mariadb", "datetime", "datetime", 0),
        ("mysql", "timestamp(6)", "timestamp", 6),
        ("mariadb", "varchar(30)", "varchar", None),
        ("sqlserver", "datetime", "datetime", 3),
        ("sqlserver", "datetime2(4)", "datetime2", 4),
        ("sqlserver", "datetime2", "datetime2", 7),
        ("sqlserver", "timestamp", "timestamp", None),  # rowversion, no es de fecha
        ("postgresql", "timestamp(3) without time zone", "timestamp without time zone", 3),
        ("postgresql", "timestamp without time zone", "timestamp without time zone", 6),
        ("postgresql", "date", "date", 0),
        ("oracle", "TIMESTAMP(9)", "TIMESTAMP", 9),
        ("oracle", "TIMESTAMP(3) WITH TIME ZONE", "TIMESTAMP WITH TIME ZONE", 3),
        ("oracle", "DATE", "DATE", 0),
    ],
)
def test_extractors_read_the_fractional_precision(
    engine: str, data_type: str, base_type: str, expected: int | None
) -> None:
    from util_bbdd.migrate.extractors.mariadb import MariaDBSchemaExtractor
    from util_bbdd.migrate.extractors.mysql import MySQLSchemaExtractor
    from util_bbdd.migrate.extractors.oracle import OracleSchemaExtractor
    from util_bbdd.migrate.extractors.postgresql import PostgreSQLSchemaExtractor
    from util_bbdd.migrate.extractors.sqlserver import SQLServerSchemaExtractor

    extractor_cls: Any = {
        "mariadb": MariaDBSchemaExtractor,
        "mysql": MySQLSchemaExtractor,
        "sqlserver": SQLServerSchemaExtractor,
        "postgresql": PostgreSQLSchemaExtractor,
        "oracle": OracleSchemaExtractor,
    }[engine]
    manager = fake_manager(engine, table("T"), col("T", "F", 1, data_type, base_type))

    tables = extractor_cls(manager).extract("S")

    assert tables[0].columns[0].fractional_precision == expected
