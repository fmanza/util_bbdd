"""Acciones en cascada que SQL Server no admite: las que llegan más de una vez a la misma tabla (error 1785, 11.2.0)."""

from __future__ import annotations

from collections import defaultdict
from typing import NamedTuple

from ..ir.models import CanonicalTable, MigrationWarning

_ACTIONS = frozenset({"CASCADE", "SET NULL", "SET DEFAULT"})
_NO_ACTION = "NO ACTION"


class _Edge(NamedTuple):
    """Acciones de una FK sobre la tabla ``child`` al cambiar la tabla que referencia."""

    child: str
    on_delete: str
    on_update: str


class _Cascades:
    """Cascadas aceptadas hasta ahora, por tabla referenciada."""

    def __init__(self) -> None:
        self._children: defaultdict[str, list[_Edge]] = defaultdict(list)
        self._parents: defaultdict[str, set[str]] = defaultdict(set)

    def add(self, parent: str, edge: _Edge) -> tuple[str, str] | None:
        """Añade ``edge``; si SQL Server la rechazaría, no la añade y devuelve ``(tabla inicial, tabla repetida)``."""
        self._children[parent].append(edge)
        for root in self._ancestors(parent):
            for deleting in (True, False):
                repeated = self._repeated(root, deleting)
                if repeated is not None:
                    self._children[parent].pop()
                    return root, repeated
        self._parents[edge.child].add(parent)
        return None

    def _ancestors(self, table: str) -> list[str]:
        """``table`` y las tablas desde las que una cascada puede llegar a ella."""
        found, pending = {table: None}, [table]
        while pending:
            for parent in sorted(self._parents[pending.pop()]):
                if parent not in found:
                    found[parent] = None
                    pending.append(parent)
        return list(found)

    def _repeated(self, root: str, deleting: bool) -> str | None:
        """Primera tabla a la que se llega dos veces al borrar (o cambiar la clave de) una fila de ``root``.

        ``ON DELETE CASCADE`` borra en la hija; ``SET NULL`` y ``SET DEFAULT`` la modifican, y desde ahí siguen las
        acciones ``ON UPDATE``. Es la regla que aplica SQL Server 2022 (comparada con él en 1500 grafos al azar).
        """
        seen, pending = {root}, [(root, deleting)]
        while pending:
            table, deleted = pending.pop()
            for edge in self._children.get(table, ()):
                action = edge.on_delete if deleted else edge.on_update
                if action == _NO_ACTION:
                    continue
                if edge.child in seen:
                    return edge.child
                seen.add(edge.child)
                pending.append((edge.child, deleted and action == "CASCADE"))
        return None


def drop_repeated_cascades(tables: list[CanonicalTable]) -> None:
    """Quita de las FK de ``tables`` las acciones que SQL Server rechazaría y avisa de cada una en su tabla.

    Se recorren en orden: se queda la primera y se quita la que cierra el ciclo o repite una tabla. Antes, el motor
    rechazaba la tabla a mitad de ``execute()``. Como en Oracle, la FK se crea sin esa cláusula.

    Args:
        tables: Tablas del plan, ya transformadas (se modifican en el sitio).
    """
    names = {table.name.casefold(): table.original_name for table in tables}
    cascades = _Cascades()
    for table in tables:
        for fk in table.foreign_keys:
            child, parent = table.name.casefold(), fk.ref_table.casefold()
            names.setdefault(parent, fk.ref_table)
            on_delete, on_update = ((action or "").strip().upper() for action in (fk.on_delete, fk.on_update))
            if on_delete in _ACTIONS:
                conflict = cascades.add(parent, _Edge(child, on_delete, _NO_ACTION))
                if conflict is not None:
                    root, repeated = (names[name] for name in conflict)
                    fk.on_delete = _NO_ACTION
                    table.warnings.append(
                        MigrationWarning(
                            table=table.original_name,
                            column=None,
                            category="FOREIGN_KEY",
                            target_type="FK (ON DELETE ignorado)",
                            code="FK_ON_DELETE_IGNORED",
                            message=(
                                f"FK '{fk.name}' de '{table.original_name}' a '{names[parent]}': SQL Server no admite "
                                f"ON DELETE {on_delete} porque la cascada que empieza en '{root}' llegaría más de una vez "
                                f"a '{repeated}' (error 1785); la cláusula será omitida y el destino rechazará borrar "
                                "una fila que tenga hijas"
                            ),
                            severity="WARNING",
                        )
                    )
            if on_update in _ACTIONS:
                conflict = cascades.add(parent, _Edge(child, _NO_ACTION, on_update))
                if conflict is not None:
                    root, repeated = (names[name] for name in conflict)
                    fk.on_update = _NO_ACTION
                    table.warnings.append(
                        MigrationWarning(
                            table=table.original_name,
                            column=None,
                            category="FOREIGN_KEY",
                            target_type="FK (ON UPDATE ignorado)",
                            code="FK_ON_UPDATE_IGNORED",
                            message=(
                                f"FK '{fk.name}' de '{table.original_name}' a '{names[parent]}': SQL Server no admite "
                                f"ON UPDATE {on_update} porque la cascada que empieza en '{root}' llegaría más de una vez "
                                f"a '{repeated}' (error 1785); la cláusula será omitida y el destino rechazará cambiar "
                                "una clave que tenga hijas"
                            ),
                            severity="WARNING",
                        )
                    )


__all__: list[str] = ["drop_repeated_cascades"]
