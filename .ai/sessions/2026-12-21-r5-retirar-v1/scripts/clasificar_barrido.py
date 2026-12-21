"""Separa las diferencias del barrido en entradas irreales (que ningún extractor produce) y diferencias reales.

Recalcula A (todos los pares y juegos de opciones) y B (transformers sin planificador) y, para cada columna que
difiere, comprueba si su variante es irreal para el tipo origen con ``realismo.irreal``. Lo que ninguna regla
explica se lista como diferencia real.

Uso, desde la raíz: ``venv/Scripts/python .ai/sessions/2026-12-21-r5-retirar-v1/scripts/clasificar_barrido.py --todas``
(con ``--todas`` el barrido genera también las variantes irreales; las reglas están en ``realismo.py``).
"""

from __future__ import annotations

import re
import sys

from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import barrido_v1_v2 as b  # noqa: E402

from realismo import irreal  # noqa: E402

def _type_of(table: str, keys: list[str]) -> str:
    for key in [*keys, "TIPO_INEXISTENTE"]:
        if b._table_name(key) == table:
            return key
    return table


def classify(family: str, keys: list[str], lines: list[str], label: str, real: dict[str, set[str]], reasons: Counter):
    for line in lines:
        m = re.match(r"/(T_\w+)/(?:columns/)?C(\d{3})/", line)
        if not m:
            continue
        source_type = _type_of(m[1], keys)
        variant = b.VARIANTS[int(m[2]) - 1]
        reason = irreal(family, source_type, variant)
        if reason:
            reasons[reason] += 1
        else:
            real[f"{label} {source_type} {variant}"].add(line)


def main() -> int:
    keys = b.map_keys()
    real: dict[str, set[str]] = defaultdict(set)
    reasons: Counter[str] = Counter()
    for source, target in b._gate.probe_pairs():
        family = "mariadb" if source == "mysql" else source
        for option_label, options in b._gate.OPTION_SETS.items():
            v1 = b.plan_view(source, target, options, "v1", lambda f=family: b.map_tables(f, keys[f]))
            v2 = b.plan_view(source, target, options, "v2", lambda f=family: b.map_tables(f, keys[f]))
            lines = list(b.diff(v1["columns"], v2["columns"]))
            classify(family, keys[family], [f"/{line.lstrip('/')}" for line in lines], f"A {source}->{target} [{option_label}]", real, reasons)
    b._cases()
    for cls, family, ctor, text in b.TRANSFORMER_CASES:
        views = []
        for own in (False, True):
            transformer = cls(**ctor)
            if text:
                transformer.configure_oracle_text(**text)  # type: ignore[attr-defined]
            if own:
                writer = transformer._own_type_writer()
                assert writer is not None
                transformer.use_type_writer(writer)
            views.append(b.transform_view(transformer, b.map_tables(family, keys[family])))
        lines = [line for line in b.diff(views[0], views[1]) if "/columns/C" in line]
        label = f"B {cls.__name__}({ctor or ''}){f' {text}' if text else ''}"
        classify(family, keys[family], lines, label, real, reasons)
    print("Diferencias explicadas por entradas irreales (columna x campo):")
    for reason, n in reasons.most_common():
        print(f"  {n:6d}  {reason}")
    print(f"Diferencias REALES: {len(real)} casos")
    for case, lines in sorted(real.items()):
        print(f"  {case}")
        for line in sorted(lines)[:6]:
            print(f"      {line[:220]}")
    return 1 if real else 0


if __name__ == "__main__":
    sys.exit(main())
