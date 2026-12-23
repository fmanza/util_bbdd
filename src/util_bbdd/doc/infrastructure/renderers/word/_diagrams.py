"""Páginas con el diagrama de relaciones de cada tabla en el documento Word.

Separado de ``word_generator`` en 9.9.2 (división de ficheros grandes) sin cambios en el documento generado.
"""

from __future__ import annotations

import io
import logging

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

from docx.image.image import Image as DocxImage
from docx.shared import Emu, Pt

from ....._core.export_safety import safe_text
from ..shared.diagram_summary import build_diagram_summary_line, build_diagram_summary_payload

if TYPE_CHECKING:
    from docx.document import Document
    from docx.section import Section
    from docx.text.paragraph import Paragraph

    from ....._core.i18n import Translator
    from .....analysis.graphviz_ext import GraphvizRelationshipGraphExt


class TableDiagramPages:
    """Imagen del diagrama ajustada a la página y su resumen de niveles."""

    def __init__(self, translator: Translator) -> None:
        # Mismo logger que antes de separar este código de ``word_generator``: los registros no cambian de nombre.
        self.logger: logging.Logger = logging.getLogger("util_bbdd.doc.infrastructure.renderers.word_generator")
        self._tr: Translator = translator

    @staticmethod
    def diagram_render(
        graph_generator: GraphvizRelationshipGraphExt, diagram_options: dict[str, Any]
    ) -> Callable[[str], object]:
        """La llamada de render de un diagrama de tabla (la misma en la precarga y en la página)."""
        fmt: str = str(diagram_options.get("format", "png")).lower()
        common: dict[str, Any] = {
            "format": "png" if fmt == "svg" else fmt,
            "max_depth": int(diagram_options.get("max_depth", 1)),
            "direction": str(diagram_options.get("direction", "both")),
        }
        if bool(diagram_options.get("images_paginated", False)):
            max_subnodes: int = int(diagram_options.get("max_subnodes", 10))
            return lambda table_name: graph_generator.pipe_paginated_graph_ext(
                table_name=table_name, max_subnodes=max_subnodes, **common
            )
        return lambda table_name: graph_generator.pipe_single_table_graph_ext(table_name=table_name, **common)

    def add_table_diagram_page(
        self,
        document: Document,
        tabla: str,
        graph_generator: GraphvizRelationshipGraphExt,
        diagram_options: dict[str, Any],
    ) -> None:
        """Inserta el diagrama de una tabla: una página, o una por bloque de ``max_subnodes`` si ``images_paginated``.

        Los PNG salen de Graphviz en memoria (precargados en paralelo por documento en ``_add_tables_content``).
        """
        self.logger.debug(f"🖼️ Iniciando generación de diagrama Word para tabla: {tabla}")
        graph_document: Any | None = self._build_diagram_document(
            tabla=tabla,
            graph_generator=graph_generator,
            diagram_options=diagram_options,
        )
        diagram_summary: dict[str, Any] = self.build_diagram_summary_payload(
            tabla=tabla,
            graph_generator=graph_generator,
            diagram_options=diagram_options,
            document=graph_document,
        )
        try:
            rendered: object = self.diagram_render(graph_generator, diagram_options)(tabla)
        except (OSError, RuntimeError) as e:
            document.add_page_break()
            document.add_heading(safe_text(self._tr.t("doc.diagram.title", table=tabla)), level=2)
            document.add_paragraph(safe_text(f"⚠️ {self._tr.t('doc.diagram.render_error', error=e)}"))
            return

        pages: list[bytes] = list(rendered) if isinstance(rendered, list) else [cast(bytes, rendered)]
        paginated: bool = isinstance(rendered, list)
        for page_idx, image_bytes in enumerate(pages, start=1):
            document.add_page_break()
            title = self._tr.t("doc.diagram.title", table=tabla) + (
                f" ({self._tr.t('doc.diagram.page', page=page_idx)})" if paginated else ""
            )
            title_paragraph: Paragraph = document.add_heading(safe_text(title), level=2)
            self._add_picture_from_bytes(document=document, image_bytes=image_bytes, title_paragraph=title_paragraph)
            self.add_diagram_summary_paragraph(document=document, summary_payload=diagram_summary)
        self.logger.debug(f"🖼️  Diagrama insertado en Word para {tabla}: {len(pages)} imagen(es)")

    def _build_diagram_document(
        self, tabla: str, graph_generator: GraphvizRelationshipGraphExt, diagram_options: dict[str, Any]
    ) -> Any | None:
        """Construye una vez el GraphDocument para reutilizarlo entre resumen y render."""
        if not hasattr(graph_generator, "build_graph_document"):
            return None

        try:
            return graph_generator.build_graph_document(
                table_name=tabla,
                max_depth=int(diagram_options.get("max_depth", 1)),
                direction=str(diagram_options.get("direction", "both")),
            )
        except (OSError, RuntimeError) as error:
            self.logger.debug(f"⚠️ No se pudo construir el resumen de niveles para {tabla}: {error}")
            return None

    def build_diagram_summary_payload(
        self,
        tabla: str,
        graph_generator: GraphvizRelationshipGraphExt,
        diagram_options: dict[str, Any],
        document: Any | None = None,
    ) -> dict[str, Any]:
        """Construye el resumen estructurado de niveles para Word."""
        graph_document: Any | None = document or self._build_diagram_document(
            tabla=tabla,
            graph_generator=graph_generator,
            diagram_options=diagram_options,
        )
        if graph_document is None or not bool(diagram_options.get("summary", {}).get("enabled", True)):
            return {}

        visible_outgoing_levels = max(
            0,
            int(graph_document.total_outgoing_levels) - int(graph_document.hidden_levels.outgoing_hidden_levels),
        )
        visible_incoming_levels = max(
            0,
            int(graph_document.total_incoming_levels) - int(graph_document.hidden_levels.incoming_hidden_levels),
        )
        payload = build_diagram_summary_payload(
            max_depth=int(graph_document.max_depth),
            total_outgoing_levels=int(graph_document.total_outgoing_levels),
            total_incoming_levels=int(graph_document.total_incoming_levels),
            visible_outgoing_levels=visible_outgoing_levels,
            visible_incoming_levels=visible_incoming_levels,
            hidden_outgoing_levels=int(graph_document.hidden_levels.outgoing_hidden_levels),
            hidden_incoming_levels=int(graph_document.hidden_levels.incoming_hidden_levels),
            translator=self._tr,
        )
        payload["root_table"] = tabla
        return payload

    def add_diagram_summary_paragraph(
        self,
        document: Document,
        summary_payload: dict[str, Any],
    ) -> None:
        """Agrega el resumen de niveles bajo el diagrama en Word."""
        if not summary_payload:
            return

        paragraph: Paragraph = document.add_paragraph()
        paragraph.add_run(f"{self._tr.t('doc.diagram.summary.title')}: ").bold = True
        paragraph.add_run(safe_text(build_diagram_summary_line(summary_payload, self._tr)))

        if bool(summary_payload.get("has_any_hidden_levels")):
            if bool(summary_payload.get("has_hidden_outgoing_levels")):
                document.add_paragraph(safe_text(str(summary_payload.get("outgoing_hidden_help", ""))))
            if bool(summary_payload.get("has_hidden_incoming_levels")):
                document.add_paragraph(safe_text(str(summary_payload.get("incoming_hidden_help", ""))))

        for tip in summary_payload.get("navigation_tips", []):
            document.add_paragraph(safe_text(str(tip)))

    def _compute_max_dimensions(self, document: Document, title_paragraph: Paragraph | None = None) -> tuple[int, int]:
        """Calcula el ancho y alto máximos disponibles (en EMU) para una imagen en la página actual.

        Args:
            document: Documento Word activo
            title_paragraph: Párrafo de título a reservar (puede ser None)

        Returns:
            tuple[int, int]: (max_width, max_height) en unidades EMU

        Examples:
            >>> max_w, max_h = generator._compute_max_dimensions(document, title_paragraph)
            >>> max_w > 0 and max_h > 0
            True
        """
        section: Section = document.sections[-1]
        page_width: int = int(section.page_width) if section.page_width is not None else int(Emu(0))
        page_height: int = int(section.page_height) if section.page_height is not None else int(Emu(0))
        left_margin: int = int(section.left_margin) if section.left_margin is not None else 0
        right_margin: int = int(section.right_margin) if section.right_margin is not None else 0
        top_margin: int = int(section.top_margin) if section.top_margin is not None else 0
        bottom_margin: int = int(section.bottom_margin) if section.bottom_margin is not None else 0
        reserved_title_height: int = self._estimate_paragraph_reserved_height_emu(title_paragraph)
        safety_padding = int(Pt(24))
        picture_paragraph_reserved = int(Pt(18))

        max_width: int = page_width - left_margin - right_margin
        max_height: int = (
            page_height
            - top_margin
            - bottom_margin
            - reserved_title_height
            - picture_paragraph_reserved
            - safety_padding
        )
        return max(max_width, int(Pt(72))), max(max_height, int(Pt(72)))

    def _add_picture_from_bytes(
        self,
        document: Document,
        image_bytes: bytes,
        title_paragraph: Paragraph | None = None,
    ) -> None:
        """Inserta imagen desde bytes en memoria ajustándola al área imprimible de la página.

        Variante en memoria de _add_picture_fit_to_page. No requiere archivo en disco.
        Realiza seek(0) entre la lectura de dimensiones y la inserción para reutilizar
        el mismo buffer.

        Args:
            document: Documento Word activo
            image_bytes: Bytes de la imagen (PNG, JPEG, etc.)
            title_paragraph: Párrafo de título ya añadido al documento, usado para calcular
                el espacio vertical a reservar. Si es None se omite la reserva.

        Returns:
            None

        Raises:
            OSError: Si python-docx no puede procesar los bytes como imagen válida

        Examples:
            >>> generator._add_picture_from_bytes(document, png_bytes, title_paragraph)
        """
        max_width, max_height = self._compute_max_dimensions(document, title_paragraph)
        buf = io.BytesIO(image_bytes)
        image = DocxImage.from_file(buf)
        image_width = int(image.width)
        image_height = int(image.height)

        if image_width <= 0 or image_height <= 0:
            buf.seek(0)
            document.add_picture(buf, width=Emu(max_width))
            return

        width_ratio: float = max_width / image_width
        height_ratio: float = max_height / image_height
        scale: float = min(width_ratio, height_ratio, 1.0) * 0.98

        scaled_width = Emu(max(1, int(image_width * scale)))
        scaled_height = Emu(max(1, int(image_height * scale)))
        buf.seek(0)
        document.add_picture(buf, width=scaled_width, height=scaled_height)

    def _estimate_paragraph_reserved_height_emu(self, paragraph: Paragraph | None) -> int:
        """Estima espacio vertical a reservar para un título en la página de imagen."""
        if paragraph is None:
            return 0

        run_font_size = next((run.font.size for run in paragraph.runs if run.font.size is not None), None)
        style_font_size = paragraph.style.font.size if paragraph.style is not None else None
        font_size = run_font_size or style_font_size or Pt(16)

        paragraph_format = paragraph.paragraph_format
        space_before_pt = paragraph_format.space_before.pt if paragraph_format.space_before is not None else 0.0
        space_after_pt = paragraph_format.space_after.pt if paragraph_format.space_after is not None else 0.0

        reserved_points: float = (font_size.pt * 1.8) + float(space_before_pt) + float(space_after_pt) + 8.0
        return int(Pt(reserved_points))
