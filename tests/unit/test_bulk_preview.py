"""``BulkCrud.preview`` (7.1.0, util_bbdd_web G67): columnas, problemas y coincidencias sin escribir."""

from __future__ import annotations

import pandas as pd
import pytest

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from util_bbdd.bulk import BulkCrud, BulkPreview, ExecutionOptions


@pytest.fixture
def engine() -> Engine:
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE clientes (id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, ciudad TEXT)"))
        conn.execute(text("CREATE TABLE notas (texto TEXT)"))
        conn.execute(text("INSERT INTO clientes VALUES (1, 'a', 'x'), (2, 'b', 'y'), (3, 'c', 'z')"))
    return engine


def _codes(preview: BulkPreview) -> list[str]:
    return [issue.code for issue in preview.issues]


def test_insert_by_name_case_insensitive(engine: Engine) -> None:
    df = pd.DataFrame({"NOMBRE": ["d"], "Ciudad": ["w"], "extra": [1]})

    preview = BulkCrud(engine).preview(df, "clientes", operation="insert")

    assert preview.ok and preview.rows == 1
    assert dict(preview.mapping) == {"NOMBRE": "nombre", "Ciudad": "ciudad"}
    assert preview.ignored_columns == ("extra",)
    assert preview.sent_columns == ("nombre", "ciudad")
    assert preview.matches is None  # el insert no trae la PK


def test_insert_missing_required_column(engine: Engine) -> None:
    preview = BulkCrud(engine).preview(pd.DataFrame({"ciudad": ["w"]}), "clientes", operation="insert")

    assert not preview.ok
    assert preview.issues[0].code == "BULK_PREVIEW_MISSING_REQUIRED"
    assert preview.issues[0].params == {"columns": ["nombre"]}


def test_update_counts_distinct_matches(engine: Engine) -> None:
    df = pd.DataFrame({"id": [1, 2, 2, 9], "ciudad": ["n", "n", "n", "n"]})

    preview = BulkCrud(engine).preview(df, "clientes", operation="update")

    assert preview.ok and preview.matches == 2 and preview.rows == 4


def test_delete_with_explicit_mapping(engine: Engine) -> None:
    df = pd.DataFrame({"codigo": [3, 4]})

    preview = BulkCrud(engine).preview(df, "clientes", operation="delete", mapping={"codigo": "id"})

    assert preview.ok and preview.matches == 1 and preview.sent_columns == ("id",)


def test_count_matches_false_does_not_query(engine: Engine) -> None:
    preview = BulkCrud(engine).preview(pd.DataFrame({"id": [1]}), "clientes", operation="delete", count_matches=False)

    assert preview.ok and preview.matches is None


@pytest.mark.parametrize(
    ("table", "df", "operation", "mapping", "codes"),
    [
        ("notas", pd.DataFrame({"texto": ["t"]}), "update", None, ["BULK_PREVIEW_NO_PRIMARY_KEY"]),
        ("clientes", pd.DataFrame({"ciudad": ["w"]}), "delete", None, ["BULK_PREVIEW_MISSING_PRIMARY_KEY"]),
        ("clientes", pd.DataFrame({"id": [1]}), "update", None, ["BULK_PREVIEW_NOTHING_TO_UPDATE"]),
        (
            "clientes",
            pd.DataFrame({"x": [1]}),
            "delete",
            None,
            ["BULK_PREVIEW_NO_COLUMNS", "BULK_PREVIEW_MISSING_PRIMARY_KEY"],
        ),
        (
            "clientes",
            pd.DataFrame({"id": [1], "nombre": ["a"]}),
            "insert",
            {"id": "id", "nombre": "nombre", "falta": "ciudad", "nombre2": "no_existe"},
            ["BULK_PREVIEW_MAPPING_NOT_IN_FRAME"],
        ),
        (
            "clientes",
            pd.DataFrame({"id": [1], "nombre": ["a"]}),
            "insert",
            {"id": "id", "nombre": "no_existe"},
            ["BULK_PREVIEW_UNKNOWN_COLUMNS", "BULK_PREVIEW_MISSING_REQUIRED"],
        ),
    ],
)
def test_issues(
    engine: Engine, table: str, df: pd.DataFrame, operation: str, mapping: dict[str, str] | None, codes: list[str]
) -> None:
    preview = BulkCrud(engine).preview(df, table, operation=operation, mapping=mapping)  # type: ignore[arg-type]

    assert _codes(preview) == codes
    assert preview.matches is None


@pytest.mark.parametrize(
    ("columns", "mapping"),
    [
        (["id", "nombre", "nombre2"], {"id": "id", "nombre": "nombre", "nombre2": "Nombre"}),
        (["id", "nombre", "NOMBRE"], None),
        (["id", "nombre", "nombre"], None),
    ],
    ids=["mapeo", "caja", "nombre_repetido"],
)
@pytest.mark.parametrize("operation", ["insert", "update"])
@pytest.mark.parametrize("coerce", [True, False])
def test_two_columns_to_the_same_target_are_an_issue(
    engine: Engine, columns: list[str], mapping: dict[str, str] | None, operation: str, coerce: bool
) -> None:
    """util_bbdd_web G108: la carga se quedaba con la última sin avisar."""
    crud = BulkCrud(engine, execution=ExecutionOptions(coerce_to_table=coerce))
    df = pd.DataFrame([[1, "a", "b"]], columns=columns)

    preview = crud.preview(df, "clientes", operation=operation, mapping=mapping)  # type: ignore[arg-type]

    assert _codes(preview) == ["BULK_PREVIEW_REPEATED_TARGET"]
    assert preview.issues[0].params == {"columns": ["nombre"]}
    assert preview.matches is None


def test_repeated_target_that_is_not_sent_is_not_an_issue(engine: Engine) -> None:
    """Un borrado solo envía la clave primaria."""
    repeated_name = pd.DataFrame([[1, "a", "b"]], columns=["id", "nombre", "NOMBRE"])
    repeated_key = pd.DataFrame([[1, 2]], columns=["id", "ID"])

    assert BulkCrud(engine).preview(repeated_name, "clientes", operation="delete").matches == 1
    assert _codes(BulkCrud(engine).preview(repeated_key, "clientes", operation="delete")) == [
        "BULK_PREVIEW_REPEATED_TARGET"
    ]


def test_repeated_target_is_reported_once_from_chunks(engine: Engine) -> None:
    chunk = pd.DataFrame([[1, "a", "b"]], columns=["id", "nombre", "NOMBRE"])

    preview = BulkCrud(engine).preview_from_chunks([chunk, chunk], "clientes", operation="insert")

    assert _codes(preview) == ["BULK_PREVIEW_REPEATED_TARGET"]


def test_identity_conflict(engine: Engine) -> None:
    preview = BulkCrud(engine).preview(
        pd.DataFrame({"nombre": ["a"]}),
        "clientes",
        operation="insert",
        override_identity=True,
        exclude_autoincrement_pk=True,
    )

    assert _codes(preview) == ["BULK_PREVIEW_IDENTITY_CONFLICT"]


def test_fingerprint_depends_on_structure_not_data(engine: Engine) -> None:
    crud = BulkCrud(engine)
    first = crud.preview(pd.DataFrame({"id": [1], "ciudad": ["a"]}), "clientes", operation="update")
    other_rows = crud.preview(pd.DataFrame({"id": [7, 8], "ciudad": ["b", "c"]}), "clientes", operation="update")
    other_mapping = crud.preview(pd.DataFrame({"id": [1], "nombre": ["a"]}), "clientes", operation="update")

    assert first.fingerprint() == other_rows.fingerprint()
    assert first.fingerprint() != other_mapping.fingerprint()


def test_nothing_is_written(engine: Engine) -> None:
    BulkCrud(engine).preview(pd.DataFrame({"id": [1], "ciudad": ["n"]}), "clientes", operation="update")

    with engine.connect() as conn:
        assert conn.execute(text("SELECT ciudad FROM clientes WHERE id = 1")).scalar_one() == "x"
