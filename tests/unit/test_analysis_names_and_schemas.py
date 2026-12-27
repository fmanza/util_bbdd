"""Grafos: tablas de otro schema, otras mayúsculas, ficheros que coinciden y coste de los niveles (10.8.0)."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path
from typing import Any

import pytest

from util_bbdd.analysis.base import DatabaseRelationshipGraphBase, LevelDirection, TableVisualType
from util_bbdd.analysis.graphviz_ext import GRAPHVIZ_AVAILABLE, GraphvizRelationshipGraphExt
from util_bbdd.analysis.mermaid_er import MermaidRelationshipGraph
from util_bbdd.metadata.model import ALL_KINDS, ColumnMeta, ForeignKeyMeta, Kind, SchemaSnapshot, TableMeta

pytestmark = pytest.mark.unit


class _Source:
    """Catálogo en memoria del schema ``ventas``."""

    db_type = "postgresql"

    def __init__(self, tables: Collection[str], foreign_keys: Collection[ForeignKeyMeta]) -> None:
        self._data: dict[Kind, tuple[Any, ...]] = {
            Kind.TABLES: tuple(TableMeta(name) for name in tables),
            Kind.COLUMNS: tuple(ColumnMeta(name, "id", 1, "integer", "integer", False) for name in tables),
            Kind.FOREIGN_KEYS: tuple(foreign_keys),
        }

    def get_query_context_database(self) -> str:
        return "ventas"

    def get_schema_metadata(self, schema: str | None = None, *, kinds: Collection[Kind] = ALL_KINDS) -> SchemaSnapshot:
        return SchemaSnapshot(self.db_type, "ventas", {kind: self._data.get(kind, ()) for kind in kinds})


def _fk(table: str, ref_table: str, name: str = "", column: str = "ref_id", schema: str = "ventas") -> ForeignKeyMeta:
    return ForeignKeyMeta(table, name or f"fk_{table}_{ref_table}", (column,), schema, ref_table, ("id",))


def _other_schema() -> _Source:
    return _Source(["clientes", "pedidos"], [_fk("pedidos", "clientes", schema="archivo")])


def test_a_foreign_key_to_another_schema_does_not_point_to_the_local_table() -> None:
    graph = DatabaseRelationshipGraphBase(_other_schema())

    assert [r.target_table for r in graph.analyze_table_relations("pedidos")] == ["archivo.clientes"]
    assert graph.analyze_table_relations("clientes") == []


def test_a_foreign_key_to_the_same_name_in_another_schema_is_not_a_hierarchy() -> None:
    source = _Source(["nodos"], [_fk("nodos", "nodos", schema="archivo")])
    graph = DatabaseRelationshipGraphBase(source)

    assert graph.build_graph_document("nodos").nodes["nodos"].visual_type is not TableVisualType.HIERARCHY
    assert MermaidRelationshipGraph(source).render_er("nodos").blocks[0].count('"archivo.nodos"') == 1


def test_a_root_with_other_case_keeps_its_incoming_relations() -> None:
    graph = DatabaseRelationshipGraphBase(_Source(["Clientes", "Pedidos"], [_fk("Pedidos", "Clientes")]))

    document = graph.build_graph_document("CLIENTES")

    assert document.root_table == "Clientes"
    assert [r.source_table for r in document.relations] == ["Pedidos"]
    report = graph.generate_relationship_report("clientes")
    assert (report["table_name"], report["incoming_relations"]["count"]) == ("Clientes", 1)


def test_a_table_without_relations_does_not_take_those_of_its_namesake() -> None:
    graph = DatabaseRelationshipGraphBase(_Source(["Clientes", "clientes", "Pedidos"], [_fk("Pedidos", "Clientes")]))

    assert graph.build_graph_document("clientes").relations == []
    assert len(graph.build_graph_document("Clientes").relations) == 1


def test_an_ambiguous_name_is_not_guessed() -> None:
    source = _Source(["Clientes", "clientes", "P"], [_fk("P", "Clientes"), _fk("P", "clientes", column="b")])

    assert DatabaseRelationshipGraphBase(source).build_graph_document("CLIENTES").relations == []


def test_total_levels_do_not_rebuild_the_relations_of_each_table(monkeypatch: pytest.MonkeyPatch) -> None:
    names = [f"t{i}" for i in range(30)]
    graph = DatabaseRelationshipGraphBase(
        _Source(names, [_fk(child, parent) for child, parent in zip(names[1:], names, strict=False)])
    )
    asked: list[tuple[str, LevelDirection]] = []
    direct = graph._get_direct_relations

    def counted(table_name: str, direction: LevelDirection) -> Any:
        asked.append((table_name, direction))
        return direct(table_name, direction)

    monkeypatch.setattr(graph, "_get_direct_relations", counted)
    documents = [graph.build_graph_document(name) for name in names]

    assert [d.total_outgoing_levels for d in documents] == list(range(30))
    assert [d.total_incoming_levels for d in documents] == list(range(29, -1, -1))
    assert len(asked) <= 30 * 6  # antes, una petición por cada tabla alcanzable desde cada tabla: más de 900


def test_a_cycle_counts_its_levels_once() -> None:
    source = _Source(["a", "b"], [_fk("a", "b"), _fk("b", "a")])

    assert DatabaseRelationshipGraphBase(source).build_graph_document("a").total_outgoing_levels == 2


SAME_FILE = _Source(["users", "_users", "roles"], [_fk("users", "roles"), _fk("_users", "roles")])


@pytest.mark.skipif(not GRAPHVIZ_AVAILABLE, reason="sin el paquete graphviz")
def test_graphviz_files_of_two_tables_with_the_same_safe_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    graph = GraphvizRelationshipGraphExt(SAME_FILE)
    monkeypatch.setattr(graph, "_pipe_graph_bytes", lambda **kwargs: kwargs["table_name"].encode())

    written: dict[str, list[Path]] = {}
    for name in ("users", "_users", "roles"):
        levels = graph.generate_graphviz_level_graphs_ext(name, output_dir=tmp_path, format="svg")
        written[name] = [
            *graph.generate_graphviz_graph_paginated_ext(name, output_dir=tmp_path, format="svg"),
            *(item["path"] for key in ("outgoing", "incoming") for item in levels[key]),
        ]

    assert not set(written["users"]) & set(written["_users"])
    assert all(path.read_bytes() == name.encode() for name, paths in written.items() for path in paths)
    assert [path.name for path in written["roles"]] == [
        "graphviz_ext_roles.svg",
        "graphviz_ext_roles_incoming_level1.svg",
    ]


def test_matplotlib_files_and_labels(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("matplotlib")
    networkx = pytest.importorskip("networkx")
    from util_bbdd.analysis.matplotlib_graph import MatplotlibRelationshipGraph

    labels: list[dict[tuple[str, str], str]] = []
    draw = networkx.draw_networkx_edge_labels
    monkeypatch.setattr(
        networkx,
        "draw_networkx_edge_labels",
        lambda graph, pos, edge_labels, **kw: labels.append(edge_labels) or draw(graph, pos, edge_labels, **kw),
    )
    source = _Source(
        ["users", "_users", "viajes"],
        [_fk("viajes", "users", "fk_o", "origen"), _fk("viajes", "users", "fk_d", "destino")],
    )
    graph = MatplotlibRelationshipGraph(source)

    files = [
        path
        for name in ("users", "_users", "viajes")
        for path in graph.generate_matplotlib_graph_paginated(name, output_dir=tmp_path)
    ]

    assert len(set(files)) == 3
    drawn = labels[-1][("viajes", "users")]
    assert "origen → id" in drawn and "destino → id" in drawn


def test_a_table_without_relations_asked_with_other_case_has_its_own_name() -> None:
    graph = DatabaseRelationshipGraphBase(_Source(["Audit", "a", "b"], [_fk("a", "b")]))
    assert list(graph.build_graph_document("AUDIT").nodes) == ["Audit"]
