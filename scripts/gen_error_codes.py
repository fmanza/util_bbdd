"""Genera ``docs/api/error_codes.md``: el catálogo de ``code`` de las excepciones de util_bbdd (6.0.0).

Lee ``src/util_bbdd`` con ``ast``: cada ``raise X(..., code="...", params={...})`` aporta su código, su clase y las
claves de ``params``; cada clase de ``util_bbdd.exceptions``, su ``default_code`` (el de los ``raise`` sin ``code``).

Uso::

    python scripts/gen_error_codes.py           # reescribe la página
    python scripts/gen_error_codes.py --check   # falla (código 1) si la página no está al día
"""

from __future__ import annotations

import argparse
import ast
import sys

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "util_bbdd"
PAGE = ROOT / "docs" / "api" / "error_codes.md"


@dataclass
class CodeUse:
    classes: set[str] = field(default_factory=set)
    params: set[str] = field(default_factory=set)
    modules: set[str] = field(default_factory=set)


def explicit_codes() -> dict[str, CodeUse]:
    """``code`` → clases, claves de ``params`` y módulos donde se lanza."""
    found: dict[str, CodeUse] = defaultdict(CodeUse)
    for path in sorted(SRC.rglob("*.py")):
        module = path.relative_to(SRC.parent).with_suffix("").as_posix().replace("/", ".")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if _is_issue_call(node):
                _add_issue(found, node, module)
                continue
            if not isinstance(node, ast.Raise) or not isinstance(node.exc, ast.Call):
                continue
            call = node.exc
            keywords = {kw.arg: kw.value for kw in call.keywords if kw.arg}
            code = keywords.get("code")
            if not isinstance(code, ast.Constant) or not isinstance(code.value, str):
                continue
            use = found[code.value]
            if isinstance(call.func, ast.Name):
                use.classes.add(call.func.id)
            use.modules.add(module.removesuffix(".__init__"))
            params = keywords.get("params")
            if isinstance(params, ast.Dict):
                use.params.update(k.value for k in params.keys if isinstance(k, ast.Constant))
    return dict(found)


def _is_issue_call(node: ast.AST) -> bool:
    """``_issue("CODE", db_type, k=v)`` de ``connection/spec.py`` (8.0.0): problemas de ``ConnectionSpec.validate``.

    ``issues_error`` los lanza como ``InvalidArgumentError`` con ``db_type``, las claves del ``_issue`` e ``issues``.
    """
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_issue"
        and bool(node.args)
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    )


def _add_issue(found: dict[str, CodeUse], node: ast.AST, module: str) -> None:
    assert isinstance(node, ast.Call) and isinstance(node.args[0], ast.Constant)
    use = found[str(node.args[0].value)]
    use.classes.add("InvalidArgumentError")
    use.modules.add(module.removesuffix(".__init__"))
    use.params.update({"db_type", "issues"} | {kw.arg for kw in node.keywords if kw.arg})


def trace_map_issues() -> dict[str, set[str]]:
    """Códigos de detalle de ``DOC_TRACE_MAP_INVALID`` (6.1.0): cada ``errors.add("TRACE_MAP_...", texto, k=v)``."""
    found: dict[str, set[str]] = defaultdict(set)
    path = SRC / "doc" / "infrastructure" / "renderers" / "markdown" / "_trace.py"
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add"):
            continue
        if node.args and isinstance(node.args[0], ast.Constant) and str(node.args[0].value).startswith("TRACE_MAP_"):
            found[str(node.args[0].value)].update(kw.arg for kw in node.keywords if kw.arg)
    return dict(found)


def class_codes() -> list[tuple[str, str, str, str]]:
    """``(default_code, clase, categoría, primera línea del docstring)`` de las excepciones públicas."""
    sys.path.insert(0, str(SRC.parent))
    import util_bbdd.exceptions as public

    rows: list[tuple[str, str, str, str]] = []
    for name in public.__all__:
        cls = getattr(public, name)
        doc = (cls.__doc__ or "").strip().splitlines()
        rows.append((cls.default_code, name, cls.category, doc[0] if doc else ""))
    return sorted(rows)


def render() -> str:
    lines = [
        "# Códigos de error",
        "",
        "Desde 6.0.0, toda excepción de util_bbdd lleva `code` (identificador estable) y `params` (datos del error), para",
        "componer el mensaje en otro idioma sin analizar el texto de `str(exc)`, que sigue en español. Los `ValueError`",
        "y `TypeError` de validación son ahora `InvalidArgumentError` e `InvalidArgumentTypeError`, que **siguen siendo**",
        "`ValueError` y `TypeError`: un `except ValueError` existente funciona igual.",
        "",
        "```python",
        "from util_bbdd.exceptions import DatabaseException",
        "",
        "try:",
        '    planner = MigrationPlanner("mariadb", "oracle", type_overrides={"DATETIME": "VARCHAR2(30)"})',
        "except DatabaseException as exc:",
        "    print(exc.code)    # MIGRATE_TYPE_OVERRIDE_INVALID",
        "    print(exc.params)  # {'source_type': 'DATETIME', 'target_type': 'VARCHAR2(30)', ...}",
        "```",
        "",
        "Un código no cambia de significado entre versiones menores. Esta página la genera",
        "`scripts/gen_error_codes.py` desde el código (`--check` en los tests): no se edita a mano.",
        "",
        "## Códigos con parámetros",
        "",
        "Los lanzan `raise` concretos. `params` lleva estas claves (si el código sale de varios sitios, alguna puede",
        "faltar en uno de ellos: compruébala con `exc.params.get(...)`).",
        "",
        "| `code` | Excepción | `params` | Módulo |",
        "|---|---|---|---|",
    ]
    for code, use in sorted(explicit_codes().items()):
        params = ", ".join(f"`{p}`" for p in sorted(use.params)) or "—"
        classes = ", ".join(f"`{c}`" for c in sorted(use.classes))
        modules = ", ".join(f"`{m}`" for m in sorted(use.modules))
        lines.append(f"| `{code}` | {classes} | {params} | {modules} |")
    lines += [
        "",
        "## Detalle de `DOC_TRACE_MAP_INVALID`",
        "",
        '`params["errors"]` lista todos los errores del contenido del mapa de trazabilidad (6.1.0), cada uno como',
        '`{"code": ..., "params": {...}}`. `where` es la ruta del valor dentro del mapa (`tables.PEDIDOS.columns.ID`).',
        "",
        "| `code` | `params` |",
        "|---|---|",
    ]
    for code, keys in sorted(trace_map_issues().items()):
        lines.append(f"| `{code}` | {', '.join(f'`{k}`' for k in sorted(keys)) or '—'} |")
    lines += [
        "",
        "## Códigos por clase",
        "",
        "Los `raise` sin `code` llevan el de su clase (`default_code`: el nombre en mayúsculas con guiones bajos) y",
        "`params` vacío. `category` (7.1.0) agrupa las clases en familias estables: `driver`, `timeout`, `config`,",
        "`connection` y `other`; una subclase hereda la de su clase base.",
        "",
        "| `code` | Excepción | `category` | Descripción |",
        "|---|---|---|---|",
    ]
    for code, name, category, doc in class_codes():
        lines.append(f"| `{code}` | `{name}` | `{category}` | {doc.replace('|', '\\|')} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="falla si la página no está al día")
    args = parser.parse_args()
    content = render()
    if args.check:
        current = PAGE.read_text(encoding="utf-8") if PAGE.exists() else ""
        if current.replace("\r\n", "\n") != content:
            print(f"{PAGE.relative_to(ROOT)} no está al día: python scripts/gen_error_codes.py", file=sys.stderr)
            return 1
        return 0
    PAGE.write_text(content, encoding="utf-8")
    print(f"escrito {PAGE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
