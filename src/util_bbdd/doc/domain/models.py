"""Modelos de dominio para la ejecución documental."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .table_filter import TableFilter


@dataclass(slots=True, frozen=True)
class DocumentationSettings:
    """Configuración validada de una documentación (se resuelve sin consultar la base de datos)."""

    print_config: dict[str, Any]
    formatos: list[str]
    headers_config: dict[str, Any]
    headers: dict[str, list[str]]
    table_style: str


@dataclass(slots=True, frozen=True)
class DocumentationBootstrapState:
    """Estado inicial de una generación: la configuración, la salida y el inventario leído del catálogo."""

    settings: DocumentationSettings
    directorio_salida: Path
    fichero_salida: Path
    tablas: list[Any]
    vistas: list[Any]
    rutinas: list[Any]
    catalog: Any  # CatalogRows: filas neutras de la documentación desde el snapshot (D1)
    #: 5.5.0: filtro de ``imprimir["filtro"]`` (None = todas) y tablas de la frontera (vecinas por FK no documentadas)
    table_filter: TableFilter | None = None
    frontera: list[str] = field(default_factory=list)
    #: 9.9.0: tablas y vistas que quita el filtro (apartado «Qué no incluye este documento»)
    filtradas: tuple[int, int] = (0, 0)


@dataclass(slots=True, frozen=True)
class DocumentationFormatPlan:
    """Plan de salida para un formato documental concreto."""

    output_format: str
    output_path: Path
    include_graph_generator: bool


@dataclass(slots=True, frozen=True)
class EngineConditionsSection:
    """Sección «Condiciones del motor» (``EngineReadinessAdvisor``) ya preparada, igual para todos los formatos.

    Attributes:
        headers: Cabeceras de ``rows``.
        rows: (nivel, parámetro, valor actual, recomendación), por severidad descendente y parámetro.
        summary: (nivel, hallazgos) en orden CRITICAL, WARNING, INFO, OK, más los niveles desconocidos.
        metadata: (etiqueta, valor) para la trazabilidad: motor, momento de la verificación (UTC) y checks dinámicos.
        notices: Avisos que explican una tabla vacía o incompleta (origen no compatible, motor sin checks, sin
            conexión para los checks dinámicos, sin hallazgos).
    """

    headers: tuple[str, ...]
    rows: tuple[tuple[str, str, str, str], ...]
    summary: tuple[tuple[str, int], ...]
    metadata: tuple[tuple[str, str], ...]
    notices: tuple[str, ...]


@dataclass(slots=True, frozen=True)
class SchemaSection:
    """Apartado del esquema ya preparado, igual para todos los formatos (9.9.0).

    Attributes:
        key: Identificador estable (``triggers``, ``sequences``, ``scope``, ``checks``, ``indexes``).
        title: Título en el idioma de la generación.
        headers: Cabeceras de ``rows``.
        rows: Filas como texto.
        notices: Por qué no hay filas, qué no se pudo leer o qué no se incluye.
        code: ``(título, código)`` que se muestra detrás de la tabla (código de los triggers).
    """

    key: str
    title: str
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    notices: tuple[str, ...] = ()
    code: tuple[tuple[str, str], ...] = ()


@dataclass(slots=True, frozen=True)
class DocumentationResult:
    """Lo que ha generado :meth:`DatabaseDocumentation.generate`.

    Attributes:
        outputs: Ruta de cada formato generado: el ``.docx`` (con varios documentos Word, el nombre base al que se
            añade ``_partN``), el ``.xlsx`` o la carpeta del sitio HTML.
        tables: Tablas documentadas (las que deja ``imprimir["filtro"]``, si lo hay).
        views: Vistas documentadas.
        routines: Procedimientos y funciones.
        frontier: Tablas de la frontera del filtro (5.5.0): vecinas por FK de las documentadas que quedan fuera y no
            están excluidas expresamente; vacío sin filtro o con ``filtro.frontera = False``.
        stale_files: Ficheros de Word y HTML que ya estaban en la carpeta de salida con un nombre como los de la librería
            y que esta generación no ha escrito (11.2.0): lo normal es que sean de una anterior (una tabla que ya no
            existe, menos partes). No se borran: no se puede saber si alguien los ha puesto o cambiado.

    Examples:
        >>> result = DatabaseDocumentation(manager, Path("out"), formatos=["html"]).generate()
        >>> result.outputs["html"].name
        'HTML'
        >>> result.tables
        42
    """

    outputs: dict[str, Path]
    tables: int
    views: int
    routines: int
    frontier: tuple[str, ...] = ()
    stale_files: tuple[Path, ...] = ()
