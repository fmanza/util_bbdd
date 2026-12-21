"""TIMESTAMP de Oracle en IR construido a mano (``scale`` sin ``fractional_precision``): v1 frente al escritor propio.

Uso, desde la raíz: ``venv/Scripts/python .ai/sessions/2026-12-21-r5-retirar-v1/scripts/timestamp_a_mano.py``.
"""

from __future__ import annotations

import sys

from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import barrido_v1_v2 as b  # noqa: E402

from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable  # noqa: E402
from util_bbdd.migrate.transformers import (  # noqa: E402
    OracleToMariaDBTransformer,
    OracleToPostgreSQLTransformer,
    OracleToSQLServerTransformer,
)

TYPES = [
    f"TIMESTAMP{p}{z}"
    for p in ("", "(6)", "(9)")
    for z in ("", " WITH TIME ZONE", " WITH LOCAL TIME ZONE")
]
ATTRS = [{"scale": s} for s in (None, 0, 3, 6, 9)] + [{"scale": 3, "fractional_precision": 6}]


def tables() -> list[CanonicalTable]:
    columns = []
    for t in TYPES:
        for kw in ATTRS:
            i = len(columns) + 1
            columns.append(CanonicalColumn(f"C{i:03d}", f"C{i:03d}", t, "", True, None, "", i, **kw))
    return [CanonicalTable("T", "T", "S", columns, [], [], [], "", [])]


def main() -> int:
    total = 0
    for cls in (OracleToMariaDBTransformer, OracleToPostgreSQLTransformer, OracleToSQLServerTransformer):
        views = []
        for own in (False, True):
            t = cls()
            if own:
                writer = t._own_type_writer()
                assert writer is not None
                t.use_type_writer(writer)
            views.append(b.transform_view(t, tables()))
        found = [line for line in b.diff(views[0], views[1]) if "/columns/C" in line]
        labels = {f"C{i:03d}": f"{t} {kw}" for i, (t, kw) in enumerate(((t, kw) for t in TYPES for kw in ATTRS), 1)}
        print(f"== {cls.__name__}: {len(found)} diferencias")
        for line in found:
            print(f"   [{labels[line.split('/')[3]]}] {line[:200]}")
        total += len(found)
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
