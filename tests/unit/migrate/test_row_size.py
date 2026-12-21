"""Límite por fila de MariaDB/MySQL (9.3.0, sesión 2026-12-21-limite-fila-mariadb).

Los costes esperados son los medidos contra MariaDB 11.4 y MySQL 8.4 (``scripts/sonda_fila.py`` de la sesión): el
límite A (65535 bytes por fila) y el de página de InnoDB (8107 bytes en línea con PK; 8101 sin PK).
"""

from __future__ import annotations

import pytest

from util_bbdd.exceptions import InvalidArgumentError
from util_bbdd.migrate import MigrationPlanner
from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalFK, CanonicalIndex, CanonicalTable, MigrationWarning
from util_bbdd.migrate.transformers._mariadb_row_size import column_cost, fit_row_size

from . import _gate

pytestmark = pytest.mark.unit


def _col(name: str, target: str, ordinal: int, *, nullable: bool = True, default: str | None = None) -> CanonicalColumn:
    return CanonicalColumn(name, name, "SRC", target, nullable, default, "", ordinal)


def _table(*columns: CanonicalColumn, pk: bool = True, name: str = "T", **kw: list) -> CanonicalTable:
    cols = ([_col("ID", "INT", 0, nullable=False)] if pk else []) + list(columns)
    return CanonicalTable(
        name=name, original_name=name, schema="S", columns=cols, primary_key=["ID"] if pk else [],
        indexes=kw.get("indexes", []), foreign_keys=kw.get("foreign_keys", []), comment="", warnings=[],
    )  # fmt: skip


def _many(kind: str, count: int, *, start: int = 1) -> list[CanonicalColumn]:
    return [_col(f"C{i}", kind, i) for i in range(start, start + count)]


def _codes(table: CanonicalTable) -> list[tuple[str | None, str | None, str]]:
    found: list[MigrationWarning] = list(table.warnings) + [w for c in table.columns for w in c.warnings]
    return [(w.code, w.column, w.severity) for w in found]


def _fit(table: CanonicalTable, *, charset: str = "utf8mb4", mysql: bool = False, **kw: str) -> CanonicalTable:
    fit_row_size(
        [table], charset=charset, mysql=mysql, storage_engine=kw.get("engine", "InnoDB"), policy=kw.get("policy", "fit")
    )  # type: ignore[arg-type]
    return table


# ─── Costes medidos ──────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("target", "row"),
    [
        ("INT", 4), ("BIGINT", 8), ("SMALLINT", 2), ("TINYINT", 1), ("TINYINT(1)", 1), ("INT UNSIGNED", 4),
        ("DECIMAL(10,2)", 5), ("DECIMAL(38,10)", 18), ("DOUBLE", 8), ("FLOAT", 4), ("DATE", 3), ("DATETIME", 5),
        ("DATETIME(6)", 8), ("TIMESTAMP(6)", 7), ("TIME(6)", 6), ("CHAR(10)", 10), ("CHAR(255)", 255),
        ("BINARY(16)", 16), ("VARCHAR(10)", 11), ("VARCHAR(255)", 256), ("VARCHAR(256)", 258),
        ("VARBINARY(300)", 302), ("TEXT", 10), ("MEDIUMTEXT", 11), ("LONGTEXT", 12), ("BLOB", 10), ("LONGBLOB", 12),
        ("JSON", 12), ("BIT(1)", 1), ("BIT(64)", 8), ("ENUM('x','y')", 1), ("YEAR", 1), ("UUID", 16),
    ],
)  # fmt: skip
def test_row_cost_matches_the_bench(target: str, row: int) -> None:
    for mysql in (False, True):
        assert column_cost(target, charset="latin1", mysql=mysql).row == row


@pytest.mark.parametrize(
    ("target", "charset", "mariadb", "mysql"),
    [
        ("INT", "latin1", 4, 4), ("DECIMAL(38,10)", "latin1", 18, 18), ("DATETIME(6)", "latin1", 8, 8),
        ("VARCHAR(10)", "latin1", 11, 11), ("VARCHAR(40)", "latin1", 41, 41), ("VARCHAR(41)", "latin1", 42, 41),
        ("VARCHAR(255)", "latin1", 256, 41), ("VARCHAR(256)", "latin1", 21, 41), ("VARCHAR(16000)", "latin1", 21, 41),
        ("CHAR(255)", "latin1", 255, 255), ("VARBINARY(100)", "latin1", 101, 41), ("VARBINARY(300)", "latin1", 21, 41),
        ("TEXT", "latin1", 21, 41), ("LONGTEXT", "latin1", 21, 41), ("JSON", "latin1", 21, 41),
        ("VARCHAR(10)", "utf8mb4", 41, 41), ("VARCHAR(63)", "utf8mb4", 253, 41), ("VARCHAR(64)", "utf8mb4", 21, 41),
        ("CHAR(10)", "utf8mb4", 41, 41), ("CHAR(63)", "utf8mb4", 253, 41), ("CHAR(64)", "utf8mb4", 21, 41),
        ("CHAR(255)", "utf8mb4", 21, 41), ("VARBINARY(100)", "utf8mb4", 101, 41),
    ],
)  # fmt: skip
def test_page_cost_matches_the_bench(target: str, charset: str, mariadb: int, mysql: int) -> None:
    assert column_cost(target, charset=charset, mysql=False).page == mariadb
    assert column_cost(target, charset=charset, mysql=True).page == mysql


def test_column_charset_wins_over_the_table_one() -> None:
    assert column_cost("VARCHAR(100) CHARACTER SET latin1", charset="utf8mb4", mysql=False).row == 101
    assert column_cost("VARCHAR(100)", charset="utf8mb4", mysql=False).row == 402


def test_unknown_types_count_as_a_longblob() -> None:
    cost = column_cost("GEOMETRY", charset="utf8mb4", mysql=False)
    assert (cost.row, cost.page) == (12, 21)


# ─── Límite A: 65535 bytes por fila ──────────────────────────────────────────────────────────────────────────────────


def test_row_limit_exact_edge() -> None:
    # id INT + VARCHAR(16382) NULL en utf8mb4: 4 + 65528 + 2 + 1 = 65535 (lo mide la sonda); 16383 ya no cabe
    fits = _fit(_table(_col("V", "VARCHAR(16382)", 1)))
    assert fits.columns[1].target_type == "VARCHAR(16382)" and _codes(fits) == []
    over = _fit(_table(_col("V", "VARCHAR(16383)", 1)))
    assert over.columns[1].target_type == "TEXT"
    assert _codes(over) == [("TYPE_ROW_SIZE_TEXT", "V", "WARNING")]


def test_row_limit_converts_the_largest_first() -> None:
    table = _fit(_table(_col("A", "VARCHAR(8000)", 1), _col("B", "VARCHAR(9000)", 2), _col("C", "VARCHAR(100)", 3)))
    assert [c.target_type for c in table.columns[1:]] == ["VARCHAR(8000)", "TEXT", "VARCHAR(100)"]


def test_binary_goes_to_blob_and_column_charset_is_kept() -> None:
    table = _fit(
        _table(_col("B", "VARBINARY(62000)", 1), _col("V", "VARCHAR(1000) CHARACTER SET utf8mb4", 2)),
        charset="latin1",
    )
    assert [c.target_type for c in table.columns[1:]] == ["BLOB", "VARCHAR(1000) CHARACTER SET utf8mb4"]
    table = _fit(_table(_col("V", "VARCHAR(16383) CHARACTER SET utf8mb4", 1)), charset="latin1")
    assert table.columns[1].target_type == "TEXT CHARACTER SET utf8mb4"


# ─── Límite de página de InnoDB ──────────────────────────────────────────────────────────────────────────────────────


def test_page_limit_in_mariadb() -> None:
    # 32 VARCHAR(63) utf8mb4 caben y 33 no (sonda); con 33 bastan dos a TEXT, las de ordinal más alto
    assert _codes(_fit(_table(*_many("VARCHAR(63)", 32)))) == []
    table = _fit(_table(*_many("VARCHAR(63)", 33)))
    assert [c.name for c in table.columns if c.target_type == "TEXT"] == ["C32", "C33"]


def test_page_limit_without_pk_is_six_bytes_lower() -> None:
    # sin PK: 8101. 32 VARCHAR(63) + 4 bytes de mapa de NULL = 8100 caben; con un INT NOT NULL más (4) ya no
    assert _codes(_fit(_table(*_many("VARCHAR(63)", 32), pk=False))) == []
    extra = _col("N", "INT", 40, nullable=False)
    table = _fit(_table(*_many("VARCHAR(63)", 32), extra, pk=False))
    assert [c.name for c in table.columns if c.target_type == "TEXT"] == ["C32"]


def test_page_limit_in_mysql_does_not_move_varchar() -> None:
    # en MySQL un VARCHAR cuenta 41 en la página, como un TEXT: 33 VARCHAR(63) caben
    assert _codes(_fit(_table(*_many("VARCHAR(63)", 33)), mysql=True)) == []
    # 32 CHAR(255) latin1 no caben (sonda: 31) y pasar una a TEXT libera 214
    table = _fit(_table(*_many("CHAR(255)", 32)), charset="latin1", mysql=True)
    assert [c.name for c in table.columns if c.target_type == "TEXT"] == ["C32"]
    assert ("TYPE_ROW_SIZE_TEXT", "C32", "WARNING") in _codes(table)


def test_page_limit_only_with_innodb() -> None:
    assert _codes(_fit(_table(*_many("VARCHAR(63)", 40)), engine="Aria")) == []
    assert _codes(_fit(_table(*_many("VARCHAR(63)", 40)), engine="innodb")) != []


# ─── Candidatas ──────────────────────────────────────────────────────────────────────────────────────────────────────


def test_keys_indexes_and_fks_are_not_converted() -> None:
    columns = _many("VARCHAR(63)", 34)
    table = _table(
        *columns,
        indexes=[CanonicalIndex("IX", "IX", ["C34"], False)],
        foreign_keys=[CanonicalFK("FK", "FK", ["C33"], "P", ["ID"], "NO ACTION", "NO ACTION")],
    )
    referencing = _table(name="H")
    referencing.foreign_keys.append(CanonicalFK("FK2", "FK2", ["ID"], "T", ["C32"], "NO ACTION", "NO ACTION"))
    fit_row_size([table, referencing], charset="utf8mb4", mysql=False, storage_engine="InnoDB")
    assert [c.name for c in table.columns if c.target_type == "TEXT"] == ["C29", "C30", "C31"]


def test_overridden_columns_are_not_converted() -> None:
    columns = _many("VARCHAR(63)", 33)
    columns[-1].warnings.append(
        MigrationWarning("T", "C33", "TYPE", "VARCHAR(63)", "elegido", "INFO", code="TYPE_OVERRIDDEN")
    )
    table = _fit(_table(*columns))
    assert [c.name for c in table.columns if c.target_type == "TEXT"] == ["C31", "C32"]


def test_defaults_block_text_only_in_mysql() -> None:
    columns = [_col(f"C{i}", "CHAR(255)", i, default="'x'" if i == 32 else None) for i in range(1, 33)]
    mysql = _fit(_table(*columns), charset="latin1", mysql=True)
    assert [c.name for c in mysql.columns if c.target_type == "TEXT"] == ["C31"]
    columns = [_col(f"C{i}", "CHAR(255)", i, default="'x'" if i == 32 else None) for i in range(1, 33)]
    mariadb = _fit(_table(*columns), charset="latin1")
    assert [c.name for c in mariadb.columns if c.target_type == "TEXT"] == ["C32"]


# ─── Sin solución y "warn" ───────────────────────────────────────────────────────────────────────────────────────────


def test_error_when_nothing_can_be_converted() -> None:
    table = _fit(_table(*_many("DECIMAL(38,10)", 450)))
    assert _codes(table) == [("TABLE_ROW_TOO_LARGE", None, "ERROR")]
    assert "8107" in table.warnings[0].message


def test_warn_keeps_types_and_proposes_the_columns() -> None:
    page = _fit(_table(*_many("VARCHAR(63)", 33)), policy="warn")
    assert all(c.target_type == "VARCHAR(63)" for c in page.columns[1:])
    assert _codes(page) == [("TABLE_ROW_TOO_LARGE", None, "WARNING")]
    assert page.warnings[0].proposals == ("C32", "C33")
    row = _fit(_table(_col("V", "VARCHAR(16383)", 1)), policy="warn")
    assert row.columns[1].target_type == "VARCHAR(16383)"
    assert _codes(row) == [("TABLE_ROW_TOO_LARGE", None, "ERROR")]


# ─── Planificador ────────────────────────────────────────────────────────────────────────────────────────────────────


def _plan(target: str, **kw: str) -> tuple[list[str], list[tuple[str | None, str]]]:
    columns = [
        CanonicalColumn(f"C{i}", f"C{i}", "CHARACTER VARYING", "", True, None, "", i, char_length=63)
        for i in range(1, 34)
    ]
    table = CanonicalTable(
        name="T", original_name="T", schema="S", columns=columns, primary_key=[], indexes=[], foreign_keys=[],
        comment="", warnings=[],
    )  # fmt: skip
    planner = MigrationPlanner(source_engine="postgresql", target_engine=target, **kw)  # type: ignore[arg-type]
    plan = _gate.plan_without_db(planner, "S", lambda: [table])
    return [c.target_type for c in plan.tables[0].columns], [
        (w.code, w.severity) for w in plan.warnings if w.code in ("TYPE_ROW_SIZE_TEXT", "TABLE_ROW_TOO_LARGE")
    ]


def test_planner_fits_mariadb_tables() -> None:
    types, warnings = _plan("mariadb")
    # sin PK (8101): 5 de mapa de NULL + 33 × 253 = 8354; cada TEXT libera 232 y bastan dos
    assert types.count("TEXT") == 2 and warnings == [("TYPE_ROW_SIZE_TEXT", "WARNING")] * 2
    types, warnings = _plan("mariadb", mariadb_row_size="warn")
    assert "TEXT" not in types and warnings == [("TABLE_ROW_TOO_LARGE", "WARNING")]
    assert _plan("mysql")[1] == []
    assert _plan("sqlserver")[1] == []


def test_invalid_policy() -> None:
    with pytest.raises(InvalidArgumentError) as error:
        MigrationPlanner("oracle", "mariadb", mariadb_row_size="auto")  # type: ignore[arg-type]
    assert error.value.code == "MIGRATE_ROW_SIZE_POLICY_INVALID"
