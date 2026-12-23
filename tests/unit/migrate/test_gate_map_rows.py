"""Puerta de equivalencia de tipos, G-5 (R-5 de TY-11): las entradas de los mapas de tipos de v1.

Ver ``_map_rows.py``. Cada tipo origen de los antiguos mapas, con cada variante real, planificado hacia cada destino
con las opciones por defecto (las opciones las cubre G-2), salvo ``mariadb_row_size="warn"`` hacia MariaDB/MySQL: cada
tabla tiene muchas columnas y con ``"fit"`` el tamaño de fila de unas cambiaría el tipo de otras. Fija en ``tests/fixtures/migrate_gate/map_rows.json`` el
tipo, el comentario, ``omit`` y los avisos completos de cada columna y la huella de cada plan. Se regenera con
``UTIL_BBDD_UPDATE_GATE=1``, como G-1 a G-4.
"""

from __future__ import annotations

import pytest

from . import _gate, _map_rows

pytestmark = pytest.mark.unit


def _snapshot() -> _gate.Deduplicated:
    snapshot = _gate.Deduplicated()
    for source, target in _gate.probe_pairs():
        options = {"mariadb_row_size": "warn"} if target in ("mariadb", "mysql") else {}
        planner = _gate.MigrationPlanner(
            source_engine=source, target_engine=target, **_gate.text_options(target), **options
        )
        plan = _gate.plan_without_db(planner, "S", lambda s=source: _map_rows.tables(s))
        snapshot.add(f"{source}>{target} (huella)", plan.fingerprint())
        for table in plan.tables:
            source_type = table.name
            for column in table.columns:
                variant = _map_rows.VARIANTS[int(column.name[1:]) - 1]
                snapshot.add(
                    f"{source}>{target} {source_type} {variant}",
                    {
                        "target_type": column.target_type,
                        "ddl_comment": column.ddl_comment,
                        "omit": column.omit,
                        "warnings": [_gate.warning_dict(w) for w in column.warnings],
                    },
                )
    return snapshot


def test_map_rows() -> None:
    _gate.check_snapshot("map_rows", _snapshot().as_dict())


def test_every_map_type_has_a_real_variant() -> None:
    """Cada tipo de los mapas tiene al menos una columna: una regla de ``irreal`` demasiado estricta lo dejaría fuera."""
    empty = [
        f"{source}:{table.name}"
        for source in ("oracle", "mariadb", "sqlserver", "postgresql")
        for table in _map_rows.tables(source)
        if not table.columns
    ]
    assert empty == []
