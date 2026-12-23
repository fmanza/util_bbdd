"""Textos de las páginas HTML en el idioma de salida y aviso de lo que no se pudo leer.

Separado de ``html_generator`` en 9.9.2 (división de ficheros grandes) sin cambios en las páginas generadas.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ....._core.sanitize import sanitize_error_message
from ....application.use_cases.schema_sections import schema_sections_of

if TYPE_CHECKING:
    from ....._core.exceptions import DatabaseException
    from ....._core.i18n import Translator
    from ....application.ports import DocumentationManagerPort


class HtmlText:
    """Catálogo ``doc_html`` del idioma de salida, compartido por las piezas del generador."""

    def __init__(self, translator: Translator) -> None:
        self.tr: Translator = translator

    def t(self, key: str, **params: Any) -> str:
        """Texto del catálogo ``doc_html`` en el idioma de salida."""
        return self.tr.t(f"doc_html.{key}", **params)

    def unread(self, kind: str, name: str, error: DatabaseException, data_provider: DocumentationManagerPort) -> str:
        """Anota lo que no se pudo leer (sale en «Qué no incluye…») y devuelve el aviso para la página (DOC-7)."""
        builder = schema_sections_of(data_provider)
        if builder is not None:
            builder.note_unread(kind, name, error)
        return self.tr.t("doc.error.not_read", error=sanitize_error_message(error))
