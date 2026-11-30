"""Validación de cadencia de commits (commit_every_n_chunks).

Refactor de v0.30.1: centraliza validación de commit_cadence (antes en dump._models.DumpConfig.__post_init__).
"""

from __future__ import annotations

import operator

from typing import Any

from util_bbdd._core.exceptions import InvalidArgumentError


def validate_commit_cadence(commit_every_n_chunks: Any) -> int | None:
    """Devuelve ``commit_every_n_chunks`` como ``int`` si es válido, o ``None`` si lo es.

    Acepta ``None`` (sin commits periódicos) o enteros ≥ 1. Soporta numpy ints via ``operator.index()``.

    Args:
        commit_every_n_chunks: Cadencia de commits (filas entre cada COMMIT).

    Returns:
        El valor de ``commit_every_n_chunks`` como ``int`` o ``None`` si es válido.

    Raises:
        ValueError: Si ``commit_every_n_chunks`` no es ``None`` ni un entero ≥ 1.
    """
    if commit_every_n_chunks is None:
        return None
    if isinstance(commit_every_n_chunks, bool):
        raise InvalidArgumentError(
            f"commit_every_n_chunks debe ser None o un entero ≥ 1, recibido: {commit_every_n_chunks!r}",
            code="OPTION_NOT_POSITIVE_INT_OR_NONE",
            params={"option": "commit_every_n_chunks", "value": repr(commit_every_n_chunks)},
        )
    try:
        value = operator.index(commit_every_n_chunks)
    except TypeError:
        raise InvalidArgumentError(
            f"commit_every_n_chunks debe ser None o un entero ≥ 1, recibido: {commit_every_n_chunks!r}",
            code="OPTION_NOT_POSITIVE_INT_OR_NONE",
            params={"option": "commit_every_n_chunks", "value": repr(commit_every_n_chunks)},
        ) from None
    if value < 1:
        raise InvalidArgumentError(
            f"commit_every_n_chunks debe ser None o un entero ≥ 1, recibido: {commit_every_n_chunks!r}",
            code="OPTION_NOT_POSITIVE_INT_OR_NONE",
            params={"option": "commit_every_n_chunks", "value": repr(commit_every_n_chunks)},
        )
    return value
