"""Piezas comunes de los escritores de tipos (R-3 de TY-11).

Los textos de aviso y comentarios DDL de v1 (``Message``) son datos de v2 desde R-3: se copiaron una vez de los mapas
``type_map_*`` con ``.ai/sessions/2026-12-21-r3-type-writers/scripts/gen_messages.py`` (D-2). Las reglas que v1 aplica
alrededor de esos textos (un solo aviso por decisión, mensaje recalculado si el tipo final no es el del mapa, tipo
desconocido, columna omitida) están aquí una vez para los cuatro destinos. No importan v1 (``_compat`` ni
``transformers``).
"""

from __future__ import annotations

import re

from collections.abc import Iterable
from dataclasses import dataclass, replace

from ...ir.models import CanonicalColumn, MigrationWarning, WarningCode, WarningSeverity
from ..capabilities import TypeCapabilities
from ._result import ColumnType

_PARAMS = re.compile(r"\([^)]*\)")
_FIRST_WORD = re.compile(r"[\s(]")
#: Decimales máximos de un número exacto.
_MAX_SCALE = {"oracle": 127, "mariadb": 38, "mysql": 30, "sqlserver": 38, "postgresql": 1000}
ENGINE_LABEL = {
    "oracle": "Oracle",
    "mariadb": "MariaDB",
    "mysql": "MySQL",
    "sqlserver": "SQL Server",
    "postgresql": "PostgreSQL",
}
_FAMILY_LABEL = {"oracle": "Oracle", "mariadb": "MariaDB", "sqlserver": "SQL Server", "postgresql": "PostgreSQL"}


@dataclass(frozen=True, slots=True)
class Message:
    """Texto de v1 para un tipo origen hacia un destino (copia de una entrada de ``type_map_*``).

    Attributes:
        target: Tipo destino que describe el texto. Si el tipo final no tiene la misma palabra inicial, v1 cambia el
            aviso por «``<origen>`` mapeado a ``<final>``» y no escribe el comentario.
        warning: Aviso ``TYPE`` (``None``: sin aviso).
        severity: Nivel del aviso.
        proposals: Alternativas en texto del aviso.
        ddl_comment: Comentario DDL.
        requires_ddl_comment: El comentario se escribe junto a la columna.
    """

    target: str
    warning: str | None = None
    severity: WarningSeverity = "INFO"
    proposals: tuple[str, ...] = ()
    ddl_comment: str | None = None
    requires_ddl_comment: bool = False


def source_family(source_engine: str) -> str:
    """``"mysql"`` → ``"mariadb"`` (MySQL usa los transformers y los textos de MariaDB); el resto, igual."""
    engine = source_engine.strip().lower()
    return "mariadb" if engine == "mysql" else engine


def source_base(family: str, source_type: str) -> str:
    """Tipo origen sin parámetros, como lo busca v1 en sus mapas.

    Oracle quita todos los grupos ``(...)`` y conserva lo que va detrás (``TIMESTAMP(6) WITH TIME ZONE`` →
    ``TIMESTAMP WITH TIME ZONE``); PostgreSQL usa el tipo entero (su extractor no le pone parámetros); el resto corta
    en el primer ``(``.
    """
    if family == "oracle":
        return " ".join(_PARAMS.sub(" ", source_type).upper().split())
    if family == "postgresql":
        return source_type.upper().strip()
    return source_type.upper().split("(")[0].strip()


def type_base(type_str: str) -> str:
    """Primera palabra de un tipo, sin parámetros: ``"VARCHAR2(10 CHAR)"`` → ``"VARCHAR2"``."""
    return _FIRST_WORD.split(type_str.strip().upper(), maxsplit=1)[0]


def source_label(column: CanonicalColumn) -> str:
    """Tipo origen con su longitud, para los mensajes: ``NVARCHAR(3000)``, ``VARBINARY(MAX)``."""
    if column.char_length is None or "(" in column.source_type:
        return column.source_type
    return f"{column.source_type}({'MAX' if column.char_length == -1 else column.char_length})"


def type_warning(
    table: str,
    column: CanonicalColumn,
    target: str,
    message: str,
    severity: WarningSeverity,
    *,
    source_type: str | None = None,
    proposals: tuple[str, ...] = (),
    code: WarningCode | None = None,
) -> MigrationWarning:
    """Aviso ``TYPE`` de ``column``."""
    return MigrationWarning(
        table=table,
        column=column.name,
        category="TYPE",
        source_type=column.source_type if source_type is None else source_type,
        target_type=target,
        code=code,
        message=message,
        severity=severity,
        proposals=proposals,
    )


def too_long(
    table: str, column: str, source: str, target: str, engine: str, limit: int
) -> tuple[str, MigrationWarning]:
    """Comentario DDL y aviso de un tipo origen ``source`` que supera ``limit`` en ``engine`` y pasa a ``target``.

    Args:
        column: Nombre de la columna en el aviso (v1 usa ``name`` u ``original_name`` según el par).
    """
    comment = f"-- AVISO: {source} → {target} (supera el límite de {engine} {limit})"
    warning = MigrationWarning(
        table=table,
        column=column,
        category="TYPE",
        source_type=source,
        target_type=target,
        message=f"{source} supera el límite de {engine} ({limit}); mapeado a {target}",
        severity="WARNING",
    )
    return comment, warning


def numeric_without_precision(table: str, column: CanonicalColumn, target: str) -> MigrationWarning | None:
    """Aviso del ``NUMERIC`` sin precisión de PostgreSQL que pasa a un tipo acotado (C-4a de R-0, 9.3.0).

    ``None`` si ``target`` es el ``NUMBER`` sin precisión de Oracle, que guarda cualquier valor exacto.
    """
    if target == "NUMBER":
        return None
    if target.split("(")[0] in ("BINARY_DOUBLE", "DOUBLE", "FLOAT"):
        detail = "coma flotante: los valores exactos pueden perder dígitos"
    else:
        detail = "los valores con más dígitos o decimales se redondean o se rechazan"
    return type_warning(
        table, column, target, f"NUMERIC sin precisión mapeado a {target}; {detail} (numeric_fallback)", "WARNING"
    )


def fit_decimal(
    keyword: str, precision: int, scale: int, caps: TypeCapabilities, table: str, column: CanonicalColumn
) -> tuple[str, MigrationWarning | None]:
    """``keyword(p,s)`` dentro de lo que admite el destino y, si se pierden cifras, el aviso (10.8.0).

    Si no caben todas, se conservan primero las enteras. Una escala negativa (``NUMBER(5,-2)``) o mayor que la precisión
    (``NUMBER(5,10)``) se escribe con las cifras que hacen falta para guardar los mismos valores.
    """
    source = f"{type_base(column.source_type)}({precision},{scale})"
    if caps.family != "oracle":  # Oracle las admite tal cual
        precision, scale = max(precision - min(scale, 0), scale), max(scale, 0)
    limit, limit_scale = caps.decimal_max_precision, _MAX_SCALE[caps.engine]
    integers = precision - scale
    fitted_scale = min(scale, limit_scale)
    fitted = min(integers + fitted_scale, limit)
    if integers + fitted_scale > limit:
        fitted_scale = max(limit - integers, min(scale, 0))
    target = f"{keyword}({fitted},{fitted_scale})"
    if (fitted, fitted_scale) == (precision, scale):
        return target, None
    lost = "los decimales que no caben se redondean" if integers <= limit else "los valores con más cifras se rechazan"
    message = f"{source} supera los decimales de {ENGINE_LABEL[caps.engine]}; ajustado a {target}: {lost}"
    return target, type_warning(table, column, target, message, "WARNING", source_type=source)


def unknown(family: str, column: CanonicalColumn, table: str, target: str) -> ColumnType:
    """Tipo origen que el destino no conoce: ``target`` con comentario y aviso."""
    label = _FAMILY_LABEL[family]
    return ColumnType(
        target_type=target,
        ddl_comment=f"-- AVISO: tipo {label} '{column.source_type}' desconocido → {target}",
        warnings=(
            type_warning(
                table,
                column,
                target,
                f"Tipo {label} '{column.source_type}' no reconocido; mapeado a {target}",
                "WARNING",
            ),
        ),
    )


def omitted(message: Message, column: CanonicalColumn, table: str) -> ColumnType:
    """Columna sin equivalente (``ROWID``): no se crea; comentario y aviso ``COLUMN_OMITTED`` del texto."""
    warnings: tuple[MigrationWarning, ...] = ()
    if message.warning:
        warnings = (
            type_warning(
                table,
                column,
                "(omitido)",
                message.warning,
                message.severity,
                proposals=message.proposals,
                code="COLUMN_OMITTED",
            ),
        )
    return ColumnType(target_type="", ddl_comment=message.ddl_comment, warnings=warnings, omit=True)


#: Longitud del texto al que van ``ENUM`` y ``SET``, y la que citan sus avisos.
_VALUES_LENGTH = 255


def values_length(column: CanonicalColumn) -> int:
    """Longitud del texto para los valores de un ``ENUM`` o ``SET``: 255, o la del valor más largo si no cabe (11.2.0).

    El valor más largo de un ``SET`` es el que los tiene todos, separados por comas.
    """
    lengths = [len(value) for value in column.enum_values or ()]
    if not lengths:
        return _VALUES_LENGTH
    is_set = column.source_type.strip().upper().startswith("SET")
    return max(_VALUES_LENGTH, sum(lengths) + len(lengths) - 1 if is_set else max(lengths))


def with_length(message: Message, length: int) -> Message:
    """``message`` de un ``ENUM`` o ``SET`` con ``length`` en lugar de 255 en sus textos."""

    def resized(text: str) -> str:
        return text.replace(f"({_VALUES_LENGTH})", f"({length})")

    return replace(
        message,
        warning=message.warning and resized(message.warning),
        proposals=tuple(resized(proposal) for proposal in message.proposals),
        ddl_comment=message.ddl_comment and resized(message.ddl_comment),
    )


def with_message(
    message: Message,
    column: CanonicalColumn,
    table: str,
    target: str,
    warnings: Iterable[MigrationWarning] = (),
) -> ColumnType:
    """``target`` con el comentario y el aviso de ``message`` (C-18 de R-0).

    Un solo aviso por decisión: si ya hay un ``WARNING`` de tipo con el mismo tipo final (o un
    ``ORACLE_LENGTH_EXCEEDED``), el texto no añade otro ni su comentario. Si el tipo final no es el del texto, el aviso
    se calcula con el tipo final y el comentario no se escribe.

    Args:
        warnings: Avisos de la decisión anteriores al del texto (van primero en el resultado).
    """
    previous = tuple(warnings)
    if any(
        w.code == "ORACLE_LENGTH_EXCEEDED"
        or (w.category == "TYPE" and w.severity == "WARNING" and w.target_type == target)
        for w in (*column.warnings, *previous)
    ):
        return ColumnType(target_type=target, warnings=previous)
    same_type = type_base(message.target) == type_base(target)
    comment = message.ddl_comment if same_type and message.requires_ddl_comment and message.ddl_comment else None
    if not message.warning:
        return ColumnType(target_type=target, ddl_comment=comment, warnings=previous)
    text = message.warning if same_type else f"{source_label(column)} mapeado a {target}"
    warning = type_warning(table, column, target, text, message.severity, proposals=message.proposals)
    return ColumnType(target_type=target, ddl_comment=comment, warnings=(*previous, warning))


__all__: list[str] = [
    "Message",
    "fit_decimal",
    "numeric_without_precision",
    "omitted",
    "source_base",
    "source_family",
    "source_label",
    "too_long",
    "type_base",
    "type_warning",
    "unknown",
    "values_length",
    "with_length",
    "with_message",
]
