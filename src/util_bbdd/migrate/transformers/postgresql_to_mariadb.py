"""Transformer PostgreSQL → MariaDB.

Responsabilidades:
  - Mapear tipos PostgreSQL a sus equivalentes MariaDB usando type_map_postgresql_to_mariadb.
  - Verificar longitud de identificadores (max 64 chars en MariaDB).
  - Manejar CHARACTER VARYING sin límite (char_length=None) → LONGTEXT.
  - Marcar FKs externas (ref_table fuera del schema) con aviso.
  - Preservar la flag auto_increment (SERIAL); MariaDBDDLEmitter emitirá AUTO_INCREMENT.
  - Poblar MigrationWarning por cada decisión no trivial.
  - Vistas: pass-through v1 (sin reescritura SQL); warning indicando revisión manual.
"""

from __future__ import annotations

from copy import deepcopy

from .._compat.identifier_rules import MAX_MARIADB_IDENTIFIER_LENGTH, check_identifier
from .._compat.type_map_postgresql_to_mariadb import resolve_postgresql_type_mariadb
from ..ir.models import (
    CanonicalColumn,
    CanonicalView,
    MigrationWarning,
)
from ._base_transformer import BaseTransformer
from ._mariadb_limits import BIT_MAX as _BIT_MAX, text_type


class PostgreSQLToMariaDBTransformer(BaseTransformer):
    """Transforma IR PostgreSQL a IR MariaDB.

    El campo ``CanonicalColumn.source_type`` contiene el tipo fuente PostgreSQL
    (DATA_TYPE de INFORMATION_SCHEMA en uppercase); el nombre del campo es histórico.

    Args:
        numeric_fallback: Tipo destino del ``NUMERIC`` sin precisión.
        charset: Charset MariaDB de la tabla; fija la longitud máxima de ``VARCHAR`` (9.3.0).
    """

    def __init__(self, numeric_fallback: str | None = None, charset: str = "utf8mb4") -> None:
        #: Tipo destino del ``NUMERIC`` sin precisión; ``None``: la precisión y escala de siempre (38, 10).
        self._numeric_fallback = numeric_fallback
        self._charset = charset

    MAX_IDENTIFIER_LENGTH = MAX_MARIADB_IDENTIFIER_LENGTH
    _TARGET_DIALECT = "MariaDB"
    _TARGET_FAMILY = "mariadb"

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
                    "COALESCE, EXTRACT, GENERATE_SERIES, etc.) para compatibilidad MariaDB"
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
        mapping = resolve_postgresql_type_mariadb(pg_base)

        if mapping is None:
            new_col.target_type = "LONGTEXT"
            new_col.ddl_comment = f"-- AVISO: tipo PostgreSQL '{col.source_type}' desconocido → LONGTEXT"
            new_col.warnings.append(
                MigrationWarning(
                    table=table_name,
                    column=col.name,
                    category="TYPE",
                    source_type=col.source_type,
                    target_type="LONGTEXT",
                    message=f"Tipo PostgreSQL '{col.source_type}' no reconocido; mapeado a LONGTEXT",
                    severity="WARNING",
                )
            )
            return new_col

        target_type = self._resolve_mariadb_type(pg_base, mapping.target_type, col, table_name, new_col.warnings)
        new_col.target_type = target_type

        self._add_mapping_warning(table_name, col, new_col, mapping)

        return new_col

    def _resolve_mariadb_type(
        self,
        pg_base: str,
        mariadb_base: str,
        col: CanonicalColumn,
        table_name: str,
        warnings: list[MigrationWarning],
    ) -> str:
        """Construye el tipo MariaDB con parámetros según el tipo PostgreSQL fuente (avisos en ``warnings``)."""
        if pg_base in ("CHARACTER VARYING", "CHARACTER"):
            # char_length=None indica sin límite → LONGTEXT
            if pg_base == "CHARACTER VARYING" and col.char_length is None:
                return "LONGTEXT"
            # Límite en caracteres según el charset (16383 en utf8mb4) y CHAR hasta 255; hasta 9.2.x se comparaba con
            # 65535 y VARCHAR(20000) o CHAR(300) daban DDL inválido (C-9 y § 3.3 de R-0, 9.3.0)
            return text_type(
                col.char_length or 1,
                fixed=pg_base == "CHARACTER",
                charset=self._charset,
                table=table_name,
                column=col,
                warnings=warnings,
            )

        if pg_base in ("NUMERIC", "DECIMAL"):
            if col.precision is None:
                # NUMERIC sin precisión: numeric_fallback del planificador (9.1.0); con aviso desde 9.3.0 (C-4a)
                target = self._numeric_fallback or f"DECIMAL(38,{col.scale if col.scale is not None else 10})"
                return self._numeric_without_precision(table_name, col, target, warnings)
            p = col.precision or 38
            s = col.scale if col.scale is not None else 10
            return f"DECIMAL({p},{s})"

        if pg_base == "BIT":
            # char_length = número de bits: BIT(n) nativo hasta 64; por encima MariaDB/MySQL lo rechazan (error 1439)
            # y va la cadena de bits como texto, como hacia Oracle (C-19 de R-0, 9.3.0)
            length = col.char_length or 1
            if length <= _BIT_MAX:
                return f"BIT({length})"
            target = text_type(length, fixed=True, charset=self._charset, table=table_name, column=col, warnings=[])
            warnings.append(
                MigrationWarning(
                    table=table_name,
                    column=col.name,
                    category="TYPE",
                    source_type=f"BIT({length})",
                    target_type=target,
                    message=f"BIT({length}) supera el máximo de MariaDB/MySQL (BIT({_BIT_MAX})); mapeado a {target} "
                    "con la cadena de bits ('0101…')",
                    severity="WARNING",
                )
            )
            return target

        if pg_base == "BIT VARYING":
            # La cadena de bits como texto ('0101…'), como BIT(n > 64): VARCHAR(n) o, si no cabe con el charset,
            # LONGTEXT con aviso (D-5, 9.3.0; antes VARBINARY(ceil(n/8)), que el volcado no podía llenar)
            length = col.char_length or 1
            return text_type(
                length, fixed=False, charset=self._charset, table=table_name, column=col, warnings=warnings
            )

        # Tipos fijos (mariadb_base ya contiene el tipo completo, ej. "TINYINT(1)", "DATETIME(6)")
        return mariadb_base


__all__: list[str] = ["PostgreSQLToMariaDBTransformer"]
