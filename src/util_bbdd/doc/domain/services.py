"""Servicios puros de dominio para decisiones de documentación."""

from __future__ import annotations

from pathlib import PureWindowsPath
from typing import Any


class DocumentationContextDomainService:
    """Resuelve contexto lógico de base de datos de forma determinista."""

    @staticmethod
    def resolve_database_context(
        *,
        db_type: str,
        database: str,
        conn_params: dict[str, Any],
        query_context_database: str,
    ) -> str:
        """Resuelve el identificador mostrado en generadores y metadatos."""
        normalized_db_type: str = str(db_type or "").strip().lower() or "unknown"
        resolved_context: str = str(query_context_database or "").strip()
        if normalized_db_type == "sqlite":
            # Solo el nombre del fichero (10.2.0, DC-15): la ruta descubre el usuario y las carpetas del equipo, y este
            # valor sale en los títulos. ``PureWindowsPath`` separa por las dos barras.
            location = resolved_context or str(database or "").strip()
            return PureWindowsPath(location).name or normalized_db_type
        if resolved_context:
            return resolved_context

        database_value: str = str(database or "").strip()
        user_value: str = str(conn_params.get("user", "") or "").strip()
        schema_value: str = str(conn_params.get("schema", "") or "").strip()

        context_resolver: dict[str, str] = {
            "oracle": user_value or database_value or normalized_db_type,
            "postgresql": schema_value or database_value or "public",
            "hsqldb": schema_value or database_value or "PUBLIC",
            "sqlserver": schema_value or database_value or "dbo",
        }

        return context_resolver.get(normalized_db_type, database_value or user_value or normalized_db_type)


class DocumentationGraphDomainService:
    """Reglas de dominio del generador de grafos de la documentación."""

    GRAPH_FORMATS: frozenset[str] = frozenset({"word", "html"})

    @staticmethod
    def needs_graph_generator(*, formatos: list[str], print_config: dict[str, Any]) -> bool:
        """Si hay que crear el generador: ``grafo.enabled`` y algún formato que dibuja diagramas (Word, HTML)."""
        if not DocumentationGraphDomainService.GRAPH_FORMATS.intersection(formatos):
            return False
        graph_cfg: dict[str, Any] = print_config.get("grafo", {})
        return bool(graph_cfg.get("enabled", False))
