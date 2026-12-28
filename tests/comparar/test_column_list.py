"""Listas de columnas en un texto: un nombre con comas sigue siendo una columna (11.2.0)."""

from __future__ import annotations

import pytest

from util_bbdd.comparar._column_list import join_columns, split_columns

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("names", "text"),
    [
        ([], ""),
        (["id"], "id"),
        (["id", "nombre"], "id,nombre"),
        (["a,b", "c"], '"a,b",c'),
        (["c", "a,b"], 'c,"a,b"'),
        ([" a ", 'x"y', '"z"'], '" a ",x"y,"""z"""'),
        (['a","b', ","], '"a"",""b",","'),
    ],
)
def test_round_trip(names: list[str], text: str) -> None:
    assert join_columns(names) == text
    assert split_columns(text) == names


def test_texts_from_previous_versions_are_read_the_same() -> None:
    assert split_columns("id, nombre ,x") == ["id", "nombre", "x"]
    assert join_columns(["a", None]) == "a"  # la parte de un índice que es una expresión
