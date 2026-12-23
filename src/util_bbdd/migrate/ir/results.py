"""Resultados de comprobar el destino y de ejecutar o deshacer un ``MigrationPlan``.

Hasta 9.10.0 estaban en ``ir/models.py``, que los sigue exportando.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

ReferenceReason = Literal["table", "column", "type", "collation"]
"""Por qué no se puede crear una clave foránea hacia una tabla que el plan no crea (9.11.0).

- ``table``: la tabla no existe en el destino, o la conexión no la ve.
- ``column``: la tabla existe, pero le falta alguna de las columnas referenciadas.
- ``type``: el tipo no es compatible con el de la columna referenciada (MariaDB y MySQL).
- ``collation``: la intercalación de los textos es distinta (MariaDB, MySQL y SQL Server).
"""


@dataclass(frozen=True, slots=True)
class MissingReference:
    """Clave foránea del plan que el destino no puede crear porque falta lo que referencia (9.11.0).

    Attributes:
        table: Tabla del plan que tiene la clave.
        constraint: Nombre de la clave en el destino.
        columns: Columnas de la clave.
        ref_schema: Schema de la tabla referenciada **en el origen**; ``None`` en los planes guardados antes de 9.11.0.
        ref_table: Tabla referenciada.
        ref_columns: Columnas referenciadas.
        reason: Qué falta o no coincide (:data:`ReferenceReason`).
        detail: Explicación legible.
    """

    table: str
    constraint: str
    columns: tuple[str, ...]
    ref_schema: str | None
    ref_table: str
    ref_columns: tuple[str, ...]
    reason: ReferenceReason
    detail: str


@dataclass(frozen=True, slots=True)
class StatementFailure:
    """Sentencia de :meth:`MigrationPlan.execute` que falló (4.3.0).

    Attributes:
        position: Posición en el plan (desde 1).
        statement: La sentencia completa.
        error_type: Clase de la excepción del driver.
        message: Mensaje de la excepción del driver.
        detail: Causa que el servidor guarda aparte del error (``SHOW WARNINGS`` de MariaDB y MySQL); ``None`` si no
            añade nada (9.11.0).
        caused_by: Posición del fallo del que viene este, p. ej. el índice de una tabla que no se creó; ``None`` si es
            un fallo por sí mismo (9.11.0).
    """

    position: int
    statement: str
    error_type: str
    message: str
    detail: str | None = None
    caused_by: int | None = None


@dataclass(frozen=True, slots=True)
class SkippedStatement:
    """Clave foránea que ``execute(skip_missing_references=True)`` no envió (9.11.0).

    Attributes:
        position: Posición en el plan (desde 1).
        statement: La sentencia completa.
        reference: Lo que falta en el destino.
    """

    position: int
    statement: str
    reference: MissingReference


@dataclass(frozen=True, slots=True)
class ExecutionResult:
    """Resultado de :meth:`MigrationPlan.execute` (4.3.0).

    Attributes:
        statements: Sentencias del plan en orden de envío (con ``dry_run``, las que se enviarían).
        applied: Sentencias aplicadas con éxito (``0`` con ``dry_run``).
        failures: Sentencias que fallaron (con ``stop_on_error=True``, como mucho una).
        dry_run: ``True`` si no se envió nada al destino.
        applied_positions: Posiciones (desde 1) de las sentencias aplicadas; las que recibe
            :meth:`MigrationPlan.undo` (9.11.0).
        skipped: Claves foráneas no enviadas por ``skip_missing_references=True`` (9.11.0).
        pending_sql: Script con las sentencias de ``skipped``, para lanzarlo cuando exista lo que referencian; vacío si
            no se omitió ninguna (9.11.0).
    """

    statements: tuple[str, ...]
    applied: int = 0
    failures: tuple[StatementFailure, ...] = ()
    dry_run: bool = False
    applied_positions: tuple[int, ...] = ()
    skipped: tuple[SkippedStatement, ...] = ()
    pending_sql: str = ""

    @property
    def total(self) -> int:
        """Número de sentencias del plan, incluidas las omitidas."""
        return len(self.statements)

    @property
    def ok(self) -> bool:
        """``True`` si no falló ninguna sentencia (las omitidas no son fallos)."""
        return not self.failures


@dataclass(frozen=True, slots=True)
class TargetConflict:
    """Objeto del plan cuyo nombre ya usa un objeto del destino (4.3.0).

    Attributes:
        name: Nombre en el plan.
        kind: ``"table"`` o ``"view"`` (lo que crearía el plan).
        existing_name: Nombre en el destino (puede diferir en mayúsculas).
        existing_kind: ``"table"`` o ``"view"`` (lo que ya hay).
    """

    name: str
    kind: Literal["table", "view"]
    existing_name: str
    existing_kind: Literal["table", "view"]


@dataclass(frozen=True, slots=True)
class TargetCheck:
    """Resultado de :meth:`MigrationPlan.check_target` (4.3.0).

    Attributes:
        schema: Schema del destino comprobado.
        conflicts: Tablas y vistas del plan cuyo nombre ya existe en el destino (sin distinguir mayúsculas).
        views: Validación de las vistas del plan (``ViewValidationResult``) si se pidió ``validate_views``.
        objects: Tablas, índices y claves que el destino rechaza (``ObjectFailure``) si se pidió ``validate_objects``
            (9.7.0). Desde 9.11.0 no incluye las claves de ``missing_references``.
        objects_method: ``"transaction"`` si se crearon todos y se deshizo; ``"rules"`` si solo se comprobaron las
            reglas conocidas (MySQL, MariaDB y Oracle). ``None`` si no se pidió.
        objects_complete: ``False`` si quedaron objetos sin comprobar: siempre con ``"rules"``, y en SQL Server si
            rechaza muchos objetos con errores que deshacen la transacción.
        missing_references: Claves foráneas a tablas que el plan no crea y que el destino no podría crear (9.11.0).
            ``execute(skip_missing_references=True)`` las omite.
    """

    schema: str
    conflicts: tuple[TargetConflict, ...] = ()
    views: tuple[Any, ...] = ()
    objects: tuple[Any, ...] = ()
    objects_method: Literal["transaction", "rules"] | None = None
    objects_complete: bool = True
    missing_references: tuple[MissingReference, ...] = ()

    @property
    def partial(self) -> bool:
        """``True`` si se pidió ``validate_objects`` y no se pudieron comprobar todos los objetos (9.7.0)."""
        return self.objects_method is not None and not self.objects_complete

    @property
    def invalid_views(self) -> tuple[Any, ...]:
        """Vistas del plan que el destino rechaza (``valid is False``)."""
        return tuple(result for result in self.views if result.valid is False)

    @property
    def ok(self) -> bool:
        """``True`` sin conflictos, vistas inválidas, objetos rechazados ni referencias que falten."""
        return not self.conflicts and not self.invalid_views and not self.objects and not self.missing_references


__all__: list[str] = [
    "ExecutionResult",
    "MissingReference",
    "ReferenceReason",
    "SkippedStatement",
    "StatementFailure",
    "TargetCheck",
    "TargetConflict",
]
