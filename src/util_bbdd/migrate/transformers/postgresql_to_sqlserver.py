"""Transformer PostgreSQL → SQL Server.

Responsabilidades:
  - Mapear tipos PostgreSQL a sus equivalentes SQL Server usando type_map_postgresql_to_sqlserver.
  - Verificar longitud de identificadores (max 128 chars en SQL Server).
  - Manejar CHARACTER VARYING sin límite (char_length=None) → NVARCHAR(MAX).
  - Manejar CHARACTER VARYING > 4000 → NVARCHAR(MAX) con warning.
  - Marcar FKs externas (ref_table fuera del schema) con aviso.
  - Preservar la flag auto_increment (SERIAL); SQLServerDDLEmitter emitirá IDENTITY(1,1).
  - Poblar MigrationWarning por cada decisión no trivial.
  - Vistas: pass-through v1 (sin reescritura SQL); warning indicando revisión manual.
"""

from __future__ import annotations

from copy import deepcopy

from .._compat.identifier_rules import MAX_SQLSERVER_IDENTIFIER_LENGTH, check_identifier
from .._compat.type_map_postgresql_to_sqlserver import resolve_postgresql_type_sqlserver
from ..ir.models import (
    CanonicalColumn,
    CanonicalView,
    MigrationWarning,
)
from ._base_transformer import BaseTransformer
from ._sqlserver_limits import VARBINARY_MAX as _SS_VARCHAR_MAX, too_long

# NVARCHAR máximo en SQL Server sin MAX
_SS_NVARCHAR_MAX: int = 4000


class PostgreSQLToSQLServerTransformer(BaseTransformer):
    """Transforma IR PostgreSQL a IR SQL Server.

    El campo ``CanonicalColumn.source_type`` contiene el tipo fuente PostgreSQL
    (DATA_TYPE de INFORMATION_SCHEMA en uppercase); el nombre del campo es histórico.
    """

    def __init__(self, numeric_fallback: str | None = None) -> None:
        #: Tipo destino del ``NUMERIC`` sin precisión; ``None``: la precisión y escala de siempre (38, 10).
        self._numeric_fallback = numeric_fallback

    MAX_IDENTIFIER_LENGTH = MAX_SQLSERVER_IDENTIFIER_LENGTH
    _TARGET_DIALECT = "SQL Server"
    _TARGET_FAMILY = "sqlserver"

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
                    "Vista PostgreSQL emitida sin reescritura de SQL dialect-específico (v1 pass-through); "
                    "revisar manualmente funciones PostgreSQL (NOW(), CURRENT_TIMESTAMP, "
                    "COALESCE, EXTRACT, GENERATE_SERIES, etc.) para compatibilidad SQL Server"
                ),
                severity="WARNING",
            )
        )
        return result

    def _transform_column(self, table_name: str, col: CanonicalColumn) -> CanonicalColumn:
        new_col = deepcopy(col)

        col_name_adapted, id_warn = check_identifier(col.name, self.MAX_IDENTIFIER_LENGTH)
        if id_warn:
            new_col.name = col_name_adapted
            new_col.warnings.append(
                MigrationWarning(
                    table=table_name,
                    column=col.name,
                    category="IDENTIFIER",
                    target_type=col_name_adapted,
                    message=id_warn,
                    severity="WARNING",
                )
            )

        pg_base = col.source_type.upper().strip()
        mapping = resolve_postgresql_type_sqlserver(pg_base)

        if mapping is None:
            new_col.target_type = "NVARCHAR(MAX)"
            new_col.ddl_comment = f"-- AVISO: tipo PostgreSQL '{col.source_type}' desconocido → NVARCHAR(MAX)"
            new_col.warnings.append(
                MigrationWarning(
                    table=table_name,
                    column=col.name,
                    category="TYPE",
                    source_type=col.source_type,
                    target_type="NVARCHAR(MAX)",
                    message=f"Tipo PostgreSQL '{col.source_type}' no reconocido; mapeado a NVARCHAR(MAX)",
                    severity="WARNING",
                )
            )
            return new_col

        if pg_base == "BIT" and (col.char_length or 1) == 1:
            new_col.target_type = "BIT"  # BIT(1) es exacto en SQL Server: sin aviso (D-5, 9.3.0)
            return new_col
        target_type = self._resolve_ss_type(table_name, new_col, pg_base, mapping.target_type)
        new_col.target_type = target_type

        self._add_mapping_warning(table_name, col, new_col, mapping)

        return new_col

    def _resolve_ss_type(
        self,
        table_name: str,
        col: CanonicalColumn,
        pg_base: str,
        ss_base: str,
    ) -> str:
        """Construye el tipo SQL Server con parámetros según el tipo PostgreSQL fuente."""
        if pg_base == "CHARACTER VARYING":
            # char_length=None indica sin límite → NVARCHAR(MAX)
            if col.char_length is None:
                return "NVARCHAR(MAX)"
            if col.char_length > _SS_NVARCHAR_MAX:
                # El mismo texto que desde Oracle y MariaDB (C-8 de R-0, 9.3.0)
                return self._too_long(
                    table_name, col, f"CHARACTER VARYING({col.char_length})", "NVARCHAR(MAX)", _SS_NVARCHAR_MAX
                )
            return f"NVARCHAR({col.char_length})"

        if pg_base == "CHARACTER":
            length = col.char_length or 1
            if length > _SS_NVARCHAR_MAX:
                # NCHAR admite hasta 4000: hasta 9.2.x, CHARACTER(5000) daba DDL inválido (§ 3.3 de R-0, 9.3.0)
                return self._too_long(table_name, col, f"CHARACTER({length})", "NVARCHAR(MAX)", _SS_NVARCHAR_MAX)
            return f"NCHAR({length})"

        if pg_base in ("NUMERIC", "DECIMAL"):
            if col.precision is None:
                # NUMERIC sin precisión: numeric_fallback del planificador (9.1.0); con aviso desde 9.3.0 (C-4a)
                target = self._numeric_fallback or f"NUMERIC(38,{col.scale if col.scale is not None else 10})"
                return self._numeric_without_precision(table_name, col, target, col.warnings)
            p = col.precision or 38
            s = col.scale if col.scale is not None else 10
            return f"NUMERIC({p},{s})"

        if pg_base in ("BIT", "BIT VARYING"):
            # La cadena de bits como texto: BIT(n > 1) → CHAR(n), BIT VARYING(n) → VARCHAR(n); por encima de 8000,
            # VARCHAR(MAX) con aviso (D-5, 9.3.0; antes BIT, que perdía los bits, y VARBINARY)
            length = col.char_length or 1
            if length > _SS_VARCHAR_MAX:
                return self._too_long(table_name, col, f"{pg_base}({length})", "VARCHAR(MAX)", _SS_VARCHAR_MAX)
            return f"{'CHAR' if pg_base == 'BIT' else 'VARCHAR'}({length})"

        # Tipos fijos (ss_base ya contiene el tipo completo, ej. "NVARCHAR(MAX)", "DATETIME2(6)")
        return ss_base

    @staticmethod
    def _too_long(table_name: str, col: CanonicalColumn, source: str, target: str, limit: int) -> str:
        """``target`` con su aviso y comentario: ``source`` supera ``limit`` en SQL Server."""
        col.ddl_comment = f"-- AVISO: {source} → {target} (supera el límite de SQL Server {limit})"
        return too_long(table_name, col.original_name, source, target, limit, col.warnings)


__all__: list[str] = ["PostgreSQLToSQLServerTransformer"]
