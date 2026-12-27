"""Emparejado de las columnas del origen con las del destino: una sola regla para leer, planificar y cargar (DP-4, 10.6.0)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from .._core.exceptions import DumpError


def match_columns(source: Iterable[str], target: Iterable[str], table: str) -> dict[str, str]:
    """``{columna del origen: columna del destino}``: la del mismo nombre o, si no, la única igual sin mayúsculas.

    Una columna del destino que ya tiene su pareja exacta no se ofrece a otra. Antes se emparejaba solo en minúsculas:
    con ``"Nombre"`` y ``nombre`` en los dos lados, un valor se perdía y el otro iba a la columna equivocada.

    Args:
        source: Columnas del origen.
        target: Columnas del destino.
        table: Tabla del origen, para el mensaje.

    Returns:
        Las columnas del origen con pareja, en su orden.

    Raises:
        DumpError: ``DUMP_COLUMN_COLLISION`` si no se sabe a qué columna va alguna o si un lado da el mismo nombre a
            varias.
    """
    names = list(source)
    targets = list(target)
    _reject_same_name(names, targets, table)
    exact = set(targets)
    taken = exact & set(names)
    free: dict[str, list[str]] = {}
    for name in sorted(exact - taken):
        free.setdefault(name.lower(), []).append(name)
    pending: dict[str, list[str]] = {}
    for name in names:
        if name not in taken:
            pending.setdefault(name.lower(), []).append(name)
    for key, sources in pending.items():
        candidates = free.get(key, [])
        if candidates and (len(sources) > 1 or len(candidates) > 1):
            raise DumpError(
                f"{table}: no se sabe qué columna del destino corresponde a cada una del origen, porque solo difieren en "
                f"mayúsculas (origen: {', '.join(sources)}; destino: {', '.join(candidates)}). Pon los mismos nombres en "
                "los dos lados. No se ha tocado el destino.",
                code="DUMP_COLUMN_COLLISION",
                params={"table": table, "source_columns": sources, "target_columns": candidates},
            )
    found = {name: name if name in taken else next(iter(free.get(name.lower(), [])), None) for name in names}
    return {name: column for name, column in found.items() if column is not None}


def _reject_same_name(source: list[str], target: list[str], table: str) -> None:
    """Falla si un lado da el mismo nombre a dos columnas y el otro tiene pareja para ellas (10.7.0).

    En Oracle, SQLAlchemy llama ``nombre`` tanto a ``NOMBRE`` como a ``"nombre"``, y no se pueden distinguir. Antes fallaba
    la carga, con el destino ya vaciado.
    """
    shared = {name.lower() for name in source} & {name.lower() for name in target}
    for side, names in (("origen", source), ("destino", target)):
        repeated = sorted(name for name, times in Counter(names).items() if times > 1 and name.lower() in shared)
        if repeated:
            raise DumpError(
                f"{table}: en el {side} hay columnas que solo difieren en mayúsculas y no se pueden distinguir "
                f'({", ".join(repeated)}; en Oracle, por ejemplo, "nombre" y NOMBRE). Cambia el nombre de una o excluye '
                "la tabla del volcado. No se ha tocado el destino.",
                code="DUMP_COLUMN_COLLISION",
                params={
                    "table": table,
                    "source_columns": [name for name in source if name.lower() in map(str.lower, repeated)],
                    "target_columns": [name for name in target if name.lower() in map(str.lower, repeated)],
                },
            )


__all__: list[str] = ["match_columns"]
