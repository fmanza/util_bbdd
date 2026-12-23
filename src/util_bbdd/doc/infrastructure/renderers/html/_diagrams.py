"""Diagramas de relaciones de la página de una tabla: pestañas, SVG con enlaces, leyenda y visor.

Separado de ``html_generator`` en 9.9.2 (división de ficheros grandes) sin cambios en las páginas generadas.
"""

from __future__ import annotations

import html
import logging
import re
import xml.etree.ElementTree as ET

from pathlib import Path
from typing import TYPE_CHECKING, Any, LiteralString

from ..shared.diagram_legend import (
    build_diagram_direction_help,
    build_diagram_legend_payload,
    build_diagram_navigation_tips,
    build_hidden_levels_help,
)
from ..shared.diagram_summary import build_diagram_summary_payload

if TYPE_CHECKING:
    from .....analysis.graphviz_ext import GraphvizRelationshipGraphExt
    from ._text import HtmlText


class DiagramTabs:
    """Diagramas por nivel de una tabla y los textos que los acompañan."""

    def __init__(self, text: HtmlText) -> None:
        # Mismo logger que antes de separar este código de ``html_generator``: los registros no cambian de nombre.
        self.logger: logging.Logger = logging.getLogger("util_bbdd.doc.infrastructure.renderers.html_generator")
        self._text = text

    def build_diagram_viewer_payload(
        self,
        *,
        diagram_summary: dict[str, Any] | None = None,
        diagram_tabs: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Expone la configuración del visor HTML para pan y zoom controlado desde la página."""
        summary: dict[str, Any] = diagram_summary or {}
        tabs: list[dict[str, Any]] = diagram_tabs or []
        has_hidden_levels: bool = bool(summary.get("has_any_hidden_levels"))
        has_both_directions: bool = len(tabs) > 1
        viewer_tips: list[str] = [self._text.t("viewer.tip.tabs"), self._text.t("viewer.tip.fit")]
        if has_hidden_levels:
            viewer_tips.append(self._text.t("viewer.tip.hidden"))
        if has_both_directions:
            viewer_tips.append(self._text.t("viewer.tip.directions"))

        return {
            "title": self._text.t("viewer.title"),
            "help": self._text.t("viewer.help"),
            "status_ready": self._text.t("viewer.status_ready"),
            "status_dragging": self._text.t("viewer.status_dragging"),
            "status_zoom_prefix": self._text.t("viewer.status_zoom_prefix"),
            "min_zoom": 0.5,
            "max_zoom": 3.0,
            "zoom_step": 0.25,
            "pan_step": 140,
            "initial_zoom": 1.0,
            "wheel_zoom_requires_ctrl": True,
            "drag_pan_enabled": True,
            "tips": viewer_tips,
        }

    def build_diagram_tab_payload(
        self,
        table_name: str,
        piped: dict[str, Any],
        graph_output_dir: Path,
        output_dir: Path,
        navigation_links: dict[str, str],
        file_stem: str,
    ) -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
        """Construye las pestañas HTML a partir de ``pipe_level_graphs_ext`` y escribe cada SVG con sus enlaces."""
        summary = dict(piped.get("summary", {}))
        tabs: list[dict[str, Any]] = []
        flat_paths: list[str] = []

        for direction_key in ("outgoing", "incoming", "isolated"):  # isolated: tabla sin FK, sola (util_bbdd_web G38)
            direction_label: str = self._text.t(f"diagram.direction.{direction_key}")
            items = sorted(piped.get(direction_key, []), key=lambda item: int(item.get("depth", 0)))
            tab_items: list[dict[str, Any]] = []
            for item in items:
                # La tabla sola (profundidad 0) se muestra como la única pestaña de su grupo: «1/1»
                depth = 1 if direction_key == "isolated" else int(item["depth"])
                svg_markup: str = self._inject_links_into_svg_markup(item["bytes"], navigation_links)
                path: Path = graph_output_dir / f"graphviz_ext_{file_stem}_{direction_key}_level{depth}.svg"
                path.write_text(svg_markup, encoding="utf-8")
                relative_path = html.escape(str(path.relative_to(output_dir)).replace("\\", "/"))
                flat_paths.append(relative_path)
                title = (
                    str(item["title"])
                    if direction_key == "isolated"
                    else self._text.t("diagram.tab_level", depth=depth)
                )
                tab_items.append(
                    {
                        "tab_id": f"{table_name}-{direction_key}-level-{depth}",
                        "title": title,
                        "short_title": title,
                        "depth": depth,
                        "path": relative_path,
                        "inline_svg": svg_markup,
                        "direction": direction_key,
                        "aria_label": self._text.t(
                            "diagram.tab_aria", direction=direction_label, title=title, table=table_name
                        ),
                    }
                )

            if not tab_items:
                continue

            hidden_levels = int(summary.get(f"hidden_{direction_key}_levels", 0))
            total_levels = int(summary.get(f"total_{direction_key}_levels", len(tab_items)))
            if direction_key == "isolated":
                total_levels = len(tab_items)

            tabs.append(
                {
                    "group_id": f"{table_name}-{direction_key}",
                    "direction": direction_key,
                    "direction_label": direction_label,
                    "tablist_label": self._text.t("diagram.tablist_aria", direction=direction_label, table=table_name),
                    "direction_help": self._get_diagram_direction_help(direction_key),
                    "group_hint": self._build_diagram_group_hint(
                        direction_key=direction_key,
                        visible_levels=len(tab_items),
                        total_levels=total_levels,
                        hidden_levels=hidden_levels,
                    ),
                    "density_badge": self._build_diagram_density_badge(
                        visible_levels=len(tab_items),
                        total_levels=total_levels,
                        hidden_levels=hidden_levels,
                    ),
                    "items": tab_items,
                    "total_levels": total_levels,
                    "visible_levels": len(tab_items),
                    "hidden_levels": hidden_levels,
                    "has_hidden_levels": hidden_levels > 0,
                }
            )

        return tabs, flat_paths, self._build_diagram_summary_payload(table_name=table_name, summary=summary, tabs=tabs)

    def _build_diagram_summary_payload(
        self,
        table_name: str,
        summary: dict[str, Any],
        tabs: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Normaliza el resumen de diagramas a un contrato estable para HTML."""
        visible_outgoing_levels = next(
            (int(group.get("visible_levels", 0)) for group in tabs if group.get("direction") == "outgoing"),
            0,
        )
        visible_incoming_levels = next(
            (int(group.get("visible_levels", 0)) for group in tabs if group.get("direction") == "incoming"),
            0,
        )
        hidden_outgoing_levels = int(summary.get("hidden_outgoing_levels", 0))
        hidden_incoming_levels = int(summary.get("hidden_incoming_levels", 0))

        payload = build_diagram_summary_payload(
            max_depth=int(summary.get("max_depth", 0)),
            total_outgoing_levels=int(summary.get("total_outgoing_levels", visible_outgoing_levels)),
            total_incoming_levels=int(summary.get("total_incoming_levels", visible_incoming_levels)),
            visible_outgoing_levels=visible_outgoing_levels,
            visible_incoming_levels=visible_incoming_levels,
            hidden_outgoing_levels=hidden_outgoing_levels,
            hidden_incoming_levels=hidden_incoming_levels,
            translator=self._text.tr,
        )
        payload["root_table"] = str(summary.get("root_table", table_name))
        return payload

    def _build_diagram_group_hint(
        self,
        *,
        direction_key: str,
        visible_levels: int,
        total_levels: int,
        hidden_levels: int,
    ) -> str:
        """Devuelve una ayuda corta para orientar la lectura de un grupo de tabs."""
        if hidden_levels > 0:
            return self._text.t("diagram.hint.hidden", visible=visible_levels, total=total_levels)
        if total_levels > 1:
            return self._text.t("diagram.hint.multi", total=total_levels, direction=direction_key)
        return self._text.t("diagram.hint.single")

    def _build_diagram_density_badge(self, *, visible_levels: int, total_levels: int, hidden_levels: int) -> str:
        """Resume el nivel de densidad visual del grupo actual."""
        if hidden_levels > 0:
            return self._text.t("diagram.badge.dense")
        if total_levels > 1 or visible_levels > 1:
            return self._text.t("diagram.badge.multi")
        return self._text.t("diagram.badge.direct")

    def _build_diagram_navigation_tips(
        self,
        *,
        visible_outgoing_levels: int,
        visible_incoming_levels: int,
        hidden_outgoing_levels: int,
        hidden_incoming_levels: int,
    ) -> list[str]:
        """Construye consejos de lectura para diagramas con varias pestañas o profundidad oculta."""
        return build_diagram_navigation_tips(
            visible_outgoing_levels=visible_outgoing_levels,
            visible_incoming_levels=visible_incoming_levels,
            hidden_outgoing_levels=hidden_outgoing_levels,
            hidden_incoming_levels=hidden_incoming_levels,
            translator=self._text.tr,
        )

    def build_diagram_legend_payload(self) -> dict[str, Any]:
        """Devuelve la leyenda HTML del diagrama basada en el contrato real actual."""
        return build_diagram_legend_payload(translator=self._text.tr)

    def _get_diagram_direction_help(self, direction_key: str) -> str:
        """Devuelve ayuda contextual por sentido del diagrama."""
        return build_diagram_direction_help(direction_key, translator=self._text.tr)

    def _build_hidden_levels_help(self, direction_key: str) -> str:
        """Explica qué significa que existan niveles ocultos por dirección."""
        return build_hidden_levels_help(direction_key, translator=self._text.tr)

    @staticmethod
    def level_graph_kwargs(diagram_options: dict[str, Any]) -> dict[str, Any]:
        """Argumentos de ``pipe_level_graphs_ext`` (los mismos en la precarga y en la llamada real)."""
        return {
            "format": "svg",
            "max_depth": int(diagram_options.get("max_depth", 1)),
            "direction": str(diagram_options.get("direction", "both")),
        }

    def generate_svg_for_table(
        self,
        table_name: str,
        graph_generator: GraphvizRelationshipGraphExt,
        diagram_options: dict[str, Any],
        output_dir: Path,
        navigation_links: dict[str, str],
        file_stem: str,
    ) -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
        """Diagramas por nivel de una tabla: pestañas con el SVG incrustado y rutas relativas de los ficheros.

        Los SVG se generan en memoria (precargados en paralelo por ``_process_tables``), se les inyectan los enlaces
        a las páginas de detalle y se escriben una sola vez en ``grafo.output_dir`` (por defecto ``graphs/``).

        Returns:
            ``(pestañas, rutas relativas, resumen de niveles)``; vacío si Graphviz falla para esta tabla.
        """
        graph_output_dir: Path = Path(diagram_options.get("output_dir", output_dir / "graphs"))
        try:
            piped: dict[str, Any] = graph_generator.pipe_level_graphs_ext(
                table_name=table_name, **self.level_graph_kwargs(diagram_options)
            )
            graph_output_dir.mkdir(parents=True, exist_ok=True)
            return self.build_diagram_tab_payload(
                table_name=table_name,
                piped=piped,
                graph_output_dir=graph_output_dir,
                output_dir=output_dir,
                navigation_links=navigation_links,
                file_stem=file_stem,
            )
        except (OSError, RuntimeError) as error:
            self.logger.warning(f"⚠️ No se pudo generar SVG para tabla {table_name}: {error}")
            return [], [], {}

    def _inject_links_into_svg_markup(self, svg_bytes: bytes, navigation_links: dict[str, str]) -> str:
        """Inyecta enlaces clicables en bytes SVG en memoria y devuelve el markup resultante.

        Cada nodo cuyo ``<title>`` está en ``navigation_links`` queda envuelto en un ``<a>`` a su página de detalle.
        Devuelve el SVG sin declaración XML, listo para incrustar inline en HTML y para escribirlo a disco.

        Args:
            svg_bytes: Contenido SVG como bytes (salida de dot.pipe o caché)
            navigation_links: Mapa de nombre de tabla → URL de destino

        Returns:
            str: Markup SVG con enlaces inyectados, sin declaración XML

        Examples:
            >>> markup = generator._inject_links_into_svg_markup(svg_bytes, {"orders": "orders.html"})
            >>> markup.startswith("<svg")
            True
        """
        svg_ns = "http://www.w3.org/2000/svg"
        xlink_ns = "http://www.w3.org/1999/xlink"
        ET.register_namespace("", svg_ns)
        ET.register_namespace("xlink", xlink_ns)

        def _decode_markup(raw: bytes) -> str:
            text = raw.decode("utf-8")
            return re.sub(r"^\s*<\?xml[^>]*\?>\s*", "", text, count=1).strip()

        if not navigation_links:
            return _decode_markup(svg_bytes)

        try:
            root: ET.Element = ET.fromstring(svg_bytes)
            node_selector: LiteralString = f".//{{{svg_ns}}}g[@class='node']"
            for node_group in root.findall(node_selector):
                title_element: ET.Element | None = node_group.find(f"{{{svg_ns}}}title")
                if title_element is None or not title_element.text:
                    continue
                target_href: str | None = navigation_links.get(title_element.text)
                if not target_href:
                    continue
                existing_anchor: ET.Element | None = node_group.find(f"{{{svg_ns}}}a")
                if existing_anchor is not None:
                    existing_anchor.set(f"{{{xlink_ns}}}href", target_href)
                    existing_anchor.set("target", "_blank")
                    existing_anchor.set("rel", "noopener noreferrer")  # S-03
                    continue
                anchor: ET.Element = ET.Element(f"{{{svg_ns}}}a")
                anchor.set(f"{{{xlink_ns}}}href", target_href)
                anchor.set("target", "_blank")
                anchor.set("rel", "noopener noreferrer")  # S-03
                children: list[ET.Element] = list(node_group)
                for child in children:
                    node_group.remove(child)
                    anchor.append(child)
                node_group.append(anchor)
            return ET.tostring(root, encoding="unicode").strip()
        except ET.ParseError as error:
            self.logger.warning(f"⚠️ No se pudieron inyectar enlaces SVG en memoria: {error}")
            return _decode_markup(svg_bytes)
