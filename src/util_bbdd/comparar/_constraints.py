"""Comparación de restricciones de tabla: ``CHECK`` y orden de la clave primaria (9.8.0)."""

from __future__ import annotations

import re

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ._columns import is_unread
from ._ddl import DdlNormalizer
from .models import ConstraintDiff

if TYPE_CHECKING:
    from collections.abc import Sequence

    from ._sides import Side

#: Nombres de CHECK que pone el motor; los de PostgreSQL y MySQL empiezan por el de la tabla.
_GENERATED = re.compile(r"^(?:SYS_C\d+|CONSTRAINT_\d+|CK__.+__[0-9A-F]{8})$", re.IGNORECASE)
_GENERATED_TAIL = re.compile(r"_(?:check\d*|chk_\d+)$", re.IGNORECASE)


@dataclass(frozen=True)
class _Check:
    name: str
    #: Condición entre paréntesis, con lo que la acompañe (``NOT VALID``).
    definition: str
    generated: bool
    #: CHECK de columna de MariaDB: se llama como ella y forma parte de su definición.
    column: str = ""
    engine: str = ""
    #: ``definition`` sin schema, para comparar.
    bare: str = ""

    @property
    def unread(self) -> bool:
        return is_unread(self.definition)

    @property
    def normalized(self) -> str:
        return DdlNormalizer.normalize_for_comparison(self.bare, same_engine=True, engine=self.engine)


def _checks(side: Side, table: str, column_names: Sequence[str]) -> list[_Check]:
    columns = {c.lower(): c for c in column_names}
    result: list[_Check] = []
    for check in side.checks(table):
        text = side.written(check.expression.strip())
        definition = text[len("CHECK ") :] if side.engine == "postgresql" and text.startswith("CHECK ") else f"({text})"
        column = columns.get(check.name.lower(), "") if side.engine == "mariadb" else ""
        generated = (
            not check.name
            or bool(column)
            or bool(_GENERATED.match(check.name))
            or (check.name.lower().startswith(table.lower() + "_") and bool(_GENERATED_TAIL.search(check.name)))
        )
        result.append(_Check(check.name, definition, generated, column, side.engine, side.bare(definition)))
    return result


def column_checks(side: Side, table: str, column_names: Sequence[str]) -> dict[str, str]:
    """``{columna: (condición)}`` de los CHECK de columna de MariaDB, por nombre en minúsculas."""
    return {c.column.lower(): c.definition for c in _checks(side, table, column_names) if c.column}


def _is_json_check(check: _Check) -> bool:
    """El ``json_valid(col)`` con el que MariaDB implementa el tipo JSON: no es una restricción del usuario."""
    return bool(check.column) and check.definition.lower().startswith("(json_valid(")


def compare_checks(
    source: Side, target: Side, source_table: str, target_table: str, columns: tuple[Sequence[str], Sequence[str]]
) -> tuple[list[ConstraintDiff], bool, list[str]]:
    """Diferencias de ``CHECK`` de una tabla.

    En el mismo motor se compara la condición tal como la guarda el catálogo. Entre motores distintos, solo si existe:
    por nombre o, si lo puso el motor, por cuántos hay. Una condición que el catálogo no deja leer no se compara.

    Returns:
        (diferencias, si había condiciones emparejadas entre motores distintos y sin comparar, nombres de los que no se
        han comparado porque su condición no se puede leer).
    """
    same_engine = source.engine == target.engine
    left, right = _checks(source, source_table, columns[0]), _checks(target, target_table, columns[1])
    if not same_engine:
        left = [c for c in left if not _is_json_check(c)]
        right = [c for c in right if not _is_json_check(c)]
    pairs = _pair(left, right, same_engine=same_engine)
    diffs = [
        ConstraintDiff(s.name, source_table, "CHECK", "modified", s.definition, t.definition, s.column or t.column)
        for s, t in pairs
        if same_engine and not (s.unread or t.unread) and s.normalized != t.normalized
    ]
    blind = [(s, t) for s, t in pairs if same_engine and (s.unread or t.unread)]
    unread = [s.name or t.name for s, t in blind]
    paired_left, paired_right = {id(s) for s, _ in pairs}, {id(t) for _, t in pairs}
    if any(s.generated and t.generated for s, t in blind):
        # Emparejados solo por cuántos hay: si sobra alguno, no se sabe cuál es, y quitarlo podría borrar otro
        extra = [c for c in left if c.generated and id(c) not in paired_left]
        extra += [c for c in right if c.generated and id(c) not in paired_right]
        unread += [c.name for c in extra]
        paired_left |= {id(c) for c in extra}
        paired_right |= {id(c) for c in extra}
    added = [
        ConstraintDiff(c.name, source_table, "CHECK", "added", c.definition, column_name=c.column)
        for c in left
        if id(c) not in paired_left
    ]
    removed = [
        ConstraintDiff(c.name, source_table, "CHECK", "removed", target_definition=c.definition, column_name=c.column)
        for c in right
        if id(c) not in paired_right
    ]
    return [*added, *removed, *diffs], bool(pairs) and not same_engine, unread


def _pair(left: list[_Check], right: list[_Check], *, same_engine: bool) -> list[tuple[_Check, _Check]]:
    """Empareja primero los de nombre generado con la misma condición y después por nombre."""
    pairs: list[tuple[_Check, _Check]] = []
    free_left, free_right = list(left), list(right)

    def take(matches: object) -> None:
        for s in list(free_left):
            t = next((t for t in free_right if matches(s, t)), None)  # type: ignore[operator]
            if t is not None:
                pairs.append((s, t))
                free_left.remove(s)
                free_right.remove(t)

    if same_engine:
        take(lambda s, t: s.generated and t.generated and s.normalized == t.normalized and s.column == t.column)
        take(lambda s, t: s.name != "" and s.name == t.name)
        take(lambda s, t: s.name != "" and s.name.lower() == t.name.lower())
        take(lambda s, t: s.generated and t.generated and s.column == t.column and (s.unread or t.unread))
    else:
        take(lambda s, t: not s.generated and s.name.lower() == t.name.lower())
        take(lambda s, t: s.generated and t.generated)
    return pairs


def compare_primary_key_order(table: str, source_pk: Sequence[str], target_pk: Sequence[str]) -> list[ConstraintDiff]:
    """Misma clave primaria con las columnas en otro orden (si cambian las columnas, lo dice cada ``ColumnDiff``)."""
    left, right = [c.lower() for c in source_pk], [c.lower() for c in target_pk]
    if left == right or sorted(left) != sorted(right):
        return []
    return [ConstraintDiff("", table, "PRIMARY KEY", "modified", ", ".join(source_pk), ", ".join(target_pk))]


__all__: list[str] = ["column_checks", "compare_checks", "compare_primary_key_order"]
