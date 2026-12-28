"""``read_tabular`` e ``iter_tabular``: los valores llegan como están en el fichero (B-13, 9.5.0)."""

from __future__ import annotations

import datetime as dt

from pathlib import Path

import pandas as pd
import pytest

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from util_bbdd.bulk import BulkCrud, iter_tabular, read_tabular
from util_bbdd.exceptions import InvalidArgumentError

pytestmark = pytest.mark.unit


@pytest.fixture
def csv_file(tmp_path: Path) -> Path:
    path = tmp_path / "datos.csv"
    path.write_bytes("\ufeffcode;n;note\n01234;1;NA\n5;;\n00;3;null\n".encode())
    return path


def test_csv_keeps_the_text_and_only_empty_is_null(csv_file: Path) -> None:
    df = read_tabular(csv_file, delimiter=";")

    assert df["code"].tolist() == ["01234", "5", "00"]
    assert df["note"].tolist()[::2] == ["NA", "null"]
    assert df["note"].isna().tolist() == [False, True, False]
    assert df["n"].isna().tolist() == [False, True, False]


def test_csv_by_blocks_is_the_same(csv_file: Path) -> None:
    blocks = list(iter_tabular(csv_file, delimiter=";", chunk_rows=2))

    assert [len(block) for block in blocks] == [2, 1]
    pd.testing.assert_frame_equal(pd.concat(blocks), read_tabular(csv_file, delimiter=";"))


def test_header_only_csv_gives_an_empty_block(tmp_path: Path) -> None:
    path = tmp_path / "vacio.csv"
    path.write_text("a,b\n", encoding="utf-8")

    [block] = iter_tabular(path)

    assert block.empty
    assert list(block.columns) == ["a", "b"]


def test_excel_keeps_the_type_of_each_cell(tmp_path: Path) -> None:
    path = tmp_path / "datos.xlsx"
    source = pd.DataFrame(
        {"code": ["01234", "NA"], "n": pd.Series([1, None], dtype=object), "d": [dt.datetime(2024, 1, 2), None]}
    )
    source.to_excel(path, index=False)

    df = read_tabular(path, "excel")

    assert df["code"].tolist() == ["01234", "NA"]
    assert df["n"].tolist()[0] == 1
    assert isinstance(df["n"].tolist()[0], int)
    assert pd.isna(df["n"].tolist()[1])
    assert df["d"].tolist()[0] == dt.datetime(2024, 1, 2)


@pytest.mark.parametrize("read", [lambda p: read_tabular(p, "json"), lambda p: list(iter_tabular(p, "excel"))])
def test_unsupported_kind(csv_file: Path, read: object) -> None:
    with pytest.raises(ValueError, match="kind"):
        read(csv_file)  # type: ignore[operator]


def test_an_open_workbook_can_be_read_without_opening_it_again(tmp_path: Path) -> None:
    path = tmp_path / "libro.xlsx"
    pd.DataFrame({"cp": ["01234", "NA"]}).to_excel(path, index=False)
    with pd.ExcelFile(path) as book:
        frame = read_tabular(book, "excel", sheet="Sheet1")
        with pytest.raises(ValueError):
            read_tabular(book)
    assert list(frame["cp"]) == ["01234", "NA"]


def test_the_preview_of_a_file_in_chunks_adds_up_every_chunk(tmp_path: Path) -> None:
    path = tmp_path / "filas.csv"
    path.write_text("id,cuando\n 1,2024-01-02T03:04:05+02:00\n2,no\n3,no\n9,2024-01-02\n", encoding="utf-8")
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE t (id INTEGER PRIMARY KEY, cuando DATETIME)")
        conn.exec_driver_sql("INSERT INTO t (id) VALUES (1), (2), (3)")
    crud = BulkCrud(engine)
    whole = crud.preview(read_tabular(path), "t", operation="update")
    chunked = crud.preview_from_chunks(iter_tabular(path, chunk_rows=1), "t", operation="update")
    assert chunked == whole
    assert (chunked.rows, chunked.matches, dict(chunked.unconvertible)) == (4, 3, {"cuando": 2})
    assert [w.code for w in chunked.warnings] == ["BULK_PREVIEW_TIMEZONE_DROPPED"]


def test_the_preview_without_chunks_reports_that_there_is_nothing_to_load() -> None:
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    preview = BulkCrud(engine).preview_from_chunks([], "t", operation="insert")
    assert (preview.rows, [issue.code for issue in preview.issues]) == (0, ["BULK_PREVIEW_NO_COLUMNS"])


@pytest.mark.parametrize("rows", ["1,10,50\n2,20,60\n", "1,10,\n2,20,\n", "\n1,10,50\n", "1,10,50,60\n"])
def test_a_first_row_with_more_fields_than_the_header_is_rejected(tmp_path: Path, rows: str) -> None:
    """G105 de util_bbdd_web (11.2.0): pandas tomaba la primera columna por el índice y ``id`` valía ``10``."""
    path = tmp_path / "x.csv"
    path.write_text(f"id,importe\n{rows}", encoding="utf-8")

    with pytest.raises(InvalidArgumentError, match="cabecera") as error:
        read_tabular(path)
    assert error.value.code == "TABULAR_EXTRA_FIELDS"
    with pytest.raises(InvalidArgumentError):
        list(iter_tabular(path, chunk_rows=1))


@pytest.mark.parametrize("chunk_rows", [1, 10])
def test_a_later_row_with_more_fields_is_a_read_error(tmp_path: Path, chunk_rows: int) -> None:
    path = tmp_path / "x.csv"
    path.write_text("id,importe\n1,10\n2,20,30\n", encoding="utf-8")

    with pytest.raises(ValueError, match="Expected 2 fields"):
        list(iter_tabular(path, chunk_rows=chunk_rows))


def test_fewer_fields_and_header_only_are_read(tmp_path: Path) -> None:
    path = tmp_path / "x.csv"
    path.write_text("id,importe\n1\n2,20\n", encoding="utf-8")
    assert read_tabular(path)["id"].tolist() == ["1", "2"]

    path.write_text("id,importe\n", encoding="utf-8")
    assert list(read_tabular(path).columns) == ["id", "importe"]
