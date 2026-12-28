"""Acciones de clave foránea que Oracle no tiene, comunes a los tres orígenes."""

from __future__ import annotations

from ..ir.models import CanonicalFK, MigrationWarning

#: Lo mismo que no poner la cláusula en Oracle.
_NO_ACTION = frozenset({"", "NO ACTION", "RESTRICT"})
#: ``ON DELETE`` que admite Oracle.
_ON_DELETE = _NO_ACTION | {"CASCADE", "SET NULL"}


def oracle_fk_warnings(table_name: str, fk: CanonicalFK) -> list[MigrationWarning]:
    """Avisos de las cláusulas de ``fk`` que ``OracleDDLEmitter`` omite: ``ON UPDATE`` y ``ON DELETE SET DEFAULT``."""
    warnings: list[MigrationWarning] = []
    if (fk.on_update or "").upper() not in _NO_ACTION:
        warnings.append(
            MigrationWarning(
                table=table_name,
                column=None,
                category="FOREIGN_KEY",
                target_type="FK (ON UPDATE ignorado)",
                code="FK_ON_UPDATE_IGNORED",
                message=(
                    f"FK '{fk.name}': ON UPDATE {fk.on_update} no soportado en Oracle; "
                    "la cláusula será omitida — Oracle solo soporta ON DELETE CASCADE/SET NULL"
                ),
                severity="WARNING",
            )
        )
    if (fk.on_delete or "").upper() not in _ON_DELETE:
        warnings.append(
            MigrationWarning(
                table=table_name,
                column=None,
                category="FOREIGN_KEY",
                target_type="FK (ON DELETE ignorado)",
                code="FK_ON_DELETE_IGNORED",
                message=(
                    f"FK '{fk.name}': ON DELETE {fk.on_delete} no soportado en Oracle; la cláusula será omitida y el "
                    "destino rechazará borrar una fila que tenga hijas"
                ),
                severity="WARNING",
            )
        )
    return warnings


__all__: list[str] = ["oracle_fk_warnings"]
