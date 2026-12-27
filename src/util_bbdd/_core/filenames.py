"""Nombres de fichero a partir de nombres del catálogo (tablas, vistas…), sin salir del directorio de salida."""

from __future__ import annotations

import hashlib

from collections import Counter
from collections.abc import Iterable


def safe_file_stem(raw_name: str) -> str:
    """Convierte un nombre del catálogo en un componente de ruta seguro: minúsculas, alfanuméricos y guiones.

    Oracle, PostgreSQL y SQL Server admiten casi cualquier carácter en un identificador entrecomillado (``/``,
    ``..``, ``:``…); usado tal cual en una ruta, puede escribir fuera del directorio de salida o fallar en Windows
    (DOC-03, S-04). Dos nombres distintos pueden dar el mismo resultado: si hace falta unicidad, la resuelve quien llama.

    Args:
        raw_name: Nombre tal como viene del motor.

    Returns:
        Nombre saneado, nunca vacío.

    Examples:
        >>> safe_file_stem("../../etc/passwd")
        'etc-passwd'
        >>> safe_file_stem("My Table (v2)")
        'my-table-v2'
    """
    normalized = "".join(char.lower() if char.isalnum() else "-" for char in raw_name)
    normalized = "-".join(part for part in normalized.split("-") if part)
    return normalized or "item"


def hash_suffix(raw: str) -> str:
    """Sufijo estable de un nombre: no depende de cuáles son los demás ni de su orden."""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]


def unique_file_stems(raw_names: Iterable[str]) -> dict[str, str]:
    """:func:`safe_file_stem` de cada nombre; los que coinciden llevan todos un sufijo con el hash del nombre (10.8.0).

    Examples:
        >>> stems = unique_file_stems(["users", "_users", "pedidos"])
        >>> stems["pedidos"], stems["users"] == stems["_users"]
        ('pedidos', False)
    """
    stems = {name: safe_file_stem(name) for name in raw_names}
    counts = Counter(stems.values())
    return {name: f"{stem}-{hash_suffix(name)}" if counts[stem] > 1 else stem for name, stem in stems.items()}


__all__: list[str] = ["hash_suffix", "safe_file_stem", "unique_file_stems"]
