"""Grafo de dependencias FK y orden de carga (topológico, por niveles y ciclos) del volcado.

Separado de ``orchestrator`` (R10a del refactor de reutilización 2026-09-26) sin cambios de comportamiento;
``DumpOrchestrator`` conserva los métodos estáticos (``_topological_sort``…) como delegados.
"""

from __future__ import annotations

import logging

from collections import deque
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from sqlalchemy import Inspector
from sqlalchemy.exc import SQLAlchemyError

from util_bbdd.metadata.reflection import prefetch_table_metadata

# Mismo logger que antes de separar este código de ``orchestrator`` (R10a): los registros no cambian de nombre.
_log = logging.getLogger("util_bbdd.dump.orchestrator")

#: ``[(hija, referenciada, si la hija es del schema destino)]`` de las FK hacia el schema destino, consultadas al pedirlas.
type FkEdges = Callable[[], list[tuple[str, str, bool]]]


def build_fk_graph(
    tables: list[str],
    inspector: Inspector,
    schema: str | None,
) -> tuple[dict[str, set[str]], dict[str, int]]:
    """Construye el grafo de dependencias FK entre las tablas dadas."""
    tables_set = set(tables)
    # dependents[A] = {B} → B depende de A (A debe cargarse antes que B)
    dependents: dict[str, set[str]] = {t: set() for t in tables}
    in_degree: dict[str, int] = dict.fromkeys(tables, 0)

    for table, refs in referred_tables(tables, inspector, schema).items():
        for referred in refs:
            if referred and referred != table and referred in tables_set and table not in dependents[referred]:
                dependents[referred].add(table)
                in_degree[table] += 1

    return dependents, in_degree


def referred_tables(tables: list[str], inspector: Inspector, schema: str | None) -> dict[str, list[str]]:
    """Tabla → tablas referidas por sus FK (una por FK). Las tablas cuya introspección falla no aparecen.

    Una tabla de otro schema va como ``schema.tabla`` (10.8.0): sin él se confundía con la del mismo nombre en este.

    Las FK se leen por lotes con ``metadata.reflection`` (ADR-003, D2): una consulta por schema en PostgreSQL, Oracle,
    SQL Server y MySQL/MariaDB (Q9 de la performance-audit de dump 2026-09-26: en SQL Server ``get_foreign_keys`` era
    el 61 % de un volcado de 200 tablas pequeñas). Lo que no se precargue (p. ej. un nombre dado con otro case) se lee
    tabla a tabla.
    """
    meta = prefetch_table_metadata(inspector, schema, tables, kinds=["fks"])
    referred: dict[str, list[str]] = {}
    for table in tables:
        try:
            fks = meta.get("fks", table)
        except SQLAlchemyError:
            continue
        referred[table] = [_referred_name(fk, inspector, schema) for fk in fks]
    return referred


def _referred_name(fk: Any, inspector: Inspector, schema: str | None) -> str:
    """Tabla a la que apunta ``fk``; con su schema si no es el que se lee."""
    name: str = fk.get("referred_table") or ""
    default = inspector.default_schema_name
    here = schema or default
    there = fk.get("referred_schema")
    if there is None and inspector.dialect.name == "postgresql":
        there = default  # sin schema: el de la ruta de búsqueda, que puede no ser el que se lee
    if not name or not isinstance(there, str) or not isinstance(here, str) or there.lower() == here.lower():
        return name
    return f"{there}.{name}"


def topological_levels(
    tables: list[str],
    inspector: Inspector,
    schema: str | None,
) -> list[list[str]]:
    """Agrupa las tablas en niveles topológicos FK (Kahn por profundidad).

    Cada nivel contiene tablas mutuamente independientes (sin FK entre ellas),
    cargables concurrentemente. Las tablas en ciclos FK se excluyen (no aparecen
    en ningún nivel). Dentro de cada nivel el orden es alfabético (determinista).
    """
    dependents, in_degree = build_fk_graph(tables, inspector, schema)
    levels: list[list[str]] = []
    seen: set[str] = set()
    current: list[str] = sorted(t for t in tables if in_degree[t] == 0)

    while current:
        levels.append(current)
        seen.update(current)
        nxt: set[str] = set()
        for node in current:
            for dep in dependents[node]:
                in_degree[dep] -= 1
                if in_degree[dep] == 0:
                    nxt.add(dep)
        current = sorted(nxt)

    return levels


def topological_sort(
    tables: list[str],
    inspector: Inspector,
    schema: str | None,
) -> tuple[list[str], list[list[str]]]:
    """Ordena tablas respetando dependencias FK usando el algoritmo de Kahn.

    Returns:
        (ordered_tables, cycles) — los ciclos van al final de ``ordered_tables``, cada uno antes que las tablas que
        dependen de él, y se listan en ``cycles``.
    """
    dependents, in_degree = build_fk_graph(tables, inspector, schema)

    queue: deque[str] = deque(t for t in tables if in_degree[t] == 0)
    ordered: list[str] = []

    while queue:
        node = queue.popleft()
        ordered.append(node)
        for dep in sorted(dependents[node]):
            in_degree[dep] -= 1
            if in_degree[dep] == 0:
                queue.append(dep)

    done = set(ordered)
    rest = [t for t in tables if t not in done]
    if not rest:
        return ordered, []
    # Lo que queda no es todo de un ciclo: también están las tablas que dependen de uno, que van detrás (11.2.0)
    groups = _load_groups(rest, dependents)
    return ordered + [t for group in groups for t in group], [group for group in groups if len(group) > 1]


def _load_groups(tables: list[str], dependents: dict[str, set[str]]) -> list[list[str]]:
    """``tables`` en orden de carga: cada ciclo de FK es un grupo y una tabla sin ciclo, un grupo de una."""
    number = {table: str(i) for i, table in enumerate(tables)}  # ``cycle_groups`` no distingue mayúsculas
    edges = [(number[child], number[parent]) for parent in tables for child in dependents[parent] if child in number]
    group_of: dict[str, int] = {}
    groups = [[tables[int(n)] for n in group] for group in cycle_groups(list(number.values()), edges)]
    for i, group in enumerate(groups):
        group_of.update(dict.fromkeys(group, i))
    waits: list[set[int]] = [set() for _ in groups]
    for parent in tables:
        for child in dependents[parent]:
            if child in group_of and group_of[child] != group_of[parent]:
                waits[group_of[child]].add(group_of[parent])
    ordered: list[int] = []
    pending = list(range(len(groups)))
    while pending:
        loaded = set(ordered)
        ready = [i for i in pending if waits[i] <= loaded]
        ordered += ready
        pending = [i for i in pending if i not in set(ready)]
    return [groups[i] for i in ordered]


def cycle_groups(tables: Sequence[str], edges: Iterable[tuple[str, str]]) -> list[list[str]]:
    """Agrupa ``tables`` con las que forman un ciclo de FK con ella (componentes fuertemente conexas, Kosaraju).

    ``edges``: ``(hija, referenciada)`` en minúsculas. Cada grupo va donde estaba su última tabla: si las hijas iban
    delante, siguen delante de los grupos a los que apuntan. Una tabla sin ciclo es un grupo de una.
    """
    names = {t.lower(): t for t in tables}
    children: dict[str, list[str]] = {name: [] for name in names}
    parents: dict[str, list[str]] = {name: [] for name in names}
    for child, parent in edges:
        if child != parent and child in names and parent in names:
            children[parent].append(child)
            parents[child].append(parent)
    finished: list[str] = []
    seen: set[str] = set()
    for start in names:
        stack = [(start, False)]
        while stack:
            name, expanded = stack.pop()
            if expanded:
                finished.append(name)
            elif name not in seen:
                seen.add(name)
                stack.append((name, True))
                stack.extend((child, False) for child in children[name])
    group_of: dict[str, str] = {}
    for start in reversed(finished):
        pending = [start]
        while pending:
            name = pending.pop()
            if name not in group_of:
                group_of[name] = start
                pending.extend(parents[name])
    groups: dict[str, list[str]] = {}
    for name in names:
        group = groups.pop(group_of[name], [])
        groups[group_of[name]] = [*group, names[name]]
    return list(groups.values())


def outside_children(tables: Sequence[str], fk_edges: FkEdges) -> dict[str, list[str]]:
    """Tablas de ``tables`` (destino) con hijas por FK que no están entre ellas: ``{tabla: [hijas]}`` (D-4, 9.6.0)."""
    inside = {t.lower() for t in tables}
    found: dict[str, list[str]] = {}
    for child, parent, same_schema in fk_edges():
        if parent.lower() in inside and not (same_schema and child.split(".")[-1].lower() in inside):
            found.setdefault(parent.lower(), []).append(child)
    return {t: sorted(found[t.lower()]) for t in tables if t.lower() in found}
