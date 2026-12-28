"""Tablas que el destino rechazaba, o que cambiaban, sin que el plan avisara (11.2.0)."""

from __future__ import annotations

import random
import re

from dataclasses import replace
from typing import Any

import pytest

from util_bbdd.metadata.model import CheckMeta, IndexMeta, UniqueMeta
from util_bbdd.migrate import MigrationPlan, MigrationPlanner
from util_bbdd.migrate._warning_texts import translate

from ._snapshot_source import col, fake_manager, fk, pk, table

pytestmark = pytest.mark.unit


def _plan(source: str, target: str, *objects: Any, **options: Any) -> MigrationPlan:
    return MigrationPlanner(source_engine=source, target_engine=target, **options).plan(
        fake_manager(source, *objects), "s"
    )


def _columns(plan: MigrationPlan) -> dict[str, Any]:
    return {c.original_name.lower(): c for t in plan.tables for c in t.columns}


def _codes(plan: MigrationPlan, code: str) -> list[Any]:
    found = [w for w in plan.warnings if w.code == code]
    for warning in found:
        assert translate(warning.message, "en") != warning.message
    return found


# ── dos autoincrementales ───────────────────────────────────────────────────────


def _identities(*key: str) -> list[Any]:
    columns = [col("t", name, i, "integer", nullable=False, identity="always") for i, name in enumerate("abc", 1)]
    return [table("t"), *columns, *([pk("t", *key)] if key else [])]


@pytest.mark.parametrize(("key", "kept"), [(("b",), "b"), ((), "a")])
@pytest.mark.parametrize(
    ("target", "options", "clause"),
    [
        ("mysql", {}, "AUTO_INCREMENT"),
        ("mariadb", {}, "AUTO_INCREMENT"),
        ("sqlserver", {}, "IDENTITY("),
        ("oracle", {"oracle_identity_mode": "identity_by_default_on_null"}, "AS IDENTITY"),
    ],
)
def test_only_one_auto_increment_is_kept(
    target: str, options: dict[str, Any], clause: str, key: tuple[str, ...], kept: str
) -> None:
    plan = _plan("postgresql", target, *_identities(*key), **options)
    assert plan.emit_ddl().count(clause) == 1
    assert [name for name, column in _columns(plan).items() if column.auto_increment] == [kept]
    (warning,) = _codes(plan, "AUTO_INCREMENT_LOST")
    assert (warning.severity, warning.proposals) == ("WARNING", tuple(name for name in "abc" if name != kept))


def test_one_auto_increment_has_no_warning() -> None:
    objects = [table("t"), col("t", "a", 1, "integer", nullable=False, identity="always"), pk("t", "a")]
    assert not _codes(_plan("postgresql", "mysql", *objects), "AUTO_INCREMENT_LOST")


def test_oracle_sequences_keep_their_own_warning() -> None:
    plan = _plan("postgresql", "oracle", *_identities("b"))
    plan.emit_ddl()  # el emitter de Oracle avisa al generar el DDL
    assert not _codes(plan, "AUTO_INCREMENT_LOST")
    assert len([w for w in plan.warnings if w.code == "AUTO_INCREMENT_NO_SEQUENCE"]) == 2


# ── fecha y hora actuales en MySQL ──────────────────────────────────────────────


@pytest.mark.parametrize(
    ("data_type", "default", "expected"),
    [
        ("time without time zone", "now()", "(CURRENT_TIME(6))"),
        ("time(3) without time zone", "CURRENT_TIME(3)", "(CURRENT_TIME(3))"),
        ("character varying(40)", "now()", "(CURRENT_TIMESTAMP)"),
        ("date", "now()", "(CURRENT_DATE)"),
        ("timestamp without time zone", "now()", "CURRENT_TIMESTAMP(6)"),
    ],
)
def test_current_time_as_a_mysql_default(data_type: str, default: str, expected: str) -> None:
    base = data_type.replace("(3)", "").replace("(40)", "")
    column = col("t", "c", 1, data_type, base, default=default, length=40 if "(40)" in data_type else None)
    ddl = _plan("postgresql", "mysql", table("t"), column).emit_ddl()
    match = re.search(r"DEFAULT (.+?),?$", ddl, re.MULTILINE)
    assert match is not None and match[1] == expected


# ── restricciones desactivadas ──────────────────────────────────────────────────


@pytest.mark.parametrize("state", [{"disabled": True}, {"validated": False}, {}])
@pytest.mark.parametrize(("source", "target"), [("sqlserver", "postgresql"), ("oracle", "mysql")])
def test_disabled_constraints_are_created_with_a_warning(source: str, target: str, state: dict[str, bool]) -> None:
    number = "int" if source == "sqlserver" else "NUMBER"
    plan = _plan(
        source,
        target,
        *(table("p"), col("p", "id", 1, number, nullable=False), pk("p", "id")),
        *(table("h"), col("h", "p_id", 1, number)),
        replace(fk("h", "fk_h", ("p_id",), "p", ("id",)), **state),
        CheckMeta("h", "ck_h", "p_id > 0", **state),
        CheckMeta("h", "ck_rara", "f_propia(p_id) > 0", **state),  # no se traduce: ya avisa CHECK_SKIPPED
    )
    ddl = plan.emit_ddl().lower()
    assert "fk_h" in ddl and "ck_h" in ddl
    warnings = _codes(plan, "CONSTRAINT_DISABLED_IN_SOURCE")
    assert [(w.table, w.proposals) for w in warnings] == ([("h", ("CHECK ck_h", "FK fk_h"))] if state else [])


@pytest.mark.parametrize("state", [{"disabled": True}, {"validated": False}, {}])
def test_a_disabled_primary_key_is_created_with_a_warning(state: dict[str, bool]) -> None:
    key = replace(pk("t", "id"), **state)
    plan = _plan("oracle", "postgresql", table("t"), col("t", "id", 1, "NUMBER(5)", nullable=False), key)
    assert "PRIMARY KEY" in plan.emit_ddl()
    warnings = _codes(plan, "CONSTRAINT_DISABLED_IN_SOURCE")
    assert [w.proposals for w in warnings] == ([("PRIMARY KEY",)] if state else [])


@pytest.mark.parametrize("ending", ["", " NOT VALID", " NOT ENFORCED"])
def test_a_postgresql_check_that_is_not_validated_is_translated(ending: str) -> None:
    check = CheckMeta("t", "ck", f"CHECK ((a > 0)){ending}", validated=not ending)
    plan = _plan("postgresql", "mysql", table("t"), col("t", "a", 1, "integer"), check)
    assert "CHECK (`a` > 0)" in plan.emit_ddl()
    assert not _codes(plan, "CHECK_SKIPPED")
    assert len(_codes(plan, "CONSTRAINT_DISABLED_IN_SOURCE")) == bool(ending)


# ── fecha y hora actuales en una columna de texto de Oracle ─────────────────────


@pytest.mark.parametrize(
    ("data_type", "default", "expected"),
    [
        ("varchar(40)", "current_timestamp()", "TO_CHAR(SYSDATE, 'YYYY-MM-DD HH24:MI:SS')"),
        ("varchar(40)", "current_timestamp(3)", "TO_CHAR(SYSTIMESTAMP, 'YYYY-MM-DD HH24:MI:SS.FF3')"),
        ("varchar(40)", "curdate()", "TO_CHAR(SYSDATE, 'YYYY-MM-DD')"),
        ("longtext", "current_timestamp()", "TO_CHAR(SYSDATE, 'YYYY-MM-DD HH24:MI:SS')"),
        ("datetime", "current_timestamp()", "SYSDATE"),
        ("varchar(40)", "'SYSDATE'", "'SYSDATE'"),
    ],
)
def test_the_current_moment_does_not_depend_on_the_oracle_session(data_type: str, default: str, expected: str) -> None:
    column = replace(col("t", "a", 1, data_type), default=default)
    assert f"DEFAULT {expected}" in _plan("mariadb", "oracle", table("t"), column).emit_ddl()


# ── UNIQUE de Oracle sobre un índice no único ───────────────────────────────────


@pytest.mark.parametrize("target", ["postgresql", "mysql", "mariadb", "sqlserver"])
@pytest.mark.parametrize(
    ("index", "unique", "expected"),
    [
        (("A",), {}, ["UQ_T"]),  # DEFERRABLE
        (("A",), {"validated": False}, ["UQ_T"]),
        (("A",), {"disabled": True, "validated": False}, []),  # tampoco se comprueba en el origen
        (("A", "B"), {}, ["UQ_T_UQ"]),  # aprovecha un índice con más columnas
        (None, {}, ["UQ_T"]),
    ],
)
def test_an_oracle_unique_on_a_plain_index_stays_unique(
    target: str, index: tuple[str, ...] | None, unique: dict[str, bool], expected: list[str]
) -> None:
    objects = [table("T"), *(col("T", name, i, "NUMBER(5)", "NUMBER") for i, name in enumerate("AB", 1))]
    if index:
        objects.append(IndexMeta("T", "UQ_T", index, unique=False))
    plan = _plan("oracle", target, *objects, UniqueMeta("T", "UQ_T", ("A",), **unique))
    found = [i for i in plan.tables[0].indexes if i.unique]
    assert [(i.original_name, i.columns) for i in found] == [(name, ["A"]) for name in expected]
    assert len(re.findall(r"\bUNIQUE\b", plan.emit_ddl())) == len(expected)
    warned = [w.proposals for w in _codes(plan, "CONSTRAINT_DISABLED_IN_SOURCE")]
    assert warned == ([("UNIQUE UQ_T",)] if unique == {"validated": False} else [])


# ── nombre de CHECK en Oracle ───────────────────────────────────────────────────


def test_long_check_names_fit_in_oracle() -> None:
    names = [f"ck_{'x' * 50}_{i}" for i in range(2)]
    checks = [CheckMeta("t", name, "a > 0") for name in names]
    objects = [table("t"), col("t", "a", 1, "integer"), *checks]
    plan = _plan("postgresql", "oracle", *objects)
    created = [str(check.target_name) for check in plan.tables[0].checks]
    assert len(set(created)) == 2 and all(len(name.encode()) <= 30 for name in created)
    assert [w.target_type for w in plan.warnings if w.category == "IDENTIFIER"] == created
    assert [check.target_name for check in _plan("postgresql", "sqlserver", *objects).tables[0].checks] == names


# ── cascadas repetidas en SQL Server ────────────────────────────────────────────


def _graph(*edges: tuple[str, str, str, str], tables: str = "abcd") -> list[Any]:
    objects: list[Any] = []
    for name in tables:
        objects += [table(name), col(name, "id", 1, "integer", nullable=False), pk(name, "id")]
    for i, (child, parent, on_delete, on_update) in enumerate(edges):
        objects.append(col(child, f"r{i}", i + 2, "integer"))
        objects.append(fk(child, f"fk{i}", (f"r{i}",), parent, ("id",), on_delete=on_delete, on_update=on_update))
    return objects


NO = "NO ACTION"


@pytest.mark.parametrize(
    ("edges", "dropped"),
    [
        # dos caminos de a hasta d
        ([("b", "a", "CASCADE", NO), ("d", "b", "CASCADE", NO), ("d", "a", "CASCADE", NO)], ["fk2"]),
        ([("b", "a", "CASCADE", NO), ("d", "b", "SET NULL", NO), ("d", "a", "SET NULL", NO)], ["fk2"]),
        # dos FK a la misma tabla, y una tabla que se referencia a sí misma
        ([("b", "a", "CASCADE", NO), ("b", "a", "SET NULL", NO)], ["fk1"]),
        ([("a", "a", "CASCADE", NO)], ["fk0"]),
        # admitidas: sin cascada, una sola cadena, o SET NULL que no sigue
        ([("b", "a", "CASCADE", NO), ("d", "b", NO, NO), ("d", "a", "CASCADE", NO)], []),
        ([("b", "a", "CASCADE", NO), ("d", "b", "CASCADE", NO)], []),
        ([("b", "a", "SET NULL", NO), ("d", "b", "CASCADE", NO), ("d", "a", "CASCADE", NO)], []),
    ],
)  # fmt: skip
def test_repeated_cascades_are_dropped_in_sqlserver(edges: list[Any], dropped: list[str]) -> None:
    plan = _plan("postgresql", "sqlserver", *_graph(*edges))
    warnings = _codes(plan, "FK_ON_DELETE_IGNORED")
    assert [w.message.split("'")[1] for w in warnings] == dropped
    ignored = {fk.original_name for t in plan.tables for fk in t.foreign_keys if fk.on_delete == NO}
    assert ignored == {*dropped, *(f"fk{i}" for i, edge in enumerate(edges) if edge[2] == NO)}
    assert not _codes(_plan("postgresql", "mysql", *_graph(*edges)), "FK_ON_DELETE_IGNORED")


def test_the_warning_names_the_tables() -> None:
    edges = [("b", "a", "CASCADE", NO), ("d", "b", "CASCADE", NO), ("d", "a", "CASCADE", NO)]
    (warning,) = _codes(_plan("postgresql", "sqlserver", *_graph(*edges)), "FK_ON_DELETE_IGNORED")
    assert (warning.table, warning.severity) == ("d", "WARNING")
    assert warning.message.startswith("FK 'fk2' de 'd' a 'a': ")
    assert "empieza en 'a'" in warning.message and "a 'd' (error 1785)" in warning.message


def test_on_update_is_checked_on_its_own() -> None:
    edges = [("b", "a", "CASCADE", "CASCADE"), ("b", "a", NO, "CASCADE")]
    plan = _plan("postgresql", "sqlserver", *_graph(*edges))
    assert [w.message.split("'")[1] for w in _codes(plan, "FK_ON_UPDATE_IGNORED")] == ["fk1"]
    assert not _codes(plan, "FK_ON_DELETE_IGNORED")
    keys = {fk.original_name: fk for t in plan.tables for fk in t.foreign_keys}
    assert (keys["fk0"].on_delete, keys["fk0"].on_update, keys["fk1"].on_update) == ("CASCADE", "CASCADE", NO)


def test_many_cascades_are_planned_quickly() -> None:
    """200 tablas con 400 FK en cascada: quedan sin tablas repetidas."""
    rng = random.Random(7)
    names = [f"t{i:03}" for i in range(200)]
    objects: list[Any] = []
    for name in names:
        objects += [table(name), col(name, "id", 1, "integer", nullable=False), pk(name, "id")]
    for i in range(400):
        child, parent = rng.sample(names, 2)
        objects += [
            col(child, f"r{i}", i + 2, "integer"),
            fk(child, f"fk{i}", (f"r{i}",), parent, ("id",), on_delete="CASCADE"),
        ]
    plan = _plan("postgresql", "sqlserver", *objects)
    parents: dict[str, list[str]] = {}
    for item in plan.tables:
        for key in item.foreign_keys:
            if key.on_delete == "CASCADE":
                parents.setdefault(item.name, []).append(key.ref_table)
    for start in parents:
        seen: set[str] = set()
        pending = [start]
        while pending:
            name = pending.pop()
            assert name not in seen, f"dos cascadas hasta {start} pasan por {name}"
            seen.add(name)
            pending.extend(parents.get(name, ()))


# ── valores largos de ENUM y SET, y TIME con fracciones ─────────────────────────


@pytest.mark.parametrize("source", ["mysql", "mariadb"])
@pytest.mark.parametrize(
    ("target", "text", "lob"),
    [("oracle", "VARCHAR2({} CHAR)", "CLOB"), ("sqlserver", "NVARCHAR({})", "NVARCHAR(MAX)")],
)
@pytest.mark.parametrize(
    ("kind", "values", "length"),
    [
        ("enum", ["a", "b"], 255),
        ("enum", ["a", "b" * 300], 300),
        ("set", ["a" * 60] * 6, 365),  # con sus cinco comas
        ("set", ["a" * 60] * 4, 255),
        ("set", ["a" * 200] * 30, None),
    ],
)
def test_enum_and_set_fit_their_longest_value(
    source: str, target: str, text: str, lob: str, kind: str, values: list[str], length: int | None
) -> None:
    data_type = f"{kind}({','.join(repr(v) for v in values)})"
    plan = _plan(source, target, table("t"), col("t", "c", 1, data_type, kind))
    column = _columns(plan)["c"]
    assert column.target_type == (lob if length is None else text.format(length))
    if length not in (None, 255):
        notes = [w.message for w in plan.warnings if w.code is None and w.column == "c"]
        assert any(f"({length})" in note for note in notes) and not any("(255)" in note for note in notes)
        assert all(translate(note, "en") != note for note in notes)


@pytest.mark.parametrize(
    ("source", "data_type", "options", "warned"),
    [
        ("mysql", "time(6)", {}, True),
        ("mariadb", "time(1)", {}, True),
        ("mysql", "time", {}, False),  # -838:59:59 cabe
        ("mysql", "time(6)", {"column_overrides": {"t.c": "INTERVAL DAY TO SECOND"}}, False),
        ("postgresql", "time without time zone", {}, False),
    ],
)
def test_time_that_does_not_fit_in_the_oracle_text(
    source: str, data_type: str, options: dict[str, Any], warned: bool
) -> None:
    plan = _plan(source, "oracle", table("t"), col("t", "c", 1, data_type), **options)
    assert [w.proposals for w in _codes(plan, "TIME_RANGE_REDUCED")] == ([("c",)] if warned else [])
