"""Transformer Oracle → SQL Server.

Responsabilidades:
  - Tipo de cada columna: el escritor de tipos del par (``_SOURCE_ENGINE``/``_TARGET_ENGINE``, v2 de
    TY-11), o el del planificador.
  - Detectar columnas con DEFAULT SEQUENCE.NEXTVAL y marcarlas como IDENTITY(1,1).
  - Verificar longitud de identificadores (max 128 chars en SQL Server).
  - Marcar FKs externas (ref_table fuera del schema) con aviso.
  - Poblar MigrationWarning por cada decisión no trivial.
"""

from __future__ import annotations

import re

from copy import deepcopy
from dataclasses import replace

from .._compat.identifier_rules import MAX_SQLSERVER_IDENTIFIER_LENGTH, check_identifier
from .._types.writers import WriterOptions
from ..ir.models import (
    CanonicalTable,
    CanonicalView,
    MigrationWarning,
)
from ._base_transformer import BaseTransformer
from ._view_rewriter import rewrite_oracle_view

_NEXTVAL_RE = re.compile(r"\b(\w+)\.NEXTVAL\b", re.IGNORECASE)

# Tipos SQL Server que soportan IDENTITY(1,1)
_INT_TYPES_IDENTITY = frozenset({"BIGINT", "INT", "SMALLINT", "TINYINT"})


class OracleToSQLServerTransformer(BaseTransformer):
    """Transforma IR Oracle a IR SQL Server.

    Args:
        number_fallback: Tipo destino cuando NUMBER no tiene precisión.
            Valores recomendados: "FLOAT", "NUMERIC(38,10)", "NUMERIC(18,4)".
    """

    MAX_IDENTIFIER_LENGTH = MAX_SQLSERVER_IDENTIFIER_LENGTH
    _TARGET_DIALECT = "SQL Server"
    _TARGET_FAMILY = "sqlserver"
    _SOURCE_ENGINE = "oracle"
    _TARGET_ENGINE = "sqlserver"

    def _writer_options(self) -> WriterOptions:
        """Opciones del escritor propio: las del constructor (R-5 de TY-11)."""
        return replace(super()._writer_options(), number_fallback=self._number_fallback)

    def __init__(self, number_fallback: str = "FLOAT") -> None:
        self._number_fallback = number_fallback

    def _transform_view(self, view: CanonicalView) -> CanonicalView:
        result = rewrite_oracle_view(
            view,
            sysdate_fn="GETDATE()",
            systimestamp_fn="SYSDATETIME()",
            user_fn="SYSTEM_USER",
            schema=view.schema,
        )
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

        # Garantizar is_primary_key correcto antes de transformar columnas
        pk_set = {n.upper() for n in table.primary_key}
        for col in new_table.columns:
            if col.name.upper() in pk_set:
                col.is_primary_key = True

        new_table.columns = [self._column_for(table.name, col) for col in new_table.columns]
        new_table.primary_key = self._adapt_identifiers(table.name, table.primary_key, new_table)
        new_table.indexes = [self._transform_index(table.name, idx, new_table) for idx in table.indexes]
        new_table.foreign_keys = [self._transform_fk(table.name, fk, new_table) for fk in table.foreign_keys]

        self._handle_sequence_columns(new_table)
        self._handle_pk_identity(new_table)

        return new_table

    def _handle_pk_identity(self, table: CanonicalTable) -> None:
        """Marca la columna PK única como IDENTITY(1,1) si es tipo entero."""
        if len(table.primary_key) != 1:
            return  # PK compuesta: IDENTITY no aplica

        pk_col_name = table.primary_key[0]
        pk_col = next(
            (c for c in table.columns if c.name == pk_col_name and not c.omit),
            None,
        )
        if pk_col is None or pk_col.auto_increment:
            return  # Ya marcada (por NEXTVAL) o no encontrada

        base_type = pk_col.target_type.split("(")[0].upper().strip()
        if base_type not in _INT_TYPES_IDENTITY:
            # NUMBER sin precisión en PK → resolve devuelve FLOAT; BIGINT (TY-02, 9.1.0)
            oracle_base = pk_col.source_type.upper().split("(")[0].strip()
            if oracle_base != "NUMBER" or pk_col.precision is not None:
                return
            pk_col.target_type = "BIGINT"
            pk_col.ddl_comment = None
            pk_col.warnings = [w for w in pk_col.warnings if w.severity != "WARNING"]

        pk_col.auto_increment = True
        pk_col.nullable = False
        table.warnings.append(
            MigrationWarning(
                table=table.name,
                column=pk_col_name,
                category="AUTO_INCREMENT",
                source_type=pk_col.source_type,
                target_type=pk_col.target_type,
                message=f"Columna PK '{pk_col_name}' marcada como IDENTITY(1,1)",
                severity="INFO",
            )
        )

    def _handle_sequence_columns(self, table: CanonicalTable) -> None:
        """Detecta columnas con DEFAULT .NEXTVAL y las convierte a IDENTITY(1,1)."""
        for col in table.columns:
            if col.omit:
                continue
            seq_name = _detect_sequence(col.default)
            if seq_name is None:
                continue

            col.auto_increment = True
            col.default = None

            if not col.is_primary_key and col.name not in table.primary_key:
                table.warnings.append(
                    MigrationWarning(
                        table=table.name,
                        column=col.name,
                        category="AUTO_INCREMENT",
                        target_type="IDENTITY(1,1)",
                        message=(
                            f"Columna '{col.name}' usa secuencia '{seq_name}' pero no es PK; "
                            "IDENTITY(1,1) requiere PK en SQL Server — se añade como PK automáticamente"
                        ),
                        severity="WARNING",
                    )
                )
                col.is_primary_key = True
                if col.name not in table.primary_key:
                    table.primary_key.insert(0, col.name)
            else:
                table.warnings.append(
                    MigrationWarning(
                        table=table.name,
                        column=col.name,
                        category="AUTO_INCREMENT",
                        target_type="IDENTITY(1,1)",
                        message=f"Secuencia Oracle '{seq_name}' convertida a IDENTITY(1,1)",
                        severity="INFO",
                    )
                )


def _detect_sequence(default: str | None) -> str | None:
    """Retorna el nombre de la secuencia si el default contiene .NEXTVAL."""
    if not default:
        return None
    m = _NEXTVAL_RE.search(default)
    return m.group(1) if m else None


__all__: list[str] = ["OracleToSQLServerTransformer"]
