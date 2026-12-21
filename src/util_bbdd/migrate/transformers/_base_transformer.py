"""Clase base para transformadores de esquemas entre motores de BD.

Centraliza la lógica compartida entre los 13 transformers:
  _transform_view, _transform_table, _adapt_identifiers, _transform_index, _transform_fk.

Cada subclase debe definir:
  MAX_IDENTIFIER_LENGTH  -- límite de caracteres para el motor destino
  _TARGET_DIALECT        -- nombre del motor destino para mensajes de warning en vistas
  _transform_column      -- mapeo de tipos específico del par origen→destino
"""

from __future__ import annotations

import re

from copy import deepcopy
from dataclasses import replace
from typing import TYPE_CHECKING, Any, ClassVar

from .._compat.identifier_rules import check_identifier
from ..ir.models import (
    CanonicalColumn,
    CanonicalFK,
    CanonicalIndex,
    CanonicalRoutine,
    CanonicalTable,
    CanonicalView,
    MigrationWarning,
)

if TYPE_CHECKING:
    from .._types.engine import TypeWriter

_TYPE_PARAMS = re.compile(r"\([^)]*\)")
_TYPE_BASE = re.compile(r"[\s(]")
#: Tipo de fecha y hora con la precisión fraccionaria opcional: ``DATETIME2``, ``TIMESTAMP(6) WITH TIME ZONE``.
_FRACTIONAL_TYPE = re.compile(
    r"(?P<base>[A-Z0-9]+)(?:\s*\(\s*\d+\s*\))?(?P<rest>(?:\s+WITH(?:\s+LOCAL)?\s+TIME\s+ZONE)?)"
)
#: Tipos destino que admiten precisión fraccionaria, por familia, y su máximo (C-7b de R-0, 9.3.0).
_FRACTIONAL_TARGETS: dict[str, tuple[frozenset[str], int]] = {
    "oracle": (frozenset({"TIMESTAMP"}), 9),
    "postgresql": (frozenset({"TIMESTAMP", "TIMESTAMPTZ", "TIME", "TIMETZ"}), 6),
    "sqlserver": (frozenset({"DATETIME2", "DATETIMEOFFSET", "TIME"}), 7),
    "mariadb": (frozenset({"DATETIME", "TIMESTAMP", "TIME"}), 6),
}


def source_base_type(source_type: str) -> str:
    """Tipo origen en mayúsculas, sin ningún grupo ``(...)`` y con un espacio entre palabras (hotfix 9.2.1).

    ``"TIMESTAMP(6) WITH TIME ZONE"`` → ``"TIMESTAMP WITH TIME ZONE"``; ``"INTERVAL DAY(2) TO SECOND(6)"`` →
    ``"INTERVAL DAY TO SECOND"``; ``"VARCHAR2(10 CHAR)"`` → ``"VARCHAR2"``. Antes se cortaba en el primer ``(`` y lo
    que iba detrás se perdía, así que esos tipos no encontraban su entrada del mapa.
    """
    return " ".join(_TYPE_PARAMS.sub(" ", source_type).upper().split())


def _type_base(type_str: str) -> str:
    """Primera palabra de un tipo, sin parámetros: ``"VARCHAR2(10 CHAR)"`` → ``"VARCHAR2"``."""
    return _TYPE_BASE.split(type_str.strip().upper(), maxsplit=1)[0]


def _source_label(col: CanonicalColumn) -> str:
    """Tipo origen con su longitud, para los mensajes: ``NVARCHAR(3000)``, ``VARBINARY(MAX)``."""
    if col.char_length is None or "(" in col.source_type:
        return col.source_type
    return f"{col.source_type}({'MAX' if col.char_length == -1 else col.char_length})"


class BaseTransformer:
    """Lógica de transformación de IR compartida entre todos los transformers."""

    MAX_IDENTIFIER_LENGTH: int = 64
    _TARGET_DIALECT: str = "destino"
    # Hotfix R4 (0.23.1): el cuerpo de una rutina del origen se puede crear tal cual en el destino. Solo en MySQL ↔
    # MariaDB (MySQLFamilyTransformer); en el resto de pares (origen y destino son siempre motores distintos) va
    # comentado en el script y execute() no lo envía: antes fallaba a mitad, con las tablas ya creadas.
    _ROUTINES_EXECUTABLE: ClassVar[bool] = False
    #: Familia del motor destino para la precisión fraccionaria (C-7b de R-0, 9.3.0); ``None``: no se ajusta (pares de
    #: la misma familia, que copian el tipo tal cual).
    _TARGET_FAMILY: ClassVar[str | None] = None
    #: Motor de tipos v2 (TY-11, por defecto desde R-4): lo fija el planificador con :meth:`use_type_writer`; ``None``,
    #: v1 (respaldo con ``UTIL_BBDD_TYPE_ENGINE=v1``, MariaDB ↔ MySQL y transformers usados sin planificador).
    _type_writer: TypeWriter | None = None

    def use_type_writer(self, writer: TypeWriter) -> None:
        """Decide el tipo de cada columna con ``writer`` (v2) en lugar de ``_transform_column`` (v1)."""
        self._type_writer = writer

    def transform(self, tables: list[CanonicalTable]) -> list[CanonicalTable]:
        """Transforma todas las tablas al esquema destino."""
        result = [self._transform_table(t) for t in tables]
        for table in result:
            for column in table.columns:
                self._apply_fractions(column)
        return result

    def _apply_fractions(self, col: CanonicalColumn) -> None:
        """Lleva al tipo destino de fecha y hora la precisión fraccionaria del origen (C-7b de R-0, 9.3.0).

        Hasta 9.2.x casi todos los pares ensanchaban a 6 o 7 (``DATETIME(3)`` → ``DATETIME2``) o ignoraban la del
        origen. Ahora el destino tiene la del origen, acotada a su máximo (``DATETIME2(7)`` → ``TIMESTAMP(6)`` en
        PostgreSQL). Solo con origen de fecha y hora con precisión conocida y destino que la admite; los avisos con el
        tipo anterior pasan a llevar el nuevo.
        """
        if self._TARGET_FAMILY is None or col.omit or col.fractional_precision is None:
            return
        if "TIME" not in source_base_type(col.source_type):
            return
        targets, maximum = _FRACTIONAL_TARGETS[self._TARGET_FAMILY]
        match = _FRACTIONAL_TYPE.fullmatch(col.target_type.strip().upper())
        if match is None or match["base"] not in targets:
            return
        precision = min(col.fractional_precision, maximum)
        # En MariaDB/MySQL la precisión por defecto es 0: DATETIME, no DATETIME(0) (como Oracle → MariaDB en 9.2.x)
        suffix = "" if precision == 0 and self._TARGET_FAMILY == "mariadb" else f"({precision})"
        new = f"{match['base']}{suffix}{match['rest']}"
        if new == col.target_type:
            return
        old, col.target_type = col.target_type, new
        col.warnings = [replace(w, target_type=new) if w.target_type == old else w for w in col.warnings]

    def transform_views(self, views: list[CanonicalView]) -> list[CanonicalView]:
        """Transforma vistas con pass-through v1 (sin reescritura SQL)."""
        return [self._transform_view(v) for v in views]

    def transform_routines(self, routines: list[CanonicalRoutine]) -> list[CanonicalRoutine]:
        """Transforma rutinas con pass-through v1 (sin reescritura de body)."""
        return [self._transform_routine(r) for r in routines]

    def _transform_routine(self, routine: CanonicalRoutine) -> CanonicalRoutine:
        result = deepcopy(routine)
        adapted_name, id_warn = check_identifier(routine.name, self.MAX_IDENTIFIER_LENGTH)
        if id_warn:
            result.name = adapted_name
            result.warnings.append(
                MigrationWarning(
                    table=routine.name,
                    column=None,
                    category="IDENTIFIER",
                    target_type=adapted_name,
                    message=id_warn,
                    severity="WARNING",
                )
            )
        if self._ROUTINES_EXECUTABLE or not result.body:
            message = (
                f"Rutina emitida sin reescritura de SQL dialect-específico (v1 pass-through); "
                f"revisar manualmente el body para compatibilidad {self._TARGET_DIALECT}"
            )
        else:
            result.body = "\n".join(f"-- {line}" if line.strip() else "--" for line in result.body.splitlines())
            message = (
                f"Rutina en el dialecto del origen: no se crea en {self._TARGET_DIALECT} (execute() no la envía); "
                "va comentada en el script para adaptarla manualmente"
            )
        result.warnings.append(
            MigrationWarning(
                table=routine.name,
                column=None,
                category="ROUTINE",
                target_type=routine.routine_type,
                code="ROUTINE_PASSTHROUGH",
                message=message,
                severity="WARNING",
            )
        )
        return result

    def _transform_view(self, view: CanonicalView) -> CanonicalView:
        result = deepcopy(view)
        adapted_name, id_warn = check_identifier(view.name, self.MAX_IDENTIFIER_LENGTH)
        if id_warn:
            result.name = adapted_name
            result.warnings.append(
                MigrationWarning(
                    table=view.name,
                    column=None,
                    category="IDENTIFIER",
                    target_type=adapted_name,
                    message=id_warn,
                    severity="WARNING",
                )
            )
        result.warnings.append(
            MigrationWarning(
                table=view.name,
                column=None,
                category="VIEW",
                target_type="VIEW",
                code="VIEW_PASSTHROUGH",
                message=(
                    f"Vista emitida sin reescritura de SQL dialect-específico (v1 pass-through); "
                    f"revisar manualmente funciones del motor origen para compatibilidad {self._TARGET_DIALECT}"
                ),
                severity="WARNING",
            )
        )
        return result

    def _transform_table(self, table: CanonicalTable) -> CanonicalTable:
        new_table = deepcopy(table)

        new_table.name, id_warn = check_identifier(table.name, self.MAX_IDENTIFIER_LENGTH)
        if id_warn:
            new_table.warnings.append(
                MigrationWarning(
                    table=table.name,
                    column=None,
                    category="IDENTIFIER",
                    target_type=new_table.name,
                    message=id_warn,
                    severity="WARNING",
                )
            )

        pk_set = {n.upper() for n in (table.primary_key or [])}
        for col in new_table.columns:
            if col.name.upper() in pk_set:
                col.is_primary_key = True

        new_table.columns = [self._column_for(table.name, col) for col in new_table.columns]
        new_table.primary_key = self._adapt_identifiers(table.name, table.primary_key or [], new_table)
        new_table.indexes = [self._transform_index(table.name, idx, new_table) for idx in table.indexes]
        new_table.foreign_keys = [self._transform_fk(table.name, fk, new_table) for fk in table.foreign_keys]

        return new_table

    @staticmethod
    def _numeric_without_precision(
        table_name: str, col: CanonicalColumn, target: str, warnings: list[MigrationWarning]
    ) -> str:
        """Avisa del ``NUMERIC`` sin precisión de PostgreSQL que pasa a un tipo acotado (C-4a de R-0, 9.3.0).

        Solo un ``NUMBER`` sin precisión de Oracle guarda cualquier valor exacto; con cualquier otro destino los
        valores con más dígitos o decimales se redondean, se rechazan o pierden exactitud.

        Returns:
            El mismo ``target``, para poder devolverlo directamente.
        """
        if target == "NUMBER":
            return target
        if target.split("(")[0] in ("BINARY_DOUBLE", "DOUBLE", "FLOAT"):
            detail = "coma flotante: los valores exactos pueden perder dígitos"
        else:
            detail = "los valores con más dígitos o decimales se redondean o se rechazan"
        warnings.append(
            MigrationWarning(
                table=table_name,
                column=col.name,
                category="TYPE",
                source_type=col.source_type,
                target_type=target,
                message=f"NUMERIC sin precisión mapeado a {target}; {detail} (numeric_fallback)",
                severity="WARNING",
            )
        )
        return target

    @staticmethod
    def _add_mapping_warning(table_name: str, col: CanonicalColumn, new_col: CanonicalColumn, mapping: Any) -> None:
        """Comentario DDL y aviso de la entrada del mapa de tipos para ``new_col``, ya con su ``target_type`` final.

        C-18 de R-0 (9.3.0):

        - Un solo aviso por decisión: si la columna ya tiene un ``WARNING`` de tipo que explica su tipo final (longitud
          que no cabe, ``ORACLE_LENGTH_EXCEEDED``), el mapa no añade otro ni pisa su comentario.
        - Si el tipo final no es el del mapa (``BLOB`` en lugar de ``RAW``, ``NCLOB`` en lugar de ``NVARCHAR2``), el
          mensaje se calcula con el tipo final y el comentario del mapa no se escribe; nivel y ``proposals`` se
          mantienen.
        """
        target = new_col.target_type
        if any(
            w.code == "ORACLE_LENGTH_EXCEEDED"
            or (w.category == "TYPE" and w.severity == "WARNING" and w.target_type == target)
            for w in new_col.warnings
        ):
            return
        same_type = _type_base(mapping.target_type) == _type_base(target)
        if same_type and mapping.requires_ddl_comment and mapping.ddl_comment:
            new_col.ddl_comment = mapping.ddl_comment
        if mapping.warning_msg:
            new_col.warnings.append(
                MigrationWarning(
                    table=table_name,
                    column=col.name,
                    category="TYPE",
                    source_type=col.source_type,
                    target_type=target,
                    message=mapping.warning_msg if same_type else f"{_source_label(col)} mapeado a {target}",
                    severity=mapping.severity,
                    proposals=mapping.proposals,
                )
            )

    def _column_for(self, table_name: str, col: CanonicalColumn) -> CanonicalColumn:
        """Columna destino: ``_transform_column`` (v1) o, con escritor de tipos, identificador más escritor (v2).

        En v2 el nombre se adapta como en ``_transform_column`` (mismo aviso, antes que los de tipo) y el tipo, el
        comentario, los avisos de tipo y ``omit`` los decide el escritor (R-3 de TY-11, D-4).
        """
        writer = self._type_writer
        if writer is None:
            return self._transform_column(table_name, col)
        new_col = deepcopy(col)
        adapted, id_warn = check_identifier(col.name, self.MAX_IDENTIFIER_LENGTH)
        if id_warn:
            new_col.name = adapted
            new_col.warnings.append(
                MigrationWarning(
                    table=table_name,
                    column=col.name,
                    category="IDENTIFIER",
                    target_type=adapted,
                    message=id_warn,
                    severity="WARNING",
                )
            )
        result = writer.column_type(table_name, col)
        new_col.target_type = result.target_type
        if result.ddl_comment is not None:
            new_col.ddl_comment = result.ddl_comment
        if result.omit:
            new_col.omit = True
        new_col.warnings.extend(result.warnings)
        return new_col

    def _transform_column(self, table_name: str, col: CanonicalColumn) -> CanonicalColumn:
        raise NotImplementedError(f"{type(self).__name__} debe implementar _transform_column")

    def _adapt_identifiers(self, table_name: str, names: list[str], target_table: CanonicalTable) -> list[str]:
        adapted: list[str] = []
        for name in names:
            new_name, warn = check_identifier(name, self.MAX_IDENTIFIER_LENGTH)
            if warn:
                target_table.warnings.append(
                    MigrationWarning(
                        table=table_name,
                        column=name,
                        category="IDENTIFIER",
                        target_type=new_name,
                        message=warn,
                        severity="WARNING",
                    )
                )
            adapted.append(new_name)
        return adapted

    def _transform_index(self, table_name: str, idx: CanonicalIndex, target_table: CanonicalTable) -> CanonicalIndex:
        new_idx = deepcopy(idx)
        new_idx.name, warn = check_identifier(idx.name, self.MAX_IDENTIFIER_LENGTH)
        if warn:
            target_table.warnings.append(
                MigrationWarning(
                    table=table_name,
                    column=None,
                    category="IDENTIFIER",
                    target_type=new_idx.name,
                    message=warn,
                    severity="WARNING",
                )
            )
        new_idx.columns = self._adapt_identifiers(table_name, idx.columns, target_table)
        return new_idx

    def _transform_fk(self, table_name: str, fk: CanonicalFK, target_table: CanonicalTable) -> CanonicalFK:
        new_fk = deepcopy(fk)
        new_fk.name, warn = check_identifier(fk.name, self.MAX_IDENTIFIER_LENGTH)
        if warn:
            target_table.warnings.append(
                MigrationWarning(
                    table=table_name,
                    column=None,
                    category="IDENTIFIER",
                    target_type=new_fk.name,
                    message=warn,
                    severity="WARNING",
                )
            )

        # Hook para warnings adicionales específicos del motor destino (ej. ON UPDATE en Oracle)
        self._extra_fk_warnings(table_name, fk, target_table)

        if fk.outside_filter:
            # 5.9.0: la tabla referenciada es del schema pero el filtro de tablas la deja fuera del plan.
            target_table.warnings.append(
                MigrationWarning(
                    table=table_name,
                    column=None,
                    category="FOREIGN_KEY",
                    target_type=fk.ref_table,
                    code="FK_OUTSIDE_FILTER",
                    message=(
                        f"FK '{fk.name}' referencia la tabla '{fk.ref_table}', que el filtro de tablas deja fuera del "
                        "plan; emitida como ALTER TABLE al final del script — la tabla debe existir ya en el destino"
                    ),
                    severity="WARNING",
                )
            )
            new_fk.is_external = True
        elif fk.is_external:
            target_table.warnings.append(
                MigrationWarning(
                    table=table_name,
                    column=None,
                    category="FOREIGN_KEY",
                    target_type="ALTER TABLE (al final)",
                    code="FK_DEFERRED",
                    message=(
                        f"FK '{fk.name}' referencia tabla '{fk.ref_table}' fuera del schema migrado; "
                        "emitida como ALTER TABLE al final del script — verificar que la tabla existe"
                    ),
                    severity="WARNING",
                )
            )
            new_fk.is_external = True

        return new_fk

    def _extra_fk_warnings(self, table_name: str, fk: CanonicalFK, target_table: CanonicalTable) -> None:
        """Hook para warnings FK adicionales específicos del motor destino. No-op por defecto."""


__all__: list[str] = ["BaseTransformer", "source_base_type"]
