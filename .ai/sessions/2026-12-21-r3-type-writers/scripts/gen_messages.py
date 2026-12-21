"""Genera ``src/util_bbdd/migrate/_types/writers/_messages_<destino>.py`` desde los mapas de v1 (R-3 de TY-11, D-2).

Se ejecuta **una vez por destino**: después las tablas son datos de v2 y los mapas ``type_map_*`` se podrán retirar
(R-5). Copia literalmente cada entrada (tipo destino, aviso, nivel, alternativas y comentario), en el orden del mapa,
para todos los orígenes de ese destino.

Uso (desde la raíz del repositorio)::

    python .ai/sessions/2026-12-21-r3-type-writers/scripts/gen_messages.py postgresql
    python -m ruff format src/util_bbdd/migrate/_types/writers/_messages_postgresql.py
"""

from __future__ import annotations

import importlib
import sys

from pathlib import Path

from util_bbdd.migrate._compat._type_mapping import TypeMapping

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "src" / "util_bbdd" / "migrate" / "_types" / "writers"
SOURCES = ("oracle", "mariadb", "sqlserver", "postgresql")


def _mapping(source: str, target: str) -> dict[str, TypeMapping] | None:
    try:
        module = importlib.import_module(f"util_bbdd.migrate._compat.type_map_{source}_to_{target}")
    except ModuleNotFoundError:
        return None
    tables = [
        value
        for name, value in vars(module).items()
        if name.isupper() and isinstance(value, dict) and value and isinstance(next(iter(value.values())), TypeMapping)
    ]
    assert len(tables) == 1, f"type_map_{source}_to_{target}: {len(tables)} mapas"
    return tables[0]


def _entry(mapping: TypeMapping) -> str:
    args = [repr(mapping.target_type)]
    if mapping.warning_msg is not None:
        args.append(f"warning={mapping.warning_msg!r}")
    if mapping.severity != "INFO":
        args.append(f"severity={mapping.severity!r}")
    if mapping.proposals:
        args.append(f"proposals={mapping.proposals!r}")
    if mapping.ddl_comment is not None:
        args.append(f"ddl_comment={mapping.ddl_comment!r}")
    if mapping.requires_ddl_comment:
        args.append("requires_ddl_comment=True")
    return f"Message({', '.join(args)})"


def main(target: str) -> None:
    lines = [
        f'"""Textos de v1 hacia {target}: aviso, nivel, alternativas y comentario DDL por (familia origen, tipo origen).',
        "",
        "Generado una vez (R-3 de TY-11, D-2) desde los mapas ``type_map_*_to_" + target + "`` con",
        "``.ai/sessions/2026-12-21-r3-type-writers/scripts/gen_messages.py``. Desde entonces son datos de v2: se editan aquí.",
        "Las claves son también los tipos origen que el destino conoce; uno que no está es desconocido.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "from ._common import Message",
        "",
        "MESSAGES: dict[tuple[str, str], Message] = {",
    ]
    for source in SOURCES:
        mapping = _mapping(source, target)
        if mapping is None:
            continue
        lines.append(f"    # ── {source} ──")
        for key, entry in mapping.items():
            assert key == entry.source_base, f"{source}: clave {key!r} con source_base {entry.source_base!r}"
            lines.append(f"    ({source!r}, {key!r}): {_entry(entry)},")
    lines += ["}", "", '__all__: list[str] = ["MESSAGES"]', ""]
    path = OUT / f"_messages_{target}.py"
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"{path.relative_to(ROOT)}: {sum(1 for line in lines if line.startswith('    ('))} entradas")


if __name__ == "__main__":
    main(sys.argv[1])
