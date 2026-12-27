"""Emparejamiento de los objetos de dos esquemas: claves, nombres que genera el motor y estructura de las FKs.

Separado de ``comparator`` en 9.9.2 (división de ficheros grandes) sin cambios de comportamiento.
"""

from __future__ import annotations

import logging
import re

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from sqlalchemy.engine.interfaces import ReflectedForeignKeyConstraint

    from ._indexes import IndexInfo

# Mismo logger que antes de separar este código de ``comparator``: los registros no cambian de nombre.
logger: logging.Logger = logging.getLogger("util_bbdd.comparar.comparator")

#: Longitud máxima de un nombre en PostgreSQL: al llegar a ella recorta la tabla y las columnas.
_POSTGRESQL_NAME_LENGTH: int = 63


def match_by_structure[T](
    source_map: Mapping[str, T],
    target_map: Mapping[str, T],
    only_source: list[str],
    only_target: list[str],
    *,
    generated: tuple[Callable[[T], bool], Callable[[T], bool]],
    structure: Callable[[T], tuple[Any, ...]],
) -> dict[str, str]:
    """Empareja por estructura las FKs o índices sin pareja por nombre cuyo nombre generó el motor en ambos lados.

    Los nombres que genera el motor cuando no se da uno (Oracle ``SYS_C…``, SQL Server ``FK__…``/``UQ__…``)
    cambian entre schemas con el mismo objeto. Solo se emparejan si los dos nombres son generados (o no hay
    nombre): un nombre puesto por el usuario que cambia es una diferencia real. Uno a uno, en el orden de las
    claves.

    Returns:
        Clave del objeto origen → clave del objeto destino emparejado.
    """
    is_generated_source, is_generated_target = generated
    free_target: list[str] = [k for k in only_target if is_generated_target(target_map[k])]
    matches: dict[str, str] = {}
    for s_key in only_source:
        s_obj = source_map[s_key]
        if not is_generated_source(s_obj):
            continue
        wanted = structure(s_obj)
        t_key = next((k for k in free_target if structure(target_map[k]) == wanted), None)
        if t_key is not None:
            matches[s_key] = t_key
            free_target.remove(t_key)
    return matches


def is_generated_name(name: str | None, patterns: tuple[re.Pattern[str], ...]) -> bool:
    """Si el nombre de una FK o índice lo generó el motor (o no tiene nombre)."""
    return not name or any(pattern.search(name) for pattern in patterns)


def is_table_name_pattern(name: str, table: str, columns: Sequence[str], suffix: str) -> bool:
    """Si ``name`` es el que PostgreSQL da a un objeto sin nombre: ``<tabla>_<columnas>_<sufijo>[N]`` (C-13).

    Un índice puesto a mano también suele acabar en ``_idx`` o ``_key``: tienen que coincidir la tabla y las
    columnas. ``columns`` vacío admite cualquier texto (índices de expresión: ``<tabla>_lower_idx``).
    """
    if len(name.encode()) >= _POSTGRESQL_NAME_LENGTH:
        return re.search(rf"_(?:{suffix})\d*$", name, re.IGNORECASE) is not None
    middle = re.escape("_".join(columns)) if columns else r"\w+"
    return re.fullmatch(rf"{re.escape(table)}_{middle}_(?:{suffix})\d*", name, re.IGNORECASE) is not None


def is_generated_index_name(index: IndexInfo, table: str, patterns: tuple[re.Pattern[str], ...]) -> bool:
    """Si el nombre del índice lo generó el motor: uno de ``patterns`` o el que forma PostgreSQL."""
    if is_generated_name(index.name, patterns):
        return True
    columns = [] if "expression" in index.features else index.columns.split(",")
    return is_table_name_pattern(index.name, table, columns, "key|idx")


def is_generated_fk_name(fk: ReflectedForeignKeyConstraint, table: str, patterns: tuple[re.Pattern[str], ...]) -> bool:
    """Si el nombre de la FK lo generó el motor: uno de ``patterns`` o el que forman PostgreSQL y MySQL/MariaDB."""
    name = fk.get("name")
    if not name or is_generated_name(name, patterns):
        return True
    if re.fullmatch(rf"{re.escape(table)}_ibfk_\d+", name, re.IGNORECASE):  # MySQL/MariaDB
        return True
    return is_table_name_pattern(name, table, fk.get("constrained_columns") or [], "fkey")


def fk_action(fk: ReflectedForeignKeyConstraint, event: str) -> str:
    """Acción ``ondelete``/``onupdate`` de la FK; vacío si es la de por defecto (``NO ACTION``)."""
    options: Any = fk.get("options")
    action = str(options.get(event) or "").upper() if isinstance(options, dict) else ""
    return "" if action == "NO ACTION" else action


def fk_structure(fk: ReflectedForeignKeyConstraint, *, engines: tuple[str, str]) -> tuple[str, ...]:
    """Columnas, schema (si no es el propio), tabla y columnas referenciadas de una FK, en minúsculas, y sus acciones.

    ``RESTRICT`` equivale a ``NO ACTION`` en MySQL y MariaDB, y se trata igual entre motores distintos. Oracle no
    tiene ``ON UPDATE``: frente a otro motor no se compara.
    """
    same_restrict = engines[0] != engines[1] or engines[0] in ("mariadb", "mysql")
    delete, update = (
        "" if same_restrict and action == "RESTRICT" else action
        for action in (fk_action(fk, "ondelete"), fk_action(fk, "onupdate"))
    )
    return (
        join_columns(fk.get("constrained_columns")).lower(),
        (fk.get("referred_schema") or "").lower(),
        (fk.get("referred_table") or "").lower(),
        join_columns(fk.get("referred_columns")).lower(),
        delete,
        "" if engines[0] != engines[1] and "oracle" in engines else update,
    )


def fk_key(fk: ReflectedForeignKeyConstraint) -> str:
    """Genera una clave única para una FK, incluyendo FKs anónimas (name=None).

    Para FKs con nombre usa el nombre como clave.
    Para FKs anónimas (comunes en SQLite) genera una clave sintética basada en
    columnas restringidas, tabla referenciada y columnas referenciadas.
    """
    name = fk.get("name")
    if name:
        return str(name)
    cols = ",".join(fk.get("constrained_columns") or [])
    ref_table = fk.get("referred_table") or ""
    ref_cols = ",".join(fk.get("referred_columns") or [])
    return f"__anon__{cols}__{ref_table}__{ref_cols}"


def routine_key(routine: Mapping[str, str], *, by_signature: bool) -> str:
    """Clave de emparejamiento de una routine: firma (si ``by_signature``) o nombre, y tipo."""
    ident: str = routine["signature"] if by_signature else routine["name"]
    return f"{ident}\x00{routine.get('type', 'PROCEDURE')}"


def pair_by_name[T](
    source_items: Iterable[T], target_items: Iterable[T], key_fn: Callable[[T], str]
) -> tuple[dict[str, T], dict[str, T], list[str]]:
    """Empareja los objetos de los dos lados por su nombre exacto y, los que quedan, sin distinguir mayúsculas (10.8.0).

    Oracle da ``EMP`` y PostgreSQL ``emp``: son el mismo. Si varios de un lado solo difieren en mayúsculas y no se sabe
    cuál corresponde a cuál, no están en ningún mapa: antes uno pisaba a los demás en silencio.

    Returns:
        (origen, destino, nombres sin emparejar de cada choque). Los dos objetos de una pareja tienen la misma clave: el
        nombre en minúsculas, seguido del exacto si hay varios que solo difieren en ellas.
    """
    source: dict[str, T] = {}
    target: dict[str, T] = {}
    for items, named in ((source_items, source), (target_items, target)):
        for item in items:
            name = key_fn(item)
            if name in named:
                logger.warning(
                    "Dos objetos con el mismo nombre; solo se compara el primero: %s", name.partition("\x00")[0]
                )
            named.setdefault(name, item)
    groups: dict[str, tuple[list[str], list[str], list[str]]] = {}
    for name in dict.fromkeys((*source, *target)):
        exact, left, right = groups.setdefault(name.lower(), ([], [], []))
        (exact if name in source and name in target else left if name in source else right).append(name)

    source_map: dict[str, T] = {}
    target_map: dict[str, T] = {}
    clashes: list[str] = []
    for lowered, (exact, left, right) in groups.items():
        pairs = [(name, name) for name in exact]
        if len(left) == len(right) == 1:
            pairs.append((left[0], right[0]))
        elif left and right:
            clashes.append(", ".join(sorted(name.partition("\x00")[0] for name in (*left, *right))))
        else:
            pairs += [(name, name) for name in (*left, *right)]
        for s_name, t_name in pairs:
            key = lowered if len(pairs) == 1 else f"{lowered}\x00{s_name}"
            if s_name in source:
                source_map[key] = source[s_name]
            if t_name in target:
                target_map[key] = target[t_name]
    return source_map, target_map, clashes


def join_columns(column_names: Sequence[str | None] | None) -> str:
    """Une nombres de columnas filtrando Nones (columnas de índices por expresión)."""
    if not column_names:
        return ""
    return ",".join(c for c in column_names if c is not None)
