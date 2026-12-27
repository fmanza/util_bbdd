"""Resultados de comprobar el destino y de ejecutar o deshacer un ``MigrationPlan``.

Hasta 9.10.0 estaban en ``ir/models.py``, que los sigue exportando.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

ReferenceReason = Literal["table", "column", "type", "collation"]
"""Por qué no se puede crear una clave foránea hacia una tabla que el plan no crea (10.0.0).

- ``table``: la tabla no existe en el destino, o la conexión no la ve.
- ``column``: la tabla existe, pero le falta alguna de las columnas referenciadas.
- ``type``: el tipo no es compatible con el de la columna referenciada (MariaDB y MySQL).
- ``collation``: la intercalación de los textos es distinta (MariaDB, MySQL y SQL Server).
"""


@dataclass(frozen=True, slots=True)
class MissingReference:
    """Clave foránea del plan que el destino no puede crear porque falta lo que referencia (10.0.0).

    Attributes:
        table: Tabla del plan que tiene la clave.
        constraint: Nombre de la clave en el destino.
        columns: Columnas de la clave.
        ref_schema: Schema de la tabla referenciada **en el origen**; ``None`` en los planes guardados antes de 10.0.0.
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
            añade nada (10.0.0).
        caused_by: Posición del fallo del que viene este, p. ej. el índice de una tabla que no se creó; ``None`` si es
            un fallo por sí mismo (10.0.0).
    """

    position: int
    statement: str
    error_type: str
    message: str
    detail: str | None = None
    caused_by: int | None = None


@dataclass(frozen=True, slots=True)
class SkippedStatement:
    """Clave foránea que ``execute(skip_missing_references=True)`` no envió (10.0.0).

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
            :meth:`MigrationPlan.undo` (10.0.0).
        skipped: Claves foráneas no enviadas por ``skip_missing_references=True`` (10.0.0).
        pending_sql: Script con las sentencias de ``skipped``, para lanzarlo cuando exista lo que referencian; vacío si
            no se omitió ninguna (10.0.0).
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


TextOrigin = Literal["plan", "server", "database"]
"""De dónde sale el charset o la collation de las tablas (10.0.0).

- ``plan``: los fija el plan (o el charset sale de la collation que fija).
- ``server``: la que el servidor tiene por defecto para el charset del plan.
- ``database``: los de la base de datos de destino.
"""


@dataclass(frozen=True, slots=True)
class TextSettings:
    """Charset y collation que tendrán las tablas del plan en el destino (10.0.0).

    Attributes:
        charset: Charset; ``None`` si el motor no lo separa de la collation (SQL Server) o no se sabe.
        collation: Collation; ``None`` si no se sabe o no se elige (Oracle).
        charset_origin: De dónde sale ``charset`` (ver :data:`TextOrigin`).
        collation_origin: De dónde sale ``collation``.
        exists: ``False`` si el servidor no tiene ese charset o esa collation, o no van juntos; ``None`` si no se sabe.
        unicode: ``False`` si algún carácter Unicode no cabe en esas columnas: se rechazará o se perderá al cargar los
            datos. ``None`` si no se sabe.
        database_charset: Charset de la base de datos, para compararlo.
        database_collation: Collation de la base de datos.
    """

    charset: str | None
    collation: str | None
    charset_origin: TextOrigin
    collation_origin: TextOrigin
    exists: bool | None
    unicode: bool | None
    database_charset: str | None
    database_collation: str | None


@dataclass(frozen=True, slots=True)
class LongKey:
    """Clave o índice que pasa del límite de InnoDB con el charset de las tablas (10.0.0; MariaDB y MySQL).

    Attributes:
        table: Tabla.
        key: Nombre del índice; ``"PRIMARY"`` en la clave primaria.
        columns: Columnas.
        size: Bytes que ocupa la clave.
        limit: Bytes que admite InnoDB con su tamaño de página habitual (16 KB).
        effect: ``"rejected"``: el servidor no la crea. ``"truncated"``: MariaDB indexa solo el principio. ``"hash"``:
            MariaDB crea la clave única con ``USING HASH``, que comprueba los duplicados pero no sirve para buscar por
            rangos.
    """

    table: str
    key: str
    columns: tuple[str, ...]
    size: int
    limit: int
    effect: Literal["rejected", "truncated", "hash"]


@dataclass(frozen=True, slots=True)
class TargetCheck:
    """Resultado de :meth:`MigrationPlan.check_target` (4.3.0).

    Attributes:
        schema: Schema del destino comprobado.
        conflicts: Tablas y vistas del plan cuyo nombre ya existe en el destino (sin distinguir mayúsculas).
        views: Validación de las vistas del plan (``ViewValidationResult``) si se pidió ``validate_views``.
        objects: Tablas, índices y claves que el destino rechaza (``ObjectFailure``) si se pidió ``validate_objects``
            (9.7.0). Desde 10.0.0 no incluye las claves de ``missing_references``.
        objects_method: ``"transaction"`` si se crearon todos y se deshizo; ``"rules"`` si solo se comprobaron las
            reglas conocidas (MySQL, MariaDB y Oracle). ``None`` si no se pidió.
        objects_complete: ``False`` si quedaron objetos sin comprobar: siempre con ``"rules"``, y en SQL Server si
            rechaza muchos objetos con errores que deshacen la transacción.
        missing_references: Claves foráneas a tablas que el plan no crea y que el destino no podría crear (10.0.0).
            ``execute(skip_missing_references=True)`` las omite.
        database: Base de datos comprobada, si se pidió ``validate_objects`` (10.0.0; en Oracle, el contenedor).
        text: Charset y collation que tendrán las tablas, si se pidió ``validate_objects`` (10.0.0).
        long_keys: Claves e índices demasiado largos, si se pidió ``validate_objects`` (10.0.0).
    """

    schema: str
    conflicts: tuple[TargetConflict, ...] = ()
    views: tuple[Any, ...] = ()
    objects: tuple[Any, ...] = ()
    objects_method: Literal["transaction", "rules"] | None = None
    objects_complete: bool = True
    missing_references: tuple[MissingReference, ...] = ()
    database: str | None = None
    text: TextSettings | None = None
    long_keys: tuple[LongKey, ...] = ()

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
        """``True`` sin conflictos, vistas inválidas, objetos o claves rechazados, referencias ni collation que falten."""
        return not (
            self.conflicts
            or self.invalid_views
            or self.objects
            or self.missing_references
            or any(key.effect == "rejected" for key in self.long_keys)
            or (self.text is not None and self.text.exists is False)
        )


UndoReason = Literal[
    "has_rows", "changed", "referenced", "missing", "table_not_created", "in_use", "unsupported", "error"
]
"""Por qué :meth:`MigrationPlan.undo` deja un objeto en el destino (10.0.0).

- ``has_rows``: la tabla tiene filas.
- ``changed``: sus columnas ya no son las del plan.
- ``referenced``: la usa otro objeto que se queda (otra tabla o, en PostgreSQL, una vista).
- ``missing``: ya no existe.
- ``table_not_created``: índice, clave o trigger puesto en una tabla que no creó esa ejecución.
- ``in_use``: secuencia de una tabla que se queda.
- ``unsupported``: rutina; no se borran.
- ``error``: el motor rechazó la comprobación o el borrado.
"""


@dataclass(frozen=True, slots=True)
class UndoneObject:
    """Objeto que :meth:`MigrationPlan.undo` borró, o que borraría con ``dry_run=True`` (10.0.0).

    Attributes:
        kind: ``"table"``, ``"view"`` o ``"sequence"``. Los índices, claves y triggers se van con su tabla.
        name: Nombre en el plan.
        statement: Sentencia de borrado.
    """

    kind: str
    name: str
    statement: str


@dataclass(frozen=True, slots=True)
class KeptObject:
    """Objeto que :meth:`MigrationPlan.undo` dejó en el destino (10.0.0).

    Attributes:
        kind: ``"table"``, ``"view"``, ``"sequence"``, ``"index"``, ``"foreign_key"``, ``"trigger"`` o ``"routine"``.
        name: Nombre en el plan; en una rutina, el principio de su sentencia.
        reason: Motivo (ver :data:`UndoReason`).
        detail: Explicación en una frase, o el mensaje del motor.
    """

    kind: str
    name: str
    reason: UndoReason
    detail: str


@dataclass(frozen=True, slots=True)
class UndoResult:
    """Resultado de :meth:`MigrationPlan.undo` (10.0.0).

    Attributes:
        schema: Schema o base de datos donde se ha borrado.
        undone: Lo borrado, en orden; con ``dry_run``, lo que se borraría.
        kept: Lo que se queda, con su motivo.
        dry_run: ``True`` si no se borró nada.
        interrupted: ``True`` si se canceló: puede quedar algo que no está en ``undone`` ni en ``kept`` (10.8.0).
    """

    schema: str
    undone: tuple[UndoneObject, ...] = ()
    kept: tuple[KeptObject, ...] = ()
    dry_run: bool = False
    interrupted: bool = False

    @property
    def complete(self) -> bool:
        """``True`` si no queda nada de lo creado (lo que ya no existía no cuenta)."""
        return not self.interrupted and all(item.reason == "missing" for item in self.kept)


__all__: list[str] = [
    "ExecutionResult",
    "KeptObject",
    "LongKey",
    "MissingReference",
    "ReferenceReason",
    "SkippedStatement",
    "StatementFailure",
    "TargetCheck",
    "TargetConflict",
    "TextOrigin",
    "TextSettings",
    "UndoReason",
    "UndoResult",
    "UndoneObject",
]
