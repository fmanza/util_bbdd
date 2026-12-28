"""Nombre del tipo origen sin sus parámetros."""

from __future__ import annotations

import re

_TYPE_PARAMS = re.compile(r"\([^)]*\)")


def source_base_type(source_type: str) -> str:
    """Tipo origen en mayúsculas, sin ningún grupo ``(...)`` y con un espacio entre palabras (hotfix 9.2.1).

    ``"TIMESTAMP(6) WITH TIME ZONE"`` → ``"TIMESTAMP WITH TIME ZONE"``; ``"INTERVAL DAY(2) TO SECOND(6)"`` →
    ``"INTERVAL DAY TO SECOND"``; ``"VARCHAR2(10 CHAR)"`` → ``"VARCHAR2"``. Antes se cortaba en el primer ``(`` y lo
    que iba detrás se perdía, así que esos tipos no encontraban su entrada del mapa.
    """
    return " ".join(_TYPE_PARAMS.sub(" ", source_type).upper().split())


__all__: list[str] = ["source_base_type"]
