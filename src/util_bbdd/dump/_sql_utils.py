"""Utilidades SQL compartidas dentro del módulo dump.

Re-exporta el quoting de identificadores de ``bulk`` (fuente única) para ``orchestrator``, ``_constraints`` e
``_indexes``, y el saneado de mensajes de error (``error_message``: alias de
:func:`util_bbdd._core.sanitize.sanitize_error_message`, 7.1.0).
"""

from __future__ import annotations

from .._core.sanitize import sanitize_error_message as error_message
from ..bulk._support.sql_quoting import escape_colons, plain_text, quote_identifier, quote_table

__all__: list[str] = ["error_message", "escape_colons", "plain_text", "quote_identifier", "quote_table"]
