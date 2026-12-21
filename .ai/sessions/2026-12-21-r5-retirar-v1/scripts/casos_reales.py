"""Casos con los atributos que dan los extractores reales, para los tipos dudosos del barrido.

Uso, desde la raíz: ``venv/Scripts/python .ai/sessions/2026-12-21-r5-retirar-v1/scripts/casos_reales.py``.
"""

from __future__ import annotations

import sys

from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import barrido_v1_v2 as b  # noqa: E402

from util_bbdd.migrate.ir.models import CanonicalColumn, CanonicalTable  # noqa: E402

#: familia origen → [(tipo, atributos como los da el extractor)]
CASES: dict[str, list[tuple[str, dict[str, Any]]]] = {
    "oracle": [
        ("TIMESTAMP", {"scale": n, "fractional_precision": n}) for n in (0, 3, 6, 9)
    ]
    + [("TIMESTAMP WITH TIME ZONE", {"scale": 6, "fractional_precision": 6})],
    "sqlserver": [
        ("FLOAT", {"precision": 53}),
        ("FLOAT", {"precision": 24}),
        ("REAL", {"precision": 24}),
        ("MONEY", {"precision": 19, "scale": 4}),
        ("SMALLMONEY", {"precision": 10, "scale": 4}),
        ("SMALLMONEY", {}),
        ("MONEY", {}),
    ],
}


def table(family: str) -> list[CanonicalTable]:
    columns = [
        CanonicalColumn(
            name=f"C{i:03d}",
            original_name=f"C{i:03d}",
            source_type=t,
            target_type="",
            nullable=True,
            default=None,
            comment="",
            ordinal=i,
            **kw,
        )
        for i, (t, kw) in enumerate(CASES[family], start=1)
    ]
    return [CanonicalTable("R", "R", "S", columns, [], [], [], "", [])]


def main() -> None:
    for family in CASES:
        for target in ("oracle", "mariadb", "mysql", "sqlserver", "postgresql"):
            if target == family:
                continue
            v1 = b.plan_view(family, target, {}, "v1", lambda f=family: table(f))
            v2 = b.plan_view(family, target, {}, "v2", lambda f=family: table(f))
            found = list(b.diff(v1["columns"], v2["columns"]))
            labels = {f"C{i:03d}": f"{t} {kw}" for i, (t, kw) in enumerate(CASES[family], start=1)}
            print(f"== {family}->{target}: {len(found)} diferencias")
            for line in found:
                col = line.split("/")[2]
                print(f"   [{labels.get(col, col)}] {line}")


if __name__ == "__main__":
    main()
