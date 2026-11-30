"""Filtro de tablas (util_bbdd_web G60) y render por tandas en paralelo (G61) de los grafos de todas las tablas."""

from __future__ import annotations

import re
import sqlite3

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("graphviz")

import util_bbdd.analysis.graphviz_ext as module  # noqa: E402

from util_bbdd import SyncDatabaseManager  # noqa: E402
from util_bbdd.analysis.graphviz_ext import GraphvizRelationshipGraphExt  # noqa: E402
from util_bbdd.exceptions import OperationCancelledError  # noqa: E402
from util_bbdd.metadata import TableFilter  # noqa: E402
from util_bbdd.progress import CancellationToken, ProgressEvent  # noqa: E402

pytestmark = pytest.mark.unit


@pytest.fixture
def sqlite_db(tmp_path: Path) -> Path:
    path = tmp_path / "demo.db"
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE customers (id INTEGER PRIMARY KEY);
        CREATE TABLE mvg_orders (id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id));
        CREATE TABLE mvg_lines (id INTEGER PRIMARY KEY, order_id INTEGER REFERENCES mvg_orders(id));
        CREATE TABLE mvg_lines_copy (id INTEGER PRIMARY KEY, order_id INTEGER REFERENCES mvg_orders(id));
        CREATE TABLE lonely (id INTEGER PRIMARY KEY);
        """
    )
    con.close()
    return path


@pytest.fixture
def manager(sqlite_db: Path) -> Any:
    with SyncDatabaseManager("sqlite", {"database": str(sqlite_db)}, use_pool=False) as mgr:
        yield mgr


def _svgs(folder: Path) -> dict[str, bytes]:
    # dot -O con varios grafos en un proceso antepone «pageN,M_» a los id del SVG (ya pasaba en la documentación con
    # prefetch); el dibujo es el mismo
    return {
        path.name: re.sub(rb'id="page\d+,\d+_', b'id="', path.read_bytes()) for path in sorted(folder.glob("*.svg"))
    }


def test_filter_selects_central_tables_and_keeps_outside_neighbours(manager: Any, tmp_path: Path) -> None:
    table_filter = TableFilter.from_patterns(include="mvg_*", exclude="*_copy")
    results = GraphvizRelationshipGraphExt(manager).generate_all_tables_graphs_ext(
        tmp_path / "out", format="svg", table_filter=table_filter
    )

    assert set(results) == {"mvg_orders", "mvg_lines"}
    orders_svg = (tmp_path / "out" / "graphviz_ext_mvg-orders.svg").read_text(encoding="utf-8")
    assert "customers" in orders_svg  # vecina fuera del filtro, se dibuja
    assert "mvg_lines_copy" in orders_svg  # excluida como tabla central, pero vecina


def test_filter_without_matches_raises_value_error(manager: Any, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="filtro de tablas"):
        GraphvizRelationshipGraphExt(manager).generate_all_tables_graphs_ext(
            tmp_path / "out", format="svg", table_filter=TableFilter.from_patterns(include="nada_*")
        )


def test_progress_total_is_the_filtered_count(manager: Any, tmp_path: Path) -> None:
    events: list[ProgressEvent] = []
    GraphvizRelationshipGraphExt(manager).generate_all_tables_graphs_ext(
        tmp_path / "out", format="svg", on_progress=events.append, table_filter=TableFilter.from_patterns("mvg_*")
    )

    assert [(e.current, e.total) for e in events] == [(step, 3) for step in range(4)]


def test_count_graph_tables(manager: Any) -> None:
    gen = GraphvizRelationshipGraphExt(manager)

    assert gen.count_graph_tables() == 4  # lonely no tiene relaciones
    assert gen.count_graph_tables(skip_tables_without_relations=False) == 5
    assert gen.count_graph_tables(TableFilter.from_patterns(include="mvg_*")) == 3
    assert gen.count_graph_tables(TableFilter.from_patterns(include="nada_*")) == 0


def test_batched_output_is_identical_to_one_graph_at_a_time(manager: Any, tmp_path: Path) -> None:
    gen = GraphvizRelationshipGraphExt(manager, render_workers=2)
    gen.generate_all_tables_graphs_ext(tmp_path / "batch", format="svg")

    serial = GraphvizRelationshipGraphExt(manager)
    for table in ("customers", "mvg_orders", "mvg_lines", "mvg_lines_copy"):
        serial.generate_graphviz_graph_paginated_ext(table, tmp_path / "serial", format="svg")

    assert _svgs(tmp_path / "batch") == _svgs(tmp_path / "serial")
    assert gen._prefetched == {}  # no retiene los bytes de la última tanda


def test_renders_in_chunks_and_cancels_between_them(
    manager: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "_TABLES_PER_CHUNK_PER_WORKER", 1)
    gen = GraphvizRelationshipGraphExt(manager, render_workers=2)  # tandas de 2 tablas
    chunks: list[list[str]] = []
    original = gen.prefetch

    def spy(render: Any, table_names: Any) -> int:
        chunks.append(list(table_names))
        return original(render, table_names)

    monkeypatch.setattr(gen, "prefetch", spy)
    token = CancellationToken()

    def cancel_after_second(event: ProgressEvent) -> None:
        if event.current == 2:
            token.cancel()

    with pytest.raises(OperationCancelledError):
        gen.generate_all_tables_graphs_ext(
            tmp_path / "out", format="svg", on_progress=cancel_after_second, cancel_token=token
        )

    assert len(chunks) == 1 and len(chunks[0]) == 2  # la segunda tanda no llega a precargarse
    assert len(list((tmp_path / "out").glob("*.svg"))) == 2


def test_dot_failure_in_a_chunk_is_stored_as_that_table_error(
    manager: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gen = GraphvizRelationshipGraphExt(manager)
    original = gen._pipe_graph_bytes

    def failing(dot: Any, format: str, table_name: str) -> bytes:
        if table_name == "mvg_lines" and gen._captured is None:
            raise RuntimeError("dot roto")
        return original(dot, format, table_name)

    monkeypatch.setattr(gen, "_pipe_graph_bytes", failing)
    results = gen.generate_all_tables_graphs_ext(tmp_path / "out", format="svg")

    assert results["mvg_lines"]["status"] == "error"
    assert {name for name, result in results.items() if result["status"] == "success"} == {
        "customers",
        "mvg_orders",
        "mvg_lines_copy",
    }


def test_matplotlib_generate_all_accepts_table_filter(
    manager: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("matplotlib")
    from util_bbdd.analysis.matplotlib_graph import MatplotlibRelationshipGraph

    gen = MatplotlibRelationshipGraph(manager)
    monkeypatch.setattr(gen, "generate_matplotlib_graph_paginated", lambda table_name, **_: [])

    results = gen.generate_all_tables_graphs(tmp_path, table_filter=TableFilter.from_patterns(include="mvg_o*"))

    assert set(results) == {"mvg_orders"}
