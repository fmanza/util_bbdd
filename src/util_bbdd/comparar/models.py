"""Modelos de datos para comparación de esquemas de base de datos."""

from __future__ import annotations

import types
import typing

from dataclasses import MISSING, dataclass, field, fields
from typing import Any, ClassVar, Literal, Self

from util_bbdd._core.exceptions import SchemaDiffValidationError

from ._column_list import join_columns, split_columns


@dataclass(frozen=True)
class ColumnDiff:
    """Diferencia detectada en un atributo de una columna."""

    column_name: str
    #: ``generated`` (columna calculada: ``(expresión) STORED|VIRTUAL|PERSISTED``) y ``on_update`` (MySQL/MariaDB) desde
    #: 9.8.0; vacío si la columna no lo tiene.
    attribute: Literal["type", "nullable", "primary_key", "default", "existence", "generated", "on_update"]
    source_value: str
    target_value: str


@dataclass(frozen=True)
class ColumnDefinition:
    """Definición completa de una columna como la escribe su motor (9.8.0).

    La lleva :class:`TableDiff` de las columnas del **destino** con diferencias: en MySQL y MariaDB un ``MODIFY COLUMN``
    que no repite la definición entera pierde lo que no nombra.

    Attributes:
        type: Tipo nativo, con ``COLLATE`` si no es la de la tabla.
        identity: ``"always"``/``"by default"`` en las columnas autoincrementales; ``None`` en el resto.
        generated: ``(expresión) STORED|VIRTUAL|PERSISTED`` de las columnas calculadas.
        extra: Atributos sin campo propio (``INVISIBLE``…).
        check: Condición, entre paréntesis, del ``CHECK`` de columna de MariaDB, que es parte de la definición de la columna.
    """

    column_name: str
    type: str
    nullable: bool = True
    default: str | None = None
    identity: str | None = None
    identity_start: int | None = None
    identity_increment: int | None = None
    generated: str | None = None
    on_update: str | None = None
    extra: str | None = None
    check: str | None = None
    comment: str | None = None


@dataclass(frozen=True)
class IndexDiff:
    """Diferencia detectada en un índice.

    Desde 9.8.0, ``*_descending`` son las columnas de ``*_columns`` en orden descendente (separadas por comas) y
    ``*_definition`` la sentencia ``CREATE INDEX`` completa de los índices con elementos propios de un motor
    (``*_engine_specific``: expresiones, predicado, ``INCLUDE``, prefijos o método). Un índice propio de un motor sin
    ``definition`` no se puede escribir entero: el script SQL lo deja comentado.

    Desde 11.2.0, en las listas de columnas (también las de ``ForeignKeyDiff``) un nombre que contiene una coma va entre
    comillas dobles: ``"a,b",c`` son dos columnas.
    """

    index_name: str
    table_name: str
    status: Literal["added", "removed", "modified"]
    source_columns: str = ""
    target_columns: str = ""
    source_unique: bool = False
    target_unique: bool = False
    source_descending: str = ""
    target_descending: str = ""
    source_definition: str = ""
    target_definition: str = ""
    source_engine_specific: bool = False
    target_engine_specific: bool = False
    #: El índice del destino lo mantiene una restricción ``UNIQUE``: se quita con ``DROP CONSTRAINT``.
    target_constraint: bool = False
    #: El índice del origen lo mantiene una restricción ``UNIQUE`` (11.2.0). En Oracle se crea como restricción: una clave
    #: foránea no puede apuntar a un índice único.
    source_constraint: bool = False

    @property
    def source_text(self) -> str:
        """El índice del origen para un informe: sentencia completa si es propia del motor; si no, columnas y orden."""
        return self._text(self.source_columns, self.source_descending, self.source_definition, self.source_unique)

    @property
    def target_text(self) -> str:
        """El índice del destino para un informe; ver ``source_text``."""
        return self._text(self.target_columns, self.target_descending, self.target_definition, self.target_unique)

    def _text(self, columns: str, descending: str, definition: str, unique: bool) -> str:
        if definition:
            return definition
        desc = split_columns(descending)
        parts = [f"{join_columns([c])}{' DESC' if c in desc else ''}" for c in split_columns(columns)]
        text = ",".join(parts) if descending else columns
        only_unique = self.status == "modified" and self.source_unique != self.target_unique
        return f"{text} (UNIQUE)" if unique and only_unique else text


@dataclass(frozen=True)
class ForeignKeyDiff:
    """Diferencia detectada en una foreign key.

    ``*_on_delete``/``*_on_update`` (9.8.0): acción (``CASCADE``, ``SET NULL``…); vacío si es ``NO ACTION``.
    ``*_referred_schema`` (10.7.0): schema de la tabla referenciada; vacío si es el comparado.
    """

    fk_name: str
    table_name: str
    status: Literal["added", "removed", "modified"]
    source_columns: str = ""
    target_columns: str = ""
    source_referred_table: str = ""
    target_referred_table: str = ""
    source_referred_columns: str = ""
    target_referred_columns: str = ""
    source_on_delete: str = ""
    target_on_delete: str = ""
    source_on_update: str = ""
    target_on_update: str = ""
    source_referred_schema: str = ""
    target_referred_schema: str = ""

    @property
    def source_reference(self) -> str:
        """Tabla referenciada en el origen, con su schema si es otro y las acciones (``s.p ON DELETE CASCADE``).

        Si las columnas referenciadas no son las mismas en los dos lados, también van: ``p (codigo)`` (11.2.0).
        """
        table = ".".join(filter(None, (self.source_referred_schema, self.source_referred_table)))
        return self._reference(table, self.source_referred_columns, self.source_on_delete, self.source_on_update)

    @property
    def target_reference(self) -> str:
        """Tabla referenciada en el destino; ver ``source_reference``."""
        table = ".".join(filter(None, (self.target_referred_schema, self.target_referred_table)))
        return self._reference(table, self.target_referred_columns, self.target_on_delete, self.target_on_update)

    def _reference(self, table: str, columns: str, on_delete: str, on_update: str) -> str:
        if self.status == "modified" and columns and self.source_referred_columns != self.target_referred_columns:
            table = f"{table} ({columns})"
        actions = (f"ON {event} {action}" for event, action in (("DELETE", on_delete), ("UPDATE", on_update)) if action)
        return " ".join((table, *actions))


@dataclass(frozen=True)
class ConstraintDiff:
    """Diferencia en una restricción de tabla: ``CHECK`` u orden de las columnas de la ``PRIMARY KEY`` (9.8.0).

    Attributes:
        constraint_name: Nombre; vacío si no tiene.
        source_definition: Condición del ``CHECK`` o columnas de la clave, separadas por comas, en el origen.
        target_definition: Lo mismo en el destino.
        column_name: Columna a la que pertenece un ``CHECK`` de columna de MariaDB; vacío en el resto.
    """

    constraint_name: str
    table_name: str
    constraint_type: Literal["CHECK", "PRIMARY KEY"]
    status: Literal["added", "removed", "modified"]
    source_definition: str = ""
    target_definition: str = ""
    column_name: str = ""


@dataclass(frozen=True)
class ViewDiff:
    """Diferencia detectada en una vista."""

    view_name: str
    status: Literal["added", "removed", "modified"]
    source_definition: str = ""
    target_definition: str = ""


@dataclass(frozen=True)
class RoutineDiff:
    """Diferencia detectada en una rutina (procedure/function)."""

    routine_name: str
    routine_type: Literal["PROCEDURE", "FUNCTION"]
    status: Literal["added", "removed", "modified"]
    source_definition: str = ""
    target_definition: str = ""
    #: Argumentos de una sobrecarga de PostgreSQL, tal como los escribe el servidor; ``routine_name`` los lleva detrás,
    #: entre paréntesis. ``None``: ``routine_name`` es solo el nombre, aunque tenga paréntesis (11.0.2).
    overload_arguments: str | None = None

    @property
    def base_name(self) -> str:
        """Nombre de la rutina en el catálogo, sin los argumentos de la sobrecarga (11.0.2)."""
        if self.overload_arguments is None:
            return self.routine_name
        return self.routine_name.removesuffix(f"({self.overload_arguments})")


@dataclass(frozen=True)
class CommentDiff:
    """Diferencia detectada en un comentario de tabla o columna."""

    object_name: str
    column_name: str | None  # None => comentario de tabla
    source_comment: str
    target_comment: str
    status: Literal["modified"] = "modified"  # siempre modificado; campo por consistencia con otros diffs


@dataclass(frozen=True)
class TableDiff:
    """Diferencias detectadas en una tabla."""

    table_name: str
    status: Literal["added", "removed", "modified"]
    column_diffs: tuple[ColumnDiff, ...] = ()
    index_diffs: tuple[IndexDiff, ...] = ()
    fk_diffs: tuple[ForeignKeyDiff, ...] = ()
    comment_diffs: tuple[CommentDiff, ...] = ()
    constraint_diffs: tuple[ConstraintDiff, ...] = ()
    #: Definición en el destino de las columnas con diferencias, para el script SQL (9.8.0); no es una diferencia.
    target_columns: tuple[ColumnDefinition, ...] = ()


@dataclass(frozen=True)
class NotCompared:
    """Algo que no se ha podido comparar (9.8.0): «sin diferencias» no lo incluye.

    Attributes:
        code: Motivo; los informes lo traducen (``comparar.not_compared.<code>``).
        object_name: Tabla, columna, vista o rutina; vacío si afecta a toda la comparación.
        detail: Dato que acompaña al motivo (los dos tipos, los nombres que chocan…).
    """

    code: Literal[
        "TYPE_NOT_COMPARABLE",
        "NAME_CASE_COLLISION",
        "EXPRESSIONS_OTHER_ENGINE",
        "EXPRESSIONS_OTHER_VERSION",
        "DETAILS_UNAVAILABLE",
        "DEFINITION_UNAVAILABLE",
        "ROUTINES_UNAVAILABLE",
        "OBJECTS_NOT_VISIBLE",
    ]
    object_name: str = ""
    detail: str = ""


@dataclass(frozen=True)
class TargetName:
    """Nombre que tiene en el destino algo que en el origen solo se diferencia en las mayúsculas (10.8.0).

    No es una diferencia: los diffs llevan el nombre del origen y el script SQL usa este.

    Attributes:
        kind: Clase de objeto.
        name: Nombre en el origen.
        target_name: Nombre en el destino.
        table_name: Tabla del origen a la que pertenece; vacío si es una tabla o una vista.
    """

    kind: Literal["TABLE", "COLUMN", "INDEX", "FOREIGN KEY", "CHECK", "VIEW"]
    name: str
    target_name: str
    table_name: str = ""


@dataclass(frozen=True)
class SchemaDiff:
    """Resultado completo de la comparación entre dos esquemas."""

    source_label: str
    target_label: str
    table_diffs: tuple[TableDiff, ...] = ()
    view_diffs: tuple[ViewDiff, ...] = ()
    routine_diffs: tuple[RoutineDiff, ...] = ()
    summary: str = field(default="", repr=False)
    source_short_label: str = field(default="", repr=False)
    target_short_label: str = field(default="", repr=False)
    #: Motor de cada lado (``postgresql``, ``sqlserver``…); vacío si no se sabe (9.8.0).
    source_engine: str = ""
    target_engine: str = ""
    #: Lo que no se ha podido comparar y por qué; no cuenta como diferencia (9.8.0).
    not_compared: tuple[NotCompared, ...] = ()
    #: Schema del destino; vacío si no se sabe. El script de SQL Server lo escribe donde el motor exige un nombre de dos
    #: partes (10.7.0).
    target_schema: str = ""
    #: Nombres que en el destino llevan otras mayúsculas; no son una diferencia (10.8.0).
    target_names: tuple[TargetName, ...] = ()

    #: Identificador y versión del formato de :meth:`to_dict`. La versión sube solo si un lector de la anterior dejaría
    #: de entenderlo (campo renombrado o quitado, valor con otro significado); añadir un campo opcional no la sube.
    FORMAT: ClassVar[str] = "util_bbdd.schema_diff"
    FORMAT_VERSION: ClassVar[int] = 1

    def to_dict(self) -> dict[str, Any]:
        """Serializa el diff a tipos JSON (``dict``, ``list``, ``str``, ``bool``, ``None``).

        El resultado lleva ``format`` y ``format_version`` y se reconstruye exacto con :meth:`from_dict`
        (``SchemaDiff.from_dict(diff.to_dict()) == diff``). Las tuplas se escriben como listas.

        Example:
            >>> import json
            >>> diff = SchemaDiff(source_label="pg [public]", target_label="ora [APP]")
            >>> SchemaDiff.from_dict(json.loads(json.dumps(diff.to_dict()))) == diff
            True
        """
        return {"format": self.FORMAT, "format_version": self.FORMAT_VERSION, **_dump(self)}

    @classmethod
    def from_dict(cls, data: typing.Mapping[str, Any]) -> Self:
        """Reconstruye un diff escrito por :meth:`to_dict`.

        Se ignoran las claves que no son campos (las que añada una versión posterior compatible); los campos con valor
        por defecto pueden faltar.

        Raises:
            SchemaDiffValidationError: ``format`` o ``format_version`` desconocidos, falta un campo obligatorio o un
                valor no tiene el tipo esperado (con la ruta del valor: ``table_diffs[2].status``).
        """
        if not isinstance(data, typing.Mapping):
            raise SchemaDiffValidationError(f"SchemaDiff.from_dict espera un dict, no {type(data).__name__}")
        if data.get("format") != cls.FORMAT:
            raise SchemaDiffValidationError(
                f"No es un SchemaDiff serializado: format={data.get('format')!r} (se espera {cls.FORMAT!r})"
            )
        version = data.get("format_version")
        if version != cls.FORMAT_VERSION:
            raise SchemaDiffValidationError(
                f"format_version {version!r} de SchemaDiff no soportada: esta versión de util_bbdd lee la "
                f"{cls.FORMAT_VERSION}"
            )
        return _load(cls, data, "")

    @property
    def has_differences(self) -> bool:
        """Indica si se encontraron diferencias entre los esquemas."""
        return bool(self.table_diffs or self.view_diffs or self.routine_diffs)

    @property
    def total_differences(self) -> int:
        """Número total de diferencias de primer nivel."""
        return len(self.table_diffs) + len(self.view_diffs) + len(self.routine_diffs)

    @property
    def total_leaf_differences(self) -> int:
        """Número total de diferencias hoja (columnas, índices, FKs, CHECK, comentarios, vistas, routines).

        Las FKs de una tabla eliminada no cuentan: van en ``fk_diffs`` para poder quitarlas antes que la tabla.
        """
        table_leaves = sum(
            len(t.column_diffs) + len(t.index_diffs) + len(t.fk_diffs) + len(t.comment_diffs) + len(t.constraint_diffs)
            for t in self.table_diffs
            if t.status != "removed"
        )
        return table_leaves + len(self.view_diffs) + len(self.routine_diffs)


# ----------------------------------------------------------------------
# Serialización (SchemaDiff.to_dict / from_dict)
# ----------------------------------------------------------------------


def _dump(obj: object) -> dict[str, Any]:
    """Campos de un diff como tipos JSON; los diffs anidados, recursivamente."""
    result: dict[str, Any] = {}
    for f in fields(obj):  # type: ignore[arg-type]
        value = getattr(obj, f.name)
        result[f.name] = [_dump(item) for item in value] if isinstance(value, tuple) else value
    return result


def _load[T](cls: type[T], data: typing.Mapping[str, Any], path: str) -> T:
    """Construye ``cls`` desde ``data`` validando presencia y tipo de cada campo."""
    if not isinstance(data, typing.Mapping):
        raise SchemaDiffValidationError(f"{path or 'SchemaDiff'}: se espera un objeto, no {type(data).__name__}")
    hints = typing.get_type_hints(cls)
    kwargs: dict[str, Any] = {}
    for f in fields(cls):  # type: ignore[arg-type]
        where = f"{path}.{f.name}" if path else f.name
        if f.name not in data:
            if f.default is MISSING and f.default_factory is MISSING:
                raise SchemaDiffValidationError(f"{where}: campo obligatorio ausente")
            continue
        kwargs[f.name] = _load_value(hints[f.name], data[f.name], where)
    return cls(**kwargs)


def _load_value(hint: Any, value: Any, where: str) -> Any:
    """Valida ``value`` contra la anotación del campo y convierte listas de diffs en tuplas."""
    origin = typing.get_origin(hint)
    args = typing.get_args(hint)
    if origin is tuple:
        if not isinstance(value, list | tuple):
            raise SchemaDiffValidationError(f"{where}: se espera una lista, no {type(value).__name__}")
        return tuple(_load(args[0], item, f"{where}[{i}]") for i, item in enumerate(value))
    if origin is Literal:
        if value not in args:
            raise SchemaDiffValidationError(f"{where}: {value!r} no es uno de {list(args)}")
        return value
    allowed = args if origin is types.UnionType else (hint,)
    if not any(value is None if t is type(None) else type(value) is t for t in allowed):
        raise SchemaDiffValidationError(f"{where}: tipo {type(value).__name__} no válido")
    return value
