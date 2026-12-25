"""Helpers internos para nombres y rutas de salida documental."""

from __future__ import annotations

import logging
import re
import time

from datetime import datetime
from pathlib import Path

from util_bbdd._core.exceptions import InvalidArgumentError, InvalidArgumentTypeError

from ...application.ports import ConnectionParams, OutputCache, OutputNamingContextPort, OutputPolicyPort
from ...domain.services import DocumentationContextDomainService

_logger: logging.Logger = logging.getLogger(__name__)

#: Caracteres que no pueden ir en el nombre automático de la carpeta: espacio, barras, los prohibidos en Windows
#: (``<>:"|?*``) y los de control.
_UNSAFE_NAME_CHARS: re.Pattern[str] = re.compile(r'[ /\\<>:"|?*\x00-\x1f]')

_DEFAULT_SUPPORTED_OUTPUT_FORMATS: set[str] = {"word", "excel", "html", "markdown"}
_DEFAULT_FORMAT_FOLDER_MAP: dict[str, str] = {
    "html": "HTML",
    "word": "WORD",
    "excel": "EXCEL",
    "markdown": "MARKDOWN",  # 5.3.0
}
#: Alias aceptados en ``formatos`` (5.3.0): ``"md"`` → ``"markdown"``
_FORMAT_ALIASES: dict[str, str] = {"md": "markdown"}
#: Extensiones que se quitan de ``fichero_salida``. Otro punto es parte del nombre: ``informe v1.2``, ``ventas.2023``.
_OUTPUT_EXTENSIONS: frozenset[str] = frozenset({".docx", ".xlsx", ".html", ".md"})


class DocumentationOutputRuntime(OutputPolicyPort):
    """Servicio OO para reglas de nombres y rutas de salida documental."""

    def __init__(
        self,
        *,
        supported_output_formats: set[str] | None = None,
        format_folder_map: dict[str, str] | None = None,
    ) -> None:
        self._supported_output_formats: set[str] = set(supported_output_formats or _DEFAULT_SUPPORTED_OUTPUT_FORMATS)
        self._format_folder_map: dict[str, str] = dict(format_folder_map or _DEFAULT_FORMAT_FOLDER_MAP)

    def normalize_sqlite_identifier(self, identifier: str) -> str:
        """Normaliza un identificador SQLite extrayendo el nombre de fichero."""
        normalized_identifier: str = identifier.replace("\\", "/")
        sqlite_name: str = normalized_identifier.split("/")[-1] if normalized_identifier else ""
        if sqlite_name.lower().endswith(".sqlite"):
            sqlite_name = sqlite_name[:-7]
        elif sqlite_name.lower().endswith(".db"):
            sqlite_name = sqlite_name[:-3]
        return sqlite_name or "sqlite"

    def resolve_output_filename_identifier(self, db_type: str, database: str, conn_params: ConnectionParams) -> str:
        """Resuelve el identificador base del fichero de salida."""
        identifier: str = str(database or "").strip()
        if db_type == "oracle":
            oracle_user: str = str(conn_params.get("user", "") or "").strip()
            identifier = oracle_user or identifier
        elif not identifier:
            fallback_user: str = str(conn_params.get("user", "") or "").strip()
            identifier = fallback_user or identifier

        if not identifier:
            identifier = db_type

        if db_type == "sqlite":
            identifier = self.normalize_sqlite_identifier(identifier)

        return identifier

    def generate_auto_output_filename(
        self,
        *,
        db_type: str,
        database: str,
        conn_params: ConnectionParams,
        output_dir: Path,
        output_cache: OutputCache,
        batch_window_seconds: int,
        current_time: float | None = None,
        current_datetime: datetime | None = None,
    ) -> Path:
        """Genera un nombre automático ``<base de datos>-<fecha_hora>``, reutilizable dentro de una ventana temporal.

        Con ``batch_window_seconds`` > 0, una generación de la misma base de datos dentro de la ventana reutiliza el
        nombre anterior (misma carpeta). Con ``0`` (por defecto desde 5.0.0, G2 de util_bbdd_web) nunca se reutiliza:
        si el nombre ya se dio en ese segundo o la carpeta ya existe en ``output_dir``, lleva un sufijo ``-2``, ``-3``…
        """
        resolved_datetime: datetime = current_datetime or datetime.now()
        timestamp: str = resolved_datetime.strftime("%Y%m%d_%H%M%S")
        normalized_conn_params: ConnectionParams = conn_params if isinstance(conn_params, dict) else {}
        identifier: str = self.resolve_output_filename_identifier(db_type, database, normalized_conn_params)
        # Hotfix 2026-10-11: también los caracteres prohibidos en Windows (``:memory:`` daba WinError 123).
        safe_identifier: str = _UNSAFE_NAME_CHARS.sub("_", identifier)
        # 4.1.0 (util_bbdd_web G2): la clave lleva el servidor, no solo el nombre. Antes, dos bases de datos con el
        # mismo nombre en servidores distintos (o dos ficheros SQLite homónimos) compartían carpeta dentro de la
        # ventana. Nunca lleva credenciales.
        cache_key: tuple[str, ...] = (
            str(output_dir),
            db_type,
            str(normalized_conn_params.get("host", "") or ""),
            str(normalized_conn_params.get("port", "") or ""),
            str(database or ""),
            safe_identifier,
        )
        now: float = current_time if current_time is not None else time.time()
        cached: tuple[float, str] | None = output_cache.get(cache_key)
        if cached is not None and batch_window_seconds > 0:
            cached_at, cached_name = cached
            if now - cached_at <= batch_window_seconds:
                age_seconds: int = int(now - cached_at)
                _logger.debug(
                    f"📦 Reutilizando nombre de carpeta de documentación "
                    f"(en cache hace {age_seconds} s, ventana: {batch_window_seconds} s): {cached_name}"
                )
                return Path(cached_name)

        generated_name: str = f"{safe_identifier}-{timestamp}"
        if batch_window_seconds == 0:
            generated_name = self._unique_auto_name(generated_name, output_dir, cached[1] if cached else None)
        output_cache[cache_key] = (now, generated_name)
        _logger.debug(
            f"✨ Generando nuevo nombre de carpeta de documentación "
            f"(cache: {safe_identifier}, ventana: {batch_window_seconds} s): {generated_name}"
        )
        return Path(generated_name)

    @staticmethod
    def _unique_auto_name(base_name: str, output_dir: Path, last_name: str | None) -> str:
        """``base_name`` o ``base_name-N``, distinto del último nombre dado y de las carpetas que ya hay en disco.

        Sin ventana de agrupación, dos generaciones en el mismo segundo daban el mismo nombre y compartían carpeta.
        ``last_name`` es el último nombre dado a la misma base de datos en este proceso (la caché); el disco cubre lo
        generado antes por otro proceso.
        """
        number: int = 1
        if last_name == base_name:
            number = 2
        elif last_name is not None and last_name.startswith(f"{base_name}-"):
            suffix: str = last_name[len(base_name) + 1 :]
            if suffix.isdigit():
                number = int(suffix) + 1
        candidate: str = base_name if number == 1 else f"{base_name}-{number}"
        while (output_dir / candidate).exists():
            number += 1
            candidate = f"{base_name}-{number}"
        return candidate

    def resolve_document_output_filename(
        self,
        *,
        fichero_salida: Path | None,
        db_manager: OutputNamingContextPort,
        output_dir: Path,
        output_cache: OutputCache,
        batch_window_seconds: int,
    ) -> Path:
        """Resuelve el nombre base de salida, reutilizando autogeneración cuando no se informa uno explícito."""
        if fichero_salida is not None:
            return fichero_salida

        raw_conn_params = getattr(db_manager, "conn_params", None)
        conn_params: ConnectionParams = raw_conn_params if isinstance(raw_conn_params, dict) else {}
        return self.generate_auto_output_filename(
            db_type=str(getattr(db_manager, "db_type", "") or ""),
            database=str(getattr(db_manager, "database", "") or ""),
            conn_params=conn_params,
            output_dir=output_dir,
            output_cache=output_cache,
            batch_window_seconds=batch_window_seconds,
        )

    def normalize_output_formats(self, formatos: list[str] | None) -> list[str]:
        """Normaliza y valida formatos de salida solicitados."""
        if formatos is None:
            return ["word"]

        if not isinstance(formatos, list):
            raise InvalidArgumentTypeError(
                "formatos debe ser una lista de strings", code="DOC_FORMATS_NOT_A_LIST", params={}
            )

        normalized: list[str] = []
        seen: set[str] = set()
        for raw_format in formatos:
            normalized_format: str = str(raw_format or "").strip().lower()
            normalized_format = _FORMAT_ALIASES.get(normalized_format, normalized_format)
            if not normalized_format:
                continue
            if normalized_format not in self._supported_output_formats:
                raise InvalidArgumentError(
                    f"Formato no soportado: {raw_format}. Use 'word', 'excel', 'html' o 'markdown'",
                    code="DOC_FORMAT_UNSUPPORTED",
                    params={"format": str(raw_format), "supported": ["word", "excel", "html", "markdown"]},
                )
            if normalized_format in seen:
                continue
            seen.add(normalized_format)
            normalized.append(normalized_format)

        if not normalized:
            raise InvalidArgumentError(
                "No se informaron formatos validos en 'formatos'", code="DOC_FORMATS_EMPTY", params={}
            )

        return normalized

    def get_execution_root_name(self, fichero_salida: Path) -> str:
        """Obtiene el nombre de la carpeta raiz por ejecucion."""
        return self._name_without_extension(fichero_salida)

    def get_output_base_filename(self, fichero_salida: Path) -> str:
        """Obtiene el nombre base de archivo para salidas de documento."""
        return self._name_without_extension(fichero_salida)

    @staticmethod
    def _name_without_extension(fichero_salida: Path) -> str:
        """Nombre sin carpetas ni la extensión de un formato; sin puntos ni espacios al final (Windows los quita)."""
        known: bool = fichero_salida.suffix.lower() in _OUTPUT_EXTENSIONS
        name: str = fichero_salida.stem if known else fichero_salida.name
        return name.strip().rstrip(". ") or "documentacion"

    def ensure_execution_root(self, directorio_salida: Path, fichero_salida: Path) -> Path:
        """Crea si no existe la carpeta raiz por ejecucion."""
        execution_root: Path = directorio_salida / self.get_execution_root_name(fichero_salida)
        execution_root.mkdir(parents=True, exist_ok=True)
        return execution_root

    def get_format_output_dir(self, directorio_salida: Path, fichero_salida: Path, formato: str) -> Path:
        """Resuelve y crea la carpeta del formato solicitado."""
        execution_root: Path = self.ensure_execution_root(directorio_salida, fichero_salida)
        normalized: str = str(formato or "").strip().lower()
        if normalized not in self._format_folder_map:
            raise InvalidArgumentError(
                f"Formato no soportado para salida: {formato}",
                code="DOC_FORMAT_UNSUPPORTED",
                params={"format": str(formato), "supported": ["word", "excel", "html", "markdown"]},
            )

        output_dir: Path = execution_root / self._format_folder_map[normalized]
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir

    def resolve_generator_database_context(
        self,
        *,
        db_type: str,
        database: str,
        conn_params: ConnectionParams,
        query_context_database: str,
    ) -> str:
        """Resuelve el identificador mostrado en generadores y metadatos."""
        return DocumentationContextDomainService.resolve_database_context(
            db_type=db_type,
            database=database,
            conn_params=conn_params,
            query_context_database=query_context_database,
        )


__all__: list[str] = [
    "DocumentationOutputRuntime",
]
