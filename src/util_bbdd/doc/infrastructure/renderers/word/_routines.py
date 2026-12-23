"""Secciones de procedures, funciones y otras rutinas del documento Word.

Separado de ``word_generator`` en 9.9.2 (división de ficheros grandes) sin cambios en el documento generado.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from docx.shared import Pt

from ....._core.exceptions import DatabaseException
from ....._core.export_safety import safe_text
from ...runtime.headers_runtime import DocumentationHeadersRuntime
from ..shared.generator_shared import GeneratorRoutineRuntime

if TYPE_CHECKING:
    from docx.document import Document
    from docx.text.paragraph import Paragraph
    from docx.text.run import Run

    from ....._core.i18n import Translator
    from ....application.ports import DocumentationManagerPort, HeadersConfig


class RoutineSections:
    """DDL y parámetros de cada rutina; las tablas y los avisos los escribe el generador."""

    def __init__(
        self,
        headers: HeadersConfig,
        translator: Translator,
        *,
        add_table: Callable[..., None],
        add_empty_section: Callable[[Document, str, str], None],
    ) -> None:
        self.headers: HeadersConfig = headers
        self._tr: Translator = translator
        self._add_table = add_table
        self._add_empty_section = add_empty_section

    def add_routines_sections(
        self,
        document: Document,
        routines: list[tuple[Any, ...]],
        data_provider: DocumentationManagerPort,
        include_procedures: bool,
        include_functions: bool,
        include_ddl: bool,
    ) -> None:
        """Agrega secciones de procedures, funciones y otras rutinas al documento."""
        procedures, functions = GeneratorRoutineRuntime.split_by_type(routines)

        if include_procedures and procedures:
            self._add_routine_type_section(
                document=document,
                routines=procedures,
                routine_type=self._tr.t("doc.inventory.procedures"),
                data_provider=data_provider,
                include_ddl=include_ddl,
            )

        if include_functions and functions:
            self._add_routine_type_section(
                document=document,
                routines=functions,
                routine_type=self._tr.t("doc.inventory.functions"),
                data_provider=data_provider,
                include_ddl=include_ddl,
            )

        self._add_other_routines_section(
            document=document,
            routines=routines,
            data_provider=data_provider,
            include_ddl=include_ddl,
        )

    def _add_routine_type_section(
        self,
        document: Document,
        routines: list[tuple[Any, ...]],
        routine_type: str,
        data_provider: DocumentationManagerPort,
        include_ddl: bool,
    ) -> None:
        """Agrega rutinas de un tipo específico (Procedures o Funciones)."""
        document.add_heading(safe_text(routine_type), level=1)
        for routine in routines:
            routine_name, routine_type_normalized, routine_comment = GeneratorRoutineRuntime.normalize_entry(routine)
            self._add_routine_section(
                document=document,
                routine_name=routine_name,
                routine_type=routine_type_normalized,
                comentario=routine_comment,
                data_provider=data_provider,
                include_ddl=include_ddl,
            )

    def _add_other_routines_section(
        self,
        document: Document,
        routines: list[tuple[Any, ...]],
        data_provider: DocumentationManagerPort,
        include_ddl: bool,
    ) -> None:
        """Procesa rutinas que no son PROCEDURE ni FUNCTION."""
        for routine in routines:
            routine_name, routine_type, routine_comment = GeneratorRoutineRuntime.normalize_entry(routine)
            if routine_type in {"PROCEDURE", "FUNCTION"}:
                continue
            self._add_routine_section(
                document=document,
                routine_name=routine_name,
                routine_type=routine_type,
                comentario=routine_comment,
                data_provider=data_provider,
                include_ddl=include_ddl,
            )

    def _add_routine_section(
        self,
        document: Document,
        routine_name: str,
        routine_type: str,
        comentario: str,
        data_provider: DocumentationManagerPort,
        include_ddl: bool,
    ) -> None:
        """Agrega una sección para una rutina (procedure/función)."""
        document.add_page_break()
        document.add_heading(safe_text(f"{routine_type.title()}: {routine_name}"), level=2)
        document.add_paragraph(safe_text(self._tr.t("doc.label.type", type=routine_type.title())))
        document.add_paragraph(safe_text(f"{self._tr.t('doc.label.comment')} {comentario if comentario else ''}"))

        if include_ddl:
            try:
                ddl: str = data_provider.get_routine_ddl(routine_name, routine_type)
                text_ddl: str = ddl if ddl is not None else ""
                document.add_heading("DDL", level=3)
                paragraph: Paragraph = document.add_paragraph()
                run: Run = paragraph.add_run(safe_text(text_ddl))
                run.font.name = "Courier New"
                run.font.size = Pt(10.5)
                paragraph.style = "No Spacing"
                document.add_paragraph("")
            except DatabaseException:
                document.add_paragraph(f"⚠️ {self._tr.t('doc.error.routine_ddl')}")

        self._add_routine_parameters_section(
            document=document,
            routine_name=routine_name,
            routine_type=routine_type,
            data_provider=data_provider,
        )

    def _add_routine_parameters_section(
        self,
        document: Document,
        routine_name: str,
        routine_type: str,
        data_provider: DocumentationManagerPort,
    ) -> None:
        """Agrega la tabla de parámetros de una rutina."""
        try:
            parameters = data_provider.get_routine_parameters(routine_name, routine_type)
        except DatabaseException:
            self._add_empty_section(
                document,
                self._tr.t("doc.section.parameters"),
                f"{self._tr.t('doc.error.routine_parameters')}.",
            )
            return

        if not parameters:
            self._add_empty_section(document, self._tr.t("doc.section.parameters"), self._tr.t("doc.empty.parameters"))
            return

        headers = self.headers.get("PARAMETROS_RUTINA") or DocumentationHeadersRuntime.default_headers(
            self._tr.locale, "PARAMETROS_RUTINA"
        )
        rows = GeneratorRoutineRuntime.parameter_rows(parameters)
        self._add_table(document, self._tr.t("doc.section.parameters"), headers, rows)
