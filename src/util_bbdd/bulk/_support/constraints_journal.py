"""Diario de constraints desactivadas: qué reactivar si el proceso muere a mitad (G31; común desde 9.5.0).

Lo escriben ``dump`` y, con ``ParallelOptions.constraints_journal``, la carga paralela de ``bulk`` (B-10). Lo lee
``util_bbdd.dump.restore_constraints``.
"""

from __future__ import annotations

import json
import os

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

JOURNAL_FORMAT = "util_bbdd.dump_constraints_journal"
JOURNAL_FORMAT_VERSION = 1


def write_constraints_journal(
    path: Path,
    *,
    dialect: str,
    schema: str | None,
    tables: Sequence[str] = (),
    constraints: Sequence[tuple[str, str]] = (),
    previous_states: Sequence[tuple[str, str, str]] = (),
    server: str | None = None,
    database: str | None = None,
) -> None:
    """Escribe el diario (atómico: fichero temporal + ``os.replace``) **antes** de desactivar nada.

    ``previous_states`` (9.6.0): ``(tabla, nombre, estado)`` de lo que ya no estaba en su estado normal
    (``dialect.integrity_states``), para no activarlo al restaurar. Una versión anterior ignora esta clave.

    ``server`` y ``database`` (11.1.0): dónde se desactivó (``metadata.facts.server_identity``), para no restaurar en otra
    base; ``None`` si no se sabe. Una versión anterior ignora estas claves.

    Raises:
        OSError: Si no se puede escribir.
    """
    data = {
        "format": JOURNAL_FORMAT,
        "format_version": JOURNAL_FORMAT_VERSION,
        "dialect": dialect,
        "schema": schema,
        "server": server,
        "database": database,
        "created_at": datetime.now(UTC).isoformat(),
        "tables": list(tables),
        "constraints": [list(pair) for pair in constraints],
        "previous_states": [list(state) for state in previous_states],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.tmp")
    partial.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(partial, path)


__all__: list[str] = ["JOURNAL_FORMAT", "JOURNAL_FORMAT_VERSION", "write_constraints_journal"]
