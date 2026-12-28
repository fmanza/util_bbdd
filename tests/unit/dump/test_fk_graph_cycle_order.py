"""Ciclos de FK del volcado: orden estable entre procesos (5.2.0) y solo las tablas que los forman (11.2.0).

El orden de las tablas de un ciclo dependía de ``PYTHONHASHSEED`` y ``plan().cycles`` cambiaba entre la vista previa y el
volcado (subprocesos distintos).
"""

from __future__ import annotations

import os
import subprocess
import sys

from unittest.mock import patch

import pytest

from util_bbdd.dump import _fk_graph

pytestmark = pytest.mark.unit

# Estrella de 4 tablas en ciclo: el centro con FK a tres hojas que a su vez lo referencian.
TABLES = ["centro", "hoja_c", "hoja_a", "hoja_b"]
DEPENDENTS: dict[str, set[str]] = {
    "centro": {"hoja_c", "hoja_a", "hoja_b"},
    "hoja_a": {"centro"},
    "hoja_b": {"centro"},
    "hoja_c": {"centro"},
}

_SCRIPT = f"""
from util_bbdd.dump._fk_graph import _load_groups
print(_load_groups({TABLES!r}, {DEPENDENTS!r}))
"""


def test_star_cycle_is_the_same_with_any_hash_seed() -> None:
    outputs = set()
    for seed in ("1", "2", "3", "4", "5", "6"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        result = subprocess.run(
            [sys.executable, "-c", _SCRIPT], env=env, capture_output=True, text=True, check=True, timeout=60
        )
        outputs.add(result.stdout.strip())

    assert outputs == {f"[{TABLES!r}]"}


def _sort(references: dict[str, list[str]]) -> tuple[list[str], list[list[str]]]:
    with patch.object(_fk_graph, "referred_tables", return_value=references):
        return _fk_graph.topological_sort(list(references), None, None)  # type: ignore[arg-type]


def test_a_table_that_depends_on_a_cycle_is_not_part_of_it() -> None:
    order, cycles = _sort({"a_dep": ["z1"], "z1": ["z2"], "z2": ["z1"], "libre": []})

    assert cycles == [["z1", "z2"]]
    assert order == ["libre", "z1", "z2", "a_dep"]


def test_a_table_between_two_cycles_loads_between_them() -> None:
    order, cycles = _sort({"y1": ["y2", "medio"], "y2": ["y1"], "medio": ["x1"], "x1": ["x2"], "x2": ["x1"]})

    assert cycles == [["x1", "x2"], ["y1", "y2"]]
    assert order == ["x1", "x2", "medio", "y1", "y2"]


def test_names_that_only_differ_in_case_are_different_tables() -> None:
    order, cycles = _sort({"T": ["t"], "t": ["T"], "h": ["T"]})

    assert (order, cycles) == (["T", "t", "h"], [["T", "t"]])
