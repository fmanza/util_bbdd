"""R-5 paso 4: quita la parte de tipos de v1 de los 12 transformers por par.

Quita ``_transform_column`` y, hasta un punto fijo, cada método o nombre privado de módulo (función, constante) de
esos ficheros que ya nadie referencia en ``src/`` (ni el propio fichero). Conserva el final de línea de cada fichero.
Los imports que quedan sin uso los quita después ``ruff check --fix`` (F401).

Uso, desde la raíz: ``venv/Scripts/python .ai/sessions/2026-12-21-r5-retirar-v1/scripts/quitar_v1_transformers.py``.
"""

from __future__ import annotations

import ast
import re

from pathlib import Path

SRC = Path("src/util_bbdd")
T = SRC / "migrate" / "transformers"
FILES = sorted(
    T / f"{s}_to_{t}.py"
    for s, targets in {
        "oracle": ("mariadb", "postgresql", "sqlserver"),
        "mariadb": ("oracle", "postgresql", "sqlserver"),
        "sqlserver": ("mariadb", "oracle", "postgresql"),
        "postgresql": ("mariadb", "oracle", "sqlserver"),
    }.items()
    for t in targets
)
#: Métodos que se quitan siempre (la entrada de v1).
ALWAYS = {"_transform_column"}
#: Métodos que nunca se quitan aunque no se llamen por nombre en src (los llama la base o el planificador).
KEEP = {
    "__init__",
    "_writer_options",
    "_transform_view",
    "_transform_table",
    "_transform_index",
    "_transform_fk",
    "_extra_fk_warnings",
    "_transform_routine",
}


def read(path: Path) -> tuple[str, bool]:
    raw = path.read_bytes().decode("utf-8")
    return raw.replace("\r\n", "\n"), "\r\n" in raw


def write(path: Path, text: str, crlf: bool) -> None:
    path.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))


def src_text_without(path: Path) -> str:
    """Todo ``src/`` salvo los 12 transformers, para saber si un nombre se usa fuera.

    Los 12 repiten nombres de métodos privados (``_build_target_type``, ``_resolve_pg_type``…) que no comparten: un
    nombre de un transformer solo cuenta como usado si aparece en su propio fichero o fuera de los 12.
    """
    return "\n".join(read(p)[0] for p in SRC.rglob("*.py") if p not in FILES)


def removable(path: Path, text: str, removed: set[str]) -> list[tuple[int, int, str]]:
    """Rangos (inicio, fin, nombre) de definiciones que se pueden quitar en esta pasada."""
    tree = ast.parse(text)
    outside = src_text_without(path)
    ranges: list[tuple[int, int, str]] = []

    def used(name: str, node: ast.AST) -> bool:
        # Referencias en el fichero fuera de la propia definición, o en el resto de src
        lines = text.splitlines()
        start = (node.decorator_list[0].lineno if getattr(node, "decorator_list", None) else node.lineno) - 1
        rest = "\n".join(lines[:start] + lines[node.end_lineno :])
        pattern = re.compile(rf"\b{re.escape(name)}\b")
        return bool(pattern.search(rest) or pattern.search(outside))

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name not in KEEP:
                    if item.name in ALWAYS or not used(item.name, item):
                        start = item.decorator_list[0].lineno if item.decorator_list else item.lineno
                        ranges.append((start, item.end_lineno or item.lineno, item.name))
        elif isinstance(node, (ast.FunctionDef, ast.Assign, ast.AnnAssign)):
            names = (
                [node.name]
                if isinstance(node, ast.FunctionDef)
                else [t.id for t in (node.targets if isinstance(node, ast.Assign) else [node.target])
                      if isinstance(t, ast.Name)]
            )
            for name in names:
                if name.startswith("_") and name != "__all__" and not used(name, node):
                    start = node.decorator_list[0].lineno if isinstance(node, ast.FunctionDef) and node.decorator_list else node.lineno
                    ranges.append((start, node.end_lineno or node.lineno, name))
    return [r for r in ranges if r[2] not in removed or r[2] in ALWAYS]


def strip(path: Path) -> list[str]:
    text, crlf = read(path)
    gone: list[str] = []
    while True:
        ranges = removable(path, text, set())
        if not ranges:
            break
        lines = text.split("\n")
        for start, end, name in sorted(ranges, reverse=True):
            # Comentarios pegados justo encima de la definición
            first = start - 1
            while first > 0 and lines[first - 1].strip().startswith("#"):
                first -= 1
            del lines[first:end]
            gone.append(name)
        text = "\n".join(lines)
    write(path, text, crlf)
    return gone


for path in FILES:
    print(path.name, strip(path))
