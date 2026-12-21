"""Matriz de R-0 con el paso de precisión fraccionaria de la ola 3 (C-7b, 9.3.0).

``gen_matriz.py`` (sesión ``2026-12-20-r0-inventario-tipos``, cerrada) llama a ``_transform_column`` de cada
transformer, y la precisión fraccionaria se ajusta después, en ``BaseTransformer.transform`` (``_apply_fractions``).
Este envoltorio añade ese paso sin tocar el generador. Escribe en la carpeta de R-0, como el original.

Uso (desde la raíz del repositorio)::

    venv\\Scripts\\python.exe .ai/sessions/2026-12-21-r0-contradicciones/scripts/gen_matriz_con_fracciones.py
"""

from __future__ import annotations

import runpy

from functools import wraps
from pathlib import Path
from typing import Any

from util_bbdd.migrate.transformers._base_transformer import BaseTransformer

GENERATOR = Path(".ai/sessions/2026-12-20-r0-inventario-tipos/scripts_r0/gen_matriz.py")


def _subclasses(cls: type) -> list[type]:
    result: list[type] = []
    for sub in cls.__subclasses__():
        result += [sub, *_subclasses(sub)]
    return result


def _with_fractions(method: Any) -> Any:
    @wraps(method)
    def wrapper(self: BaseTransformer, table_name: str, col: Any) -> Any:
        out = method(self, table_name, col)
        self._apply_fractions(out)
        return out

    return wrapper


for _cls in _subclasses(BaseTransformer):
    if "_transform_column" in vars(_cls):
        _cls._transform_column = _with_fractions(vars(_cls)["_transform_column"])  # type: ignore[attr-defined]

runpy.run_path(str(GENERATOR), run_name="__main__")
