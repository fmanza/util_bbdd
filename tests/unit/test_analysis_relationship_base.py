"""Unit tests for relationship graph base behavior."""

from pathlib import Path
from typing import cast

from _catalog_fakes import FakeCatalogManager, FkRow, build_catalog

from util_bbdd.analysis.base import (
    DatabaseRelationshipGraphBase,
    GraphDocument,
    GraphEdge,
    GraphLevel,
    GraphNode,
    HiddenLevelsSummary,
    LevelDirection,
    TableRelation,
)
from util_bbdd.managers import SyncDatabaseManager


class _FakeDbManager(FakeCatalogManager):
    def __init__(self, db_type: str, tables: list[str], fk_by_table: dict[str, list[FkRow]]) -> None:
        super().__init__(db_type, data=build_catalog(tables=tables, fk_by_table=fk_by_table))


def test_analyze_table_relations_includes_outgoing_and_incoming_non_mariadb() -> None:
    manager = _FakeDbManager(
        db_type="postgresql",
        tables=["users", "orders", "companies"],
        fk_by_table={
            "users": [("fk_users_company", "company_id", "companies", "id")],
            "orders": [("fk_orders_user", "user_id", "users", "id")],
            "companies": [],
        },
    )
    graph = DatabaseRelationshipGraphBase(cast(SyncDatabaseManager, manager))

    relations = graph.analyze_table_relations("users")

    summary = {(r.source_table, r.target_table, r.constraint_name) for r in relations}
    assert len(relations) == 2
    assert summary == {
        ("users", "companies", "fk_users_company"),
        ("orders", "users", "fk_orders_user"),
    }
    assert graph.tables == {"users", "orders", "companies"}
    assert DatabaseRelationshipGraphBase.__module__ == "util_bbdd.analysis.base"


def test_clear_cache_resets_graph_document_and_parent_index_and_visual_type_caches() -> None:
    """MGR-04 (AUDIT_CODE 2026-09-22): las cachés internas del grafo no tenían ningún
    método de invalidación propio y no se enteraban de manager.clear_cache()."""
    manager = _FakeDbManager(
        db_type="postgresql",
        tables=["users", "orders"],
        fk_by_table={
            "users": [],
            "orders": [("fk_orders_user", "user_id", "users", "id")],
        },
    )
    graph = DatabaseRelationshipGraphBase(cast(SyncDatabaseManager, manager))

    graph.analyze_table_relations("orders")
    graph._incoming_relations("users")
    graph._classify_table_visual_type(context="test_db", table_name="orders")

    assert graph._graph_document_cache_by_context
    assert graph._parent_relations_index_by_context
    assert graph._table_visual_type_cache_by_context

    graph.clear_cache()

    assert graph._graph_document_cache_by_context == {}
    assert graph._parent_relations_index_by_context == {}
    assert graph._table_visual_type_cache_by_context == {}


def test_split_relations_for_visualization_keeps_order_and_balances_chunks() -> None:
    graph = DatabaseRelationshipGraphBase(cast(SyncDatabaseManager, _FakeDbManager("postgresql", [], {})))
    relations = [TableRelation("t0", f"t{idx}", f"fk_{idx}", "id", "id") for idx in range(11)]

    chunks = graph._split_relations_for_visualization(relations, max_subnodes=10)
    merged = [item for chunk in chunks for item in chunk]

    assert [len(chunk) for chunk in chunks] == [6, 5]
    assert merged == relations


def test_split_relations_keeps_the_columns_of_a_composite_foreign_key_together() -> None:
    graph = DatabaseRelationshipGraphBase(cast(SyncDatabaseManager, _FakeDbManager("postgresql", [], {})))
    composite = [TableRelation("t", "p", "fk_p", column, column) for column in "abc"]
    single = TableRelation("t", "q", "fk_q", "q", "id")

    assert graph._split_relations_for_visualization([*composite, single], max_subnodes=2) == [composite, [single]]
    assert graph._split_relations_for_visualization([single, *composite], max_subnodes=2) == [[single], composite]


def test_split_relations_accepts_a_maximum_below_one() -> None:
    graph = DatabaseRelationshipGraphBase(cast(SyncDatabaseManager, _FakeDbManager("postgresql", [], {})))
    relations = [TableRelation("t0", f"t{idx}", f"fk_{idx}", "id", "id") for idx in range(2)]

    assert graph._split_relations_for_visualization(relations, max_subnodes=0) == [[relations[0]], [relations[1]]]


def test_generate_relationship_report_returns_expected_counts_and_metadata() -> None:
    manager = _FakeDbManager(
        db_type="postgresql",
        tables=["users", "orders", "companies"],
        fk_by_table={
            "users": [("fk_users_company", "company_id", "companies", "id")],
            "orders": [("fk_orders_user", "user_id", "users", "id")],
            "companies": [],
        },
    )
    graph = DatabaseRelationshipGraphBase(cast(SyncDatabaseManager, manager))

    report = graph.generate_relationship_report("users")

    assert report["table_name"] == "users"
    assert report["database_type"] == "postgresql"
    assert report["total_relations"] == 2
    assert report["outgoing_relations"]["count"] == 1
    assert report["incoming_relations"]["count"] == 1
    assert set(report["related_tables"]) == {"orders", "companies"}


def test_build_subset_document_filters_relations_preserving_document_metadata() -> None:
    graph = DatabaseRelationshipGraphBase(cast(SyncDatabaseManager, _FakeDbManager("postgresql", [], {})))
    rel_users_orders = TableRelation("users", "orders", "fk_orders_users", "user_id", "id")
    rel_orders_items = TableRelation("orders", "items", "fk_items_orders", "order_id", "id")
    edge_users_orders = GraphEdge(relation=rel_users_orders, depth=1, direction=LevelDirection.OUTGOING)
    edge_orders_items = GraphEdge(relation=rel_orders_items, depth=2, direction=LevelDirection.OUTGOING)
    document = GraphDocument(
        root_table="users",
        nodes={
            "users": GraphNode(table_name="users", is_root=True),
            "orders": GraphNode(table_name="orders"),
            "items": GraphNode(table_name="items"),
        },
        levels=[
            GraphLevel(
                depth=1, direction=LevelDirection.OUTGOING, edges=[edge_users_orders], tables={"users", "orders"}
            ),
            GraphLevel(
                depth=2, direction=LevelDirection.OUTGOING, edges=[edge_orders_items], tables={"orders", "items"}
            ),
        ],
        edges=[edge_users_orders, edge_orders_items],
        relations=[rel_users_orders, rel_orders_items],
        tables={"users", "orders", "items"},
        max_depth=2,
        direction=LevelDirection.OUTGOING,
        hidden_levels=HiddenLevelsSummary(incoming_hidden_levels=0, outgoing_hidden_levels=1),
        total_incoming_levels=0,
        total_outgoing_levels=3,
    )

    subset = graph._build_subset_document(document, [rel_users_orders])

    assert subset.relations == [rel_users_orders]
    assert subset.edges == [edge_users_orders]
    assert subset.tables == {"users", "orders"}
    assert set(subset.nodes) == {"users", "orders"}
    assert subset.max_depth == 2
    assert subset.hidden_levels.outgoing_hidden_levels == 1
    assert subset.total_outgoing_levels == 3


def test_generate_all_tables_batch_registers_success_and_error() -> None:
    graph = DatabaseRelationshipGraphBase(cast(SyncDatabaseManager, _FakeDbManager("postgresql", [], {})))

    def _generate_for_table(table_name: str) -> list[Path]:
        if table_name == "broken":
            raise RuntimeError("boom")
        return [Path(f"{table_name}.png")]

    results = graph._generate_all_tables_batch(
        table_names=["users", "broken"],
        skip_tables_without_relations=False,
        max_depth=None,
        direction=None,
        generate_for_table=_generate_for_table,
        error_prefix="Error batch para tabla",
    )

    assert results["users"]["status"] == "success"
    assert results["users"]["files"] == ["users.png"]
    assert results["users"]["count"] == 1
    assert results["broken"]["status"] == "error"
    assert results["broken"]["error"] == "boom"
    assert results["broken"]["files"] == []
