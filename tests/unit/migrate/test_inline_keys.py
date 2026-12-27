"""Claves que una FK o ``AUTO_INCREMENT`` necesitan dentro del ``CREATE TABLE`` (sesión 2026-12-25)."""

from __future__ import annotations

import json

from typing import Any

import pytest

from util_bbdd.exceptions import MigrationPlanValidationError
from util_bbdd.migrate.emitters.mariadb import MariaDBDDLEmitter
from util_bbdd.migrate.emitters.mysql import MySQLDDLEmitter
from util_bbdd.migrate.emitters.oracle import OracleDDLEmitter
from util_bbdd.migrate.emitters.postgresql import PostgreSQLDDLEmitter
from util_bbdd.migrate.emitters.sqlserver import SQLServerDDLEmitter
from util_bbdd.migrate.ir.models import (
    CanonicalCheck,
    CanonicalColumn,
    CanonicalFK,
    CanonicalIndex,
    CanonicalTable,
    MigrationPlan,
)
from util_bbdd.migrate.transformers._fk_types import check_fk_targets

pytestmark = pytest.mark.unit

EMITTERS = [MySQLDDLEmitter, MariaDBDDLEmitter, PostgreSQLDDLEmitter, SQLServerDDLEmitter, OracleDDLEmitter]


def _table(name: str, columns: str, pk: str = "id", **kwargs: Any) -> CanonicalTable:
    auto = kwargs.pop("auto", None)
    return CanonicalTable(
        name=name,
        original_name=name,
        schema="s",
        columns=[
            CanonicalColumn(
                name=column,
                original_name=column,
                source_type="INT",
                target_type="INTEGER",
                nullable=False,
                default=None,
                comment="",
                ordinal=number,
                auto_increment=column == auto,
            )
            for number, column in enumerate(columns.split(), start=1)
        ],
        primary_key=pk.split(),
        indexes=kwargs.pop("indexes", []),
        foreign_keys=kwargs.pop("fks", []),
        comment="",
        warnings=[],
        **kwargs,
    )


def _index(name: str, columns: str, unique: bool = True, **kwargs: Any) -> CanonicalIndex:
    return CanonicalIndex(name=name, original_name=name, columns=columns.split(), unique=unique, **kwargs)


def _fk(name: str, columns: str, table: str, ref: str, **kwargs: Any) -> CanonicalFK:
    return CanonicalFK(name, name, columns.split(), table, ref.split(), "NO ACTION", "NO ACTION", **kwargs)


def _new(emitter: Any) -> Any:
    return emitter(charset=None, collation=None) if issubclass(emitter, MariaDBDDLEmitter) else emitter()


def _plain(statements: list[str]) -> list[str]:
    """Sentencias sin comillas, en minúsculas y en una línea."""
    result = []
    for statement in statements:
        for quote in '`"[]':
            statement = statement.replace(quote, "")
        result.append(" ".join(statement.lower().split()))
    return result


def _emit(emitter: Any, *tables: CanonicalTable) -> tuple[dict[str, str], list[str]]:
    """``CREATE TABLE`` por tabla y sentencias de índices."""
    statements = _plain(_new(emitter).emit_statements(list(tables)))
    creates = {s.split()[2]: s for s in statements if s.startswith("create table")}
    return creates, [s for s in statements if s.startswith(("create index", "create unique index"))]


@pytest.mark.parametrize("emitter", EMITTERS)
def test_unique_key_used_by_a_fk_goes_inside_its_table(emitter: Any) -> None:
    parent = _table("p", "id cod otra", indexes=[_index("uq_cod", "cod"), _index("uq_otra", "otra")])
    creates, indexes = _emit(emitter, _table("h", "id cod", fks=[_fk("fk_h", "cod", "p", "cod")]), parent)
    assert "constraint uq_cod unique (cod)" in creates["p"]
    assert [i for i in indexes if "uq_cod" in i] == []
    assert len([i for i in indexes if "uq_otra" in i]) == 1  # la que no usa ninguna FK sigue como índice


@pytest.mark.parametrize("emitter", EMITTERS)
def test_self_reference_defines_the_key_before_the_fk(emitter: Any) -> None:
    table = _table("p", "id cod sup", indexes=[_index("uq_cod", "cod")], fks=[_fk("fk_p", "sup", "p", "cod")])
    create = _emit(emitter, table)[0]["p"]
    assert create.index("unique (cod)") < create.index("foreign key (sup)")


@pytest.mark.parametrize("emitter", EMITTERS)
def test_circular_fks_find_both_keys(emitter: Any) -> None:
    a = _table("a", "id cod x", indexes=[_index("uq_a", "cod")], fks=[_fk("fa", "x", "b", "cod")])
    b = _table("b", "id cod x", indexes=[_index("uq_b", "cod")], fks=[_fk("fb", "x", "a", "cod")])
    creates, indexes = _emit(emitter, a, b)
    assert "unique (cod)" in creates["a"] and "unique (cod)" in creates["b"]
    assert indexes == []


def test_saved_plan_round_trips_and_an_older_one_is_rejected() -> None:
    """Con una versión anterior la clave era un índice aparte: la huella no coincide y hay que volver a planificar."""
    tables = [
        _table("p", "id cod", indexes=[_index("uq_cod", "cod")]),
        _table("h", "id cod", fks=[_fk("fk_h", "cod", "p", "cod")]),
    ]
    plan = MigrationPlan(tables, [], "s", "mysql", "postgresql", emitter=PostgreSQLDDLEmitter())
    data = json.loads(json.dumps(plan.to_dict()))
    assert MigrationPlan.from_dict(data).emit_statements() == plan.emit_statements()
    data["statements_sha256"] = "0" * 64
    with pytest.raises(MigrationPlanValidationError, match="Vuelve a planificar"):
        MigrationPlan.from_dict(data)


@pytest.mark.parametrize("emitter", EMITTERS)
def test_fk_to_the_primary_key_or_outside_the_plan_adds_nothing(emitter: Any) -> None:
    parent = _table("p", "id cod", indexes=[_index("uq_cod", "cod")])
    child = _table("h", "id p x", fks=[_fk("f1", "p", "p", "id"), _fk("f2", "x", "p", "cod", is_external=True)])
    creates, indexes = _emit(emitter, parent, child)
    assert "unique" not in creates["p"]
    assert len(indexes) == 1


@pytest.mark.parametrize(
    ("emitter", "expected"),
    [
        (MySQLDDLEmitter, "foreign key (x, y) references p (a, b)"),
        (MariaDBDDLEmitter, "foreign key (x, y) references p (a, b)"),
        (SQLServerDDLEmitter, "foreign key (x, y) references p (a, b)"),
        (PostgreSQLDDLEmitter, "foreign key (y, x) references p (b, a)"),
        (OracleDDLEmitter, "foreign key (y, x) references p (b, a)"),
    ],
)
@pytest.mark.parametrize("pk", ["id", "a b"])
def test_composite_fk_follows_the_key_order_where_the_target_needs_it(emitter: Any, expected: str, pk: str) -> None:
    parent = _table("p", "id a b", pk=pk, indexes=[_index("uq_ab", "a b")] if pk == "id" else [])
    fk = _fk("fk_h", "y x", "p", "b a")
    creates, _ = _emit(emitter, parent, _table("h", "id x y", fks=[fk]))
    assert expected in creates["h"]
    assert (fk.columns, fk.ref_columns) == (["y", "x"], ["b", "a"])  # el plan no cambia


def test_tables_that_only_differ_in_case() -> None:
    parents = [_table(name, "id cod", indexes=[_index(f"uq_{name}", "cod")]) for name in ("p", "P")]
    child = _table("h", "id cod", fks=[_fk("fk_h", "cod", "p", "cod")])
    [create] = [
        s for s in PostgreSQLDDLEmitter().emit_statements([*parents, child]) if s.startswith('CREATE TABLE "p"')
    ]
    assert 'CONSTRAINT "uq_p" UNIQUE' in create


def test_partial_and_skipped_indexes_are_not_keys() -> None:
    parent = _table(
        "p", "id cod", indexes=[_index("u1", "cod", predicate="cod > 0"), _index("u2", "cod", skipped=True)]
    )
    creates, _ = _emit(PostgreSQLDDLEmitter, parent, _table("h", "id cod", fks=[_fk("fk", "cod", "p", "cod")]))
    assert "unique" not in creates["p"]


def test_include_columns() -> None:
    def tables() -> list[CanonicalTable]:
        parent = _table("p", "id cod otra", indexes=[_index("ux", "cod", include=["otra"])])
        return [parent, _table("h", "id cod", fks=[_fk("fk", "cod", "p", "cod")])]

    creates, indexes = _emit(PostgreSQLDDLEmitter, *tables())
    assert "constraint ux unique (cod) include (otra)" in creates["p"] and indexes == []
    creates, indexes = _emit(SQLServerDDLEmitter, *tables())
    assert "constraint uq_ux unique (cod)" in creates["p"]
    assert indexes == ["create unique index ux on p (cod) include (otra)"]


@pytest.mark.parametrize("emitter", [PostgreSQLDDLEmitter, OracleDDLEmitter, SQLServerDDLEmitter])
def test_constraint_names_do_not_collide(emitter: Any) -> None:
    """MySQL llama a la clave como su columna: el nombre se repite entre tablas y puede ser el de una FK o un CHECK."""
    a = _table("a", "id cod", indexes=[_index("cod", "cod")])
    b = _table("b", "id cod", indexes=[_index("cod", "cod")])
    c = _table("c", "id cod", indexes=[_index("ck", "cod")])
    c.checks = [CanonicalCheck("ck", "id > 0", target_expression="id > 0", target_name="ck")]
    h = _table(
        "h", "id x y z", fks=[_fk("f1", "x", "a", "cod"), _fk("f2", "y", "b", "cod"), _fk("f3", "z", "c", "cod")]
    )
    first, _ = _emit(emitter, a, b, c, h)
    names = [first[t].split(" unique (")[0].split()[-1] for t in "abc"]
    assert len(set(names)) == 3 and "ck" not in names
    assert _emit(emitter, a, b, c, h)[0] == first  # dos emisiones dan el mismo script
    assert sum(w.category == "INDEX" for t in (a, b, c) for w in t.warnings) == 2


@pytest.mark.parametrize("emitter", [MySQLDDLEmitter, MariaDBDDLEmitter])
class TestAutoIncrement:
    """Error 1075: la columna ``AUTO_INCREMENT`` tiene que ser la primera de una clave."""

    def test_own_index_goes_inside_the_table(self, emitter: Any) -> None:
        table = _table(
            "t", "tenant id", pk="tenant id", auto="id", indexes=[_index("ix_id", "id tenant", unique=False)]
        )
        creates, indexes = _emit(emitter, table)
        assert "key ix_id (id, tenant)" in creates["t"] and indexes == []

    def test_without_index_one_is_added(self, emitter: Any) -> None:
        table = _table("t", "tenant id", pk="tenant id", auto="id", indexes=[_index("ix_t_id", "tenant", unique=False)])
        assert "key ix_t_id_2 (id)" in _emit(emitter, table)[0]["t"]

    def test_first_in_the_primary_key_needs_nothing(self, emitter: Any) -> None:
        assert ", key " not in _emit(emitter, _table("t", "id tenant", pk="id tenant", auto="id"))[0]["t"]


class TestNotUniqueTarget:
    """MariaDB (y MySQL hasta la 8.0) admite una FK hacia un índice no único."""

    @staticmethod
    def _tables() -> list[CanonicalTable]:
        parent = _table("p", "id cod", indexes=[_index("ix_cod", "cod", unique=False)])
        return [parent, _table("h", "id cod", fks=[_fk("fk_h", "cod", "p", "cod")])]

    @pytest.mark.parametrize("target", ["mysql", "postgresql", "sqlserver", "oracle"])
    def test_error_before_executing(self, target: str) -> None:
        tables = self._tables()
        check_fk_targets(tables, "mariadb", target)
        assert [(w.code, w.severity) for w in tables[1].warnings] == [("FK_TARGET_NOT_UNIQUE", "ERROR")]
        assert "'fk_h' apunta a 'p' (cod)" in tables[1].warnings[0].message

    def test_mariadb_creates_the_index_inside_the_table(self) -> None:
        tables = self._tables()
        check_fk_targets(tables, "mysql", "mariadb")
        assert tables[1].warnings == []
        creates, indexes = _emit(MariaDBDDLEmitter, *tables)
        assert "key ix_cod (cod)" in creates["p"] and indexes == []

    def test_unique_target_or_other_source_gives_no_warning(self) -> None:
        tables = self._tables()
        check_fk_targets(tables, "postgresql", "oracle")  # no puede tenerlas: faltarían índices en el catálogo
        tables[0].indexes = [_index("uq", "cod")]
        check_fk_targets(tables, "mysql", "oracle")
        assert tables[1].warnings == []
