"""Jerarquía centralizada de excepciones para util_bbdd.

Proporciona excepciones organizadas por categoría de error:
- ConnectionError: Errores de conexión y pool
- QueryError: Errores en ejecución de queries
- MetadataError: Errores en operaciones de metadatos
- ValidationError: Errores de validación
- DriverError: Errores de drivers

Desde 6.0.0 toda excepción de util_bbdd lleva ``code`` (identificador estable en mayúsculas) y ``params`` (datos del
error), para que quien la recibe componga el mensaje en su idioma: el texto de ``str(exc)`` sigue en español. Sin
``code`` explícito vale el de su clase (``default_code``: ``DumpConstraintError`` → ``DUMP_CONSTRAINT_ERROR``).
Catálogo: ``docs/api/error_codes.md``.
"""

from __future__ import annotations

import re

from collections.abc import Mapping
from pathlib import Path
from typing import Any, ClassVar, Literal

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def _class_code(name: str) -> str:
    """``DumpConstraintError`` → ``DUMP_CONSTRAINT_ERROR``."""
    return _CAMEL.sub("_", name).upper()


#: Familias de :attr:`DatabaseException.category` (7.1.0).
ErrorCategory = Literal["driver", "timeout", "config", "connection", "other"]


class DatabaseException(Exception):
    """Excepción base para todas las excepciones de util_bbdd.

    Attributes:
        code: Identificador estable del error (6.0.0); por defecto, el de la clase (:attr:`default_code`).
        params: Datos del error para componer el mensaje en otro idioma (6.0.0; copia propia, puede estar vacío).

    Example:
        >>> try:
        ...     MigrationPlanner("db2", "oracle")  # doctest: +SKIP
        ... except InvalidArgumentError as exc:
        ...     print(exc.code, dict(exc.params))  # doctest: +SKIP
        MIGRATE_SOURCE_ENGINE_UNSUPPORTED {'engine': 'db2', 'supported': [...]}
    """

    #: Código de las instancias sin ``code`` explícito: el nombre de la clase en mayúsculas con guiones bajos.
    default_code: ClassVar[str] = "DATABASE_EXCEPTION"
    #: Familia del error (7.1.0, util_bbdd_web G63), estable entre versiones menores: ``driver`` (falta o falla el
    #: driver), ``timeout``, ``config`` (argumentos o configuración no válidos), ``connection`` (no se pudo conectar)
    #: u ``other``. Las subclases la heredan; permite tratar los errores por familia sin enumerar clases. Un error puede
    #: llevar otra que la de su clase: un ``ConnectionError`` porque falta el driver es ``driver`` (11.3.0).
    category: ErrorCategory = "other"

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "default_code" not in cls.__dict__:
            cls.default_code = _class_code(cls.__name__)

    def __init__(
        self,
        message: str,
        operation: str | None = None,
        db_type: str | None = None,
        details: str | None = None,
        *,
        code: str | None = None,
        params: Mapping[str, object] | None = None,
        category: ErrorCategory | None = None,
    ) -> None:
        """Inicializa excepción con contexto de operación.

        Args:
            message: Mensaje de error principal
            operation: Tipo de operación (SELECT, INSERT, CONNECT, etc.)
            db_type: Tipo de base de datos (mariadb, oracle, etc.)
            details: Detalles adicionales del error
            code: Código estable (6.0.0); ``None`` = :attr:`default_code` de la clase.
            params: Datos del error (6.0.0).
            category: Familia de este error (11.3.0); ``None`` = la de su clase (:attr:`category`).
        """
        if category is not None:
            self.category = category
        self.code: str = code or type(self).default_code
        self.params: dict[str, object] = dict(params or {})  # copia: se puede serializar con pickle
        self.message: str = message
        self.operation: str = operation or "UNKNOWN"
        self.db_type: str = db_type or "UNKNOWN"
        self.details: str | None = details

        formatted_msg: str = f"{message}"
        if operation:
            formatted_msg += f" (Operación: {operation})"
        if db_type:
            formatted_msg += f" (BD: {db_type})"
        if details:
            formatted_msg += f" - {details}"

        super().__init__(formatted_msg)


def carried(error: BaseException) -> dict[str, Any]:
    """``code`` y ``params`` de ``error`` para relanzarlo envuelto en otra excepción sin perderlos (6.0.0).

    Example:
        >>> try:
        ...     validate(params)
        ... except ValueError as error:
        ...     raise DocumentationConfigError(str(error), **carried(error)) from error  # doctest: +SKIP
    """
    if isinstance(error, DatabaseException):
        return {"code": error.code, "params": error.params}
    return {}


def carried_argument(error: BaseException) -> dict[str, Any]:
    """Como :func:`carried`, solo si ``error`` es un argumento no válido.

    Al conectar, cualquier fallo se envuelve en :class:`ConnectionError`: así se distingue un parámetro incorrecto, que
    no se arregla reintentando.
    """
    return carried(error) if isinstance(error, InvalidArgumentError) else {}


# ============================================================================
# Categoría 1: Errores de Conexión y Pool
# ============================================================================


class ConnectionError(DatabaseException):
    """Error en conexión a base de datos."""

    category: ErrorCategory = "connection"


class PoolConnectionError(ConnectionError):
    """Error obteniendo/devolviendo conexión del pool."""

    pass


class PoolTimeoutError(ConnectionError):
    """Timeout esperando conexión disponible del pool."""

    category: ErrorCategory = "timeout"

    def __init__(
        self,
        message: str = "Timeout esperando conexión del pool",
        timeout_seconds: float | None = None,
        operation: str | None = None,
        db_type: str | None = None,
        *,
        code: str | None = None,
        params: Mapping[str, object] | None = None,
    ) -> None:
        details = f"Timeout: {timeout_seconds}s" if timeout_seconds is not None else None
        super().__init__(message, operation=operation, db_type=db_type, details=details, code=code, params=params)
        self.timeout_seconds = timeout_seconds


# ============================================================================
# Categoría 2: Errores en Ejecución de Queries
# ============================================================================


class QueryError(DatabaseException):
    """Error en ejecución de query."""

    pass


class QueryTimeoutError(QueryError):
    """Query excedió timeout permitido."""

    category: ErrorCategory = "timeout"


class QueryExecutionError(QueryError):
    """Error durante ejecución de query."""

    pass


class QueryNotFoundError(QueryError):
    """Query no encontrada en el registry."""

    pass


class QueryValidationError(QueryError):
    """Error validando parámetros de query."""

    pass


class QueryParameterError(QueryError):
    """Parámetro específico de query es inválido."""

    pass


# ============================================================================
# Categoría 3: Errores en Operaciones de Metadatos
# ============================================================================


class MetadataError(DatabaseException):
    """Error en operación de metadatos."""

    pass


class MetadataFetchError(MetadataError):
    """Error obteniendo metadatos."""

    pass


class MetadataNormalizationError(MetadataError):
    """Error normalizando metadatos."""

    pass


class DDLBuildError(MetadataError):
    """Error constructuyendo sentencia DDL."""

    pass


# ============================================================================
# Categoría 4: Errores de Validación
# ============================================================================


class ValidationError(DatabaseException):
    """Error de validación."""

    category: ErrorCategory = "config"


class InvalidDatabaseType(ValidationError):
    """Tipo de base de datos no válido o no soportado."""

    pass


class InvalidConnectionConfig(ValidationError):
    """Configuración de conexión inválida."""

    pass


class InvalidQueryParameters(ValidationError):
    """Parámetros de query inválidos."""

    pass


class InvalidArgumentError(ValidationError, ValueError):
    """Un argumento o una opción de configuración no es válido (6.0.0).

    Sustituye a los ``ValueError`` que lanzaban las validaciones de la librería: también es ``ValueError``, así que
    ``except ValueError`` sigue funcionando. Cada ``raise`` lleva su ``code`` y sus ``params``
    (``docs/api/error_codes.md``).
    """

    pass


class InvalidArgumentTypeError(ValidationError, TypeError):
    """Un argumento no es del tipo esperado (6.0.0). También es ``TypeError``; ver :class:`InvalidArgumentError`."""

    pass


class MigrationPlanValidationError(ValidationError, ValueError):
    """``MigrationPlan.from_dict`` no acepta los datos (v4.3.0).

    Formato o versión desconocidos, campo ausente o de otro tipo, opciones del emitter inválidas, o el plan
    reconstruido no emite las mismas sentencias que el guardado (``statements_sha256``). También es ``ValueError``.
    """

    pass


# ============================================================================
# Categoría 5: Errores de Drivers
# ============================================================================


class DriverError(DatabaseException):
    """Error relacionado con drivers."""

    category: ErrorCategory = "driver"

    def __init__(
        self,
        message: str,
        driver_name: str | None = None,
        install_command: str | None = None,
        db_type: str | None = None,
        operation: str | None = None,
        details: str | None = None,
        *,
        code: str | None = None,
        params: Mapping[str, object] | None = None,
    ) -> None:
        self.driver_name = driver_name
        self.install_command = install_command
        extra: list[str] = []
        if driver_name:
            extra.append(f"Driver: {driver_name}")
        if install_command:
            extra.append(f"Instalar con: {install_command}")
        combined_details = " | ".join(extra) if extra else details
        super().__init__(
            message, operation=operation, db_type=db_type, details=combined_details, code=code, params=params
        )


class DriverNotFoundError(DriverError):
    """Driver requerido no está instalado."""

    pass


class DriverConfigurationError(DriverError):
    """Error configurando driver."""

    pass


# ============================================================================
# Errores Específicos de Operaciones
# ============================================================================


class DatabaseOperationError(DatabaseException):
    """Error genérico en operación de base de datos."""

    pass


class DatabaseConfigurationError(DatabaseException):
    """Error en configuración de SyncDatabaseManager."""

    category: ErrorCategory = "connection"


class PoolOpeningError(ConnectionError):
    """``SyncDatabaseManager`` no ha podido abrir el pool de conexiones (10.8.0).

    Se captura como ``ConnectionError``, igual que con ``use_pool=False``. Desde 11.0.0 no es
    ``DatabaseConfigurationError``, aunque conserva su código (``DATABASE_CONFIGURATION_ERROR``; en SQL Server,
    ``CONNECTION_ERROR``).
    El error del driver queda en ``__cause__``.
    """

    category: ErrorCategory = "connection"


# ============================================================================
# Categoría 6: Errores de Comparación de Esquemas (módulo comparar/)
# ============================================================================


class ComparerError(DatabaseException):
    """Excepción base para errores del módulo de comparación de esquemas.

    Captura cualquier error que ocurra durante comparación, validación o
    generación de reportes de diferencias de esquemas entre dos bases de datos.
    """

    pass


class SchemaDiffValidationError(ComparerError):
    """Error validando entrada o parámetros de comparación/reporte.

    Cubre:
    - Dialect SQL no soportado
    - Formato de reporte no soportado
    - Rutas de salida o parámetros inválidos
    - Parámetros mal tipados
    """

    pass


class MetadataIntrospectionError(ComparerError):
    """Error obteniendo metadatos via SQLAlchemy Inspector.

    Cubre:
    - Inspector.get_columns() falla (tabla no existe, sin permisos, etc.)
    - Inspector.get_pk_constraint(), get_foreign_keys() falla
    - Inspector.get_indexes() no soportado en dialect
    - Fetching de vistas, routines (procedures/functions) falla
    - get_view_definition() no soportado en dialect
    - DDL retrieval falla inesperadamente
    """

    pass


# ============================================================================
# Categoría 7: Errores de Generación de Documentación (módulo doc/)
# ============================================================================


class DocumentationError(DatabaseException):
    """Excepción base para errores del módulo de documentación (doc/).

    Captura cualquier error que ocurra durante la generación de documentación
    de base de datos en formatos Word, Excel o HTML.
    """

    pass


class DocumentationConfigError(DocumentationError, ValueError):
    """Error en configuración del generador documental.

    Cubre:
    - Formato de salida no soportado
    - ``imprimir`` que no es un diccionario
    - Fichero de cabeceras inexistente o mal formado
    - Ruta de plantilla Word inválida o inexistente

    Hereda también de ``ValueError`` (como :class:`AuditConfigError`): hasta 0.40 ``DatabaseDocumentation`` lanzaba
    ``ValueError`` por estos casos y quien lo capturaba así sigue funcionando.
    """

    category: ErrorCategory = "config"


class DocumentationRenderError(DocumentationError):
    """Error generando un documento de salida.

    Cubre:
    - WordGenerator / ExcelGenerator / HtmlGenerator falla al escribir
    - I/O error escribiendo archivo de salida

    La excepción original queda en ``__cause__``. Los errores de base de datos (leer el catálogo) no se envuelven:
    llegan con su propia clase (``DatabaseOperationError``…).
    """


class GraphvizRenderError(DocumentationRenderError, RuntimeError):
    """Graphviz (``dot``) terminó con error o por una señal al dibujar un diagrama (7.1.0; util_bbdd_web G62).

    Código ``DOC_GRAPHVIZ_FAILED`` y ``params`` con ``table`` (tabla del diagrama), ``returncode`` (negativo = señal)
    y ``stderr`` (primera línea no vacía). El ``graphviz.CalledProcessError`` original queda en ``__cause__``.

    Hereda también de ``RuntimeError``: hasta 7.0 se lanzaba un ``RuntimeError`` y quien lo capturaba así (los
    renderers de Word y HTML, que siguen con el resto del documento) sigue funcionando.
    """

    default_code: ClassVar[str] = "DOC_GRAPHVIZ_FAILED"


# ============================================================================
# Categoría 8: Errores del módulo dump/
# ============================================================================


class DumpError(DatabaseException):
    """Excepción base para errores del módulo de volcado de datos (dump/).

    Cubre errores de orquestación, lectura de origen, escritura en destino,
    gestión de constraints y generación de informes Excel.
    """

    pass


class DumpConstraintError(DumpError):
    """Error desactivando o reactivando constraints en la BD destino."""

    pass


class DumpPlanChangedError(DumpError):
    """El volcado ya no es el revisado: ``DumpOrchestrator.run(expected_fingerprint=…)`` con otra huella (9.1.0).

    Se lanza antes de escribir nada en el destino (ni constraints, ni índices, ni filas): las tablas, columnas, orden de
    carga o ciclos cambiaron desde la vista previa (:meth:`DumpPlan.fingerprint`). Código ``DUMP_PLAN_CHANGED_ERROR``.

    Attributes:
        expected: Huella que se pidió.
        actual: Huella del plan actual.

    Examples:
        >>> try:
        ...     DumpOrchestrator(config).run(expected_fingerprint=revisada)  # doctest: +SKIP
        ... except DumpPlanChangedError as exc:
        ...     nueva = exc.actual  # repetir la vista previa
    """

    def __init__(
        self,
        message: str,
        *,
        expected: str = "",
        actual: str = "",
        code: str | None = None,
        params: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(message, code=code, params=params or {"expected": expected, "actual": actual})
        self.expected: str = expected
        self.actual: str = actual


class DumpReportError(DumpError):
    """Error generando el informe Excel de auditoría del volcado.

    Cuando la lanza ``DumpOrchestrator.run()``, la carga ya ha terminado: ``result`` conserva el ``DumpResult`` completo
    (tablas, constraints, PK sync, auditoría) para que el llamador no lo pierda. Su ``report`` es la ruta prevista del
    informe, que no llegó a crearse.

    Attributes:
        output_path: Ruta prevista del informe, o ``None`` si falló antes de calcularla.
        result: ``DumpResult`` del volcado, o ``None`` si el error no viene de ``run()``. Tipado como ``Any`` porque
            ``_core`` no puede importar de ``dump`` (capas de ``docs/architecture.md``).

    Examples:
        >>> try:
        ...     result = DumpOrchestrator(config).run()
        ... except DumpReportError as exc:
        ...     result = exc.result  # la carga se completó; solo falta el Excel
    """

    def __init__(
        self,
        message: str,
        *,
        output_path: Path | None = None,
        code: str | None = None,
        params: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(message, code=code, params=params)
        self.output_path: Path | None = output_path
        self.result: Any = None


# ============================================================================
# Auditoría de operaciones bulk (bulk/)
# ============================================================================


class AuditError(DatabaseException):
    """Excepción base para la auditoría de ``bulk`` (CSV de ``AuditManager``).

    Hereda de ``DatabaseException`` desde v0.18.0: antes heredaba de ``Exception`` y un ``except DatabaseException`` no
    la capturaba. Se lanza al configurar la auditoría, al leer o validar el CSV y, con ``audit_strict=True``, al no poder
    escribirlo.
    """


class AuditConfigError(AuditError, ValueError):
    """Error en configuración de auditoría.

    Hereda también de ``ValueError`` (H8, audit-code 2026-09-25): ``AuditCsvRepository.validar_ruta`` lanzaba
    ``ValueError`` y quien lo capturaba así sigue funcionando.
    """

    category: ErrorCategory = "config"


class AuditFileError(AuditError):
    """Error en archivo de auditoría."""


class AuditDataError(AuditError):
    """Error en datos de auditoría."""


class AuditExportError(AuditDataError, OSError):
    """No se pudo escribir un informe de auditoría (p.ej. ``auditoria.xlsx`` abierto en Excel, disco lleno).

    Hereda también de ``OSError``: ``exportar_resumen_excel`` dejaba salir el ``OSError`` sin envolver, y quien lo
    captura así sigue funcionando; como ``AuditDataError`` da el mismo contrato que las exportaciones JSON y HTML.
    """


class AuditValidationError(AuditError):
    """Error en validación de parámetros."""


# ============================================================================
# Carga masiva paralela (bulk/)
# ============================================================================


class ParallelLoadError(DatabaseOperationError):
    """Alguna partición de una carga paralela de ``BulkCrud`` falló (v3.0.0, ``ParallelOptions``).

    La carga paralela no es atómica: las particiones que terminaron bien **quedan confirmadas**. ``result`` es el
    ``ParallelLoadResult`` (filas por partición, errores, contadores de auditoría) para decidir qué reintentar.

    Attributes:
        result: ``ParallelLoadResult`` de la carga. Tipado como ``Any`` porque ``_core`` no puede importar de ``bulk``.

    Examples:
        >>> try:
        ...     crud.bulk_insert_from_df(df, "ventas", generar_sql=False)
        ... except ParallelLoadError as exc:
        ...     fallidas = [pr.index for pr in exc.result.partition_results if pr.error]
    """

    def __init__(
        self, message: str, *, result: Any = None, code: str | None = None, params: Mapping[str, object] | None = None
    ) -> None:
        super().__init__(message, code=code, params=params)
        self.result: Any = result


class MigrationStatementError(DatabaseOperationError):
    """Una sentencia de ``MigrationPlan.execute`` falló (v4.3.0; antes se lanzaba ``DatabaseOperationError``).

    El DDL no es atómico en MySQL, MariaDB ni Oracle (cada sentencia confirma): las sentencias anteriores **quedan
    aplicadas**. El mensaje es el de siempre (``Sentencia 3/12 del plan falló (CREATE TABLE …): …``).

    Attributes:
        position: Posición de la sentencia que falló (desde 1).
        total: Sentencias del plan.
        statement: La sentencia completa.
        result: ``ExecutionResult`` hasta el fallo (``applied``, ``failures``). ``Any`` porque ``_core`` no importa
            de ``migrate``.

    Examples:
        >>> try:
        ...     plan.execute(target_manager)
        ... except MigrationStatementError as exc:
        ...     print(exc.position, exc.statement)
    """

    def __init__(
        self,
        message: str,
        operation: str | None = None,
        db_type: str | None = None,
        *,
        position: int = 0,
        total: int = 0,
        statement: str = "",
        result: Any = None,
        code: str | None = None,
        params: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(message, operation, db_type, code=code, params=params)
        self.position: int = position
        self.total: int = total
        self.statement: str = statement
        self.result: Any = result


class IndexRebuildError(DatabaseOperationError):
    """No se pudo reconstruir un índice único o una PK desactivados con ``disable_indexes="all"`` (v3.3.0).

    Casi siempre porque la carga trajo claves duplicadas: con ``"all"`` la unicidad no se comprueba durante la carga y
    la reconstrucción es la última comprobación. Se lanza después de intentar restaurar **todo** (los demás índices,
    las FK entrantes y las constraints). En PostgreSQL y SQL Server, dentro de ``bulk_session``, la excepción deshace la
    sesión entera (carga y DDL); en Oracle y MariaDB/MySQL el DDL ya confirmó y las filas quedan cargadas.

    Attributes:
        results: ``IndexActionResult`` de todos los índices (``action="failed"`` en los que no se reconstruyeron).
        duplicates: Por índice que falló, hasta 5 claves duplicadas encontradas (texto ``"valores → repeticiones"``).
        recovery_ddl: Por índice (único o no) o FK que se borró para la carga y no se pudo recrear (PostgreSQL,
            MariaDB/MySQL InnoDB y, desde 4.0.0, índices únicos sin constraint de Oracle), el DDL para recrearlo a mano
            una vez quitados los duplicados.

    Examples:
        >>> try:
        ...     with crud.bulk_session(), crud.maintenance_scope("ventas", disable_indexes="all"):
        ...         crud.bulk_insert_from_df(df, "ventas", generar_sql=False)
        ... except IndexRebuildError as exc:
        ...     print(exc.duplicates)
    """

    def __init__(
        self,
        message: str,
        *,
        results: Any = None,
        duplicates: dict[str, list[str]] | None = None,
        recovery_ddl: dict[str, str] | None = None,
        code: str | None = None,
        params: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(message, code=code, params=params)
        self.results: Any = results
        self.duplicates: dict[str, list[str]] = duplicates or {}
        self.recovery_ddl: dict[str, str] = recovery_ddl or {}


# ============================================================================
# Cancelación de operaciones largas (progress/)
# ============================================================================


class OperationCancelledError(DatabaseException):
    """Una operación larga se ha parado porque su ``CancellationToken`` se canceló (v4.1.0).

    La operación la lanza en un punto seguro (entre tablas, formatos, lotes o sentencias) después de dejar el destino
    coherente: lo que ya se confirmó queda confirmado y lo que se desactivó para trabajar (constraints, índices) se
    restaura. Qué queda hecho lo documenta cada operación.

    Attributes:
        cancelled_operation: Operación cancelada (``"documentation"``, ``"dump"``…, como ``ProgressEvent.operation``).
        phase: Fase en la que se detectó la cancelación (vacía si no se conoce).
        result: Lo que la operación llegó a hacer, si lo da: el ``ExecutionResult`` de ``MigrationPlan.execute``
            (10.0.0). ``None`` en el resto. ``Any`` porque ``_core`` no importa de los módulos que la lanzan.

    Examples:
        >>> from util_bbdd.progress import CancellationToken
        >>> token = CancellationToken()
        >>> token.cancel()
        >>> try:
        ...     token.raise_if_cancelled("dump", "tables")
        ... except OperationCancelledError as exc:
        ...     print(exc.cancelled_operation, exc.phase)
        dump tables
    """

    def __init__(
        self,
        message: str,
        *,
        phase: str = "",
        cancelled_operation: str = "",
        code: str | None = None,
        params: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(message, code=code, params=params)
        self.phase: str = phase
        self.cancelled_operation: str = cancelled_operation
        self.result: Any = None


# Las clases se definen aquí, pero su ruta pública es util_bbdd.exceptions (API 1.0): es la que muestran trazas, repr y
# logs, y la que guarda pickle. Los pickles con la ruta antigua (util_bbdd._core.exceptions.X) se siguen cargando.
_PUBLIC_MODULE = "util_bbdd.exceptions"


def _set_public_module() -> None:
    """Asigna ``_PUBLIC_MODULE`` como ``__module__`` de las excepciones de este módulo (sin variables de bucle globales)."""
    for value in globals().values():
        if isinstance(value, type) and issubclass(value, DatabaseException):
            value.__module__ = _PUBLIC_MODULE


_set_public_module()


__all__ = [
    # Base
    "DatabaseException",
    # Conexión
    "ConnectionError",
    "PoolConnectionError",
    "PoolOpeningError",
    "PoolTimeoutError",
    # Query
    "QueryError",
    "QueryTimeoutError",
    "QueryExecutionError",
    "QueryNotFoundError",
    "QueryValidationError",
    "QueryParameterError",
    # Metadatos
    "MetadataError",
    "MetadataFetchError",
    "MetadataNormalizationError",
    "DDLBuildError",
    # Validación
    "ValidationError",
    "InvalidDatabaseType",
    "InvalidConnectionConfig",
    "InvalidQueryParameters",
    "InvalidArgumentError",
    "InvalidArgumentTypeError",
    "MigrationPlanValidationError",
    "MigrationStatementError",
    # Drivers
    "DriverError",
    "DriverNotFoundError",
    "DriverConfigurationError",
    # Genéricos
    "DatabaseOperationError",
    "DatabaseConfigurationError",
    # Comparación de esquemas
    "ComparerError",
    "SchemaDiffValidationError",
    "MetadataIntrospectionError",
    # Documentación
    "DocumentationError",
    "DocumentationConfigError",
    "DocumentationRenderError",
    # Volcado de datos
    "DumpError",
    "DumpConstraintError",
    "DumpPlanChangedError",
    "DumpReportError",
    # Auditoría de bulk
    "AuditError",
    "AuditConfigError",
    "AuditFileError",
    "AuditDataError",
    "AuditExportError",
    "AuditValidationError",
    # Carga masiva paralela
    "ParallelLoadError",
    "IndexRebuildError",
    # Cancelación
    "OperationCancelledError",
]
