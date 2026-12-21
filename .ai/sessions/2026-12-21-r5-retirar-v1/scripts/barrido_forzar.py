"""Plugin de pytest del barrido de R-5: los transformers sin planificador usan su escritor propio en lugar de v1.

Solo afecta a ``BaseTransformer._column_for`` (lo que usa ``transform()``); las pruebas que llaman directamente a
``_transform_column`` siguen probando v1.
"""

from __future__ import annotations

from typing import Any

from util_bbdd.migrate.transformers._base_transformer import BaseTransformer

_original = BaseTransformer._column_for


def _forced(self: BaseTransformer, table_name: str, col: Any) -> Any:
    if self._type_writer is not None:
        return _original(self, table_name, col)
    writer = self._own_type_writer()
    if writer is None:
        return _original(self, table_name, col)
    self._type_writer = writer
    try:
        return _original(self, table_name, col)
    finally:
        self._type_writer = None


BaseTransformer._column_for = _forced  # type: ignore[method-assign]
