"""Patrones de ``LIKE``: el escape por defecto y los corchetes cambian de un motor a otro (2026-12-26).

En PostgreSQL, MySQL y MariaDB, ``\\`` anula un comodín sin decirlo; en SQL Server y Oracle hace falta ``ESCAPE``. Solo SQL
Server tiene corchetes: ``[0-9]``.
"""

from __future__ import annotations

import re

from typing import Any

from sqlglot import exp

from ._nodes import NotTranslatable, unparen

_BACKSLASH = ("postgresql", "mysql", "mariadb")


def like_patterns(tree: Any, source: str, target: str) -> None:
    """Reescribe cada patrón escrito en la vista que el destino leería de otra forma.

    Raises:
        NotTranslatable: Si el patrón tiene un conjunto (``[0-9]``), que solo existe en SQL Server, o si se forma al consultar
            la vista con algún trozo que habría que cambiar.
    """
    for node in reversed(list(tree.find_all(exp.Like, exp.ILike))):
        clause = node.parent if isinstance(node.parent, exp.Escape) else None
        pattern = unparen(node.expression)
        explicit = unparen(clause.expression) if clause is not None else None
        escape = explicit.name if explicit is not None else ("\\" if source in _BACKSLASH else None)
        texts = [item.name for item in pattern.find_all(exp.Literal, exp.National) if not _is_number(item)]
        # Oracle no admite el escape delante de otro carácter (ORA-01424)
        useless = target == "oracle" and bool(escape) and any(_useless_escape(text, str(escape)) for text in texts)
        if not useless and not any(_differs(text, source, target, clause is not None) for text in texts):
            continue
        if not isinstance(pattern, (exp.Literal, exp.National)):
            raise NotTranslatable("un patrón de LIKE que no significa lo mismo")
        text, escaped = _rewrite(_parts(pattern.name, escape, source), target)
        like = node.copy()
        like.expression.replace(type(pattern)(this=text, **({"is_string": True} if pattern.is_string else {})))
        result: exp.Expr = like
        if escaped and target not in _BACKSLASH:
            result = exp.Escape(this=like, expression=exp.Literal.string("\\"))
        (clause if clause is not None else node).replace(result)


def _is_number(node: Any) -> bool:
    return isinstance(node, exp.Literal) and not node.is_string


def _differs(text: str, source: str, target: str, explicit: bool) -> bool:
    if "[" in text and (source == "sqlserver") != (target == "sqlserver"):
        return True
    return "\\" in text and not explicit and (source in _BACKSLASH) != (target in _BACKSLASH)


def _useless_escape(text: str, escape: str) -> bool:
    """``escape`` va delante de un carácter que no lo necesita."""
    mark = re.escape(escape)
    return escape in re.sub(f"{mark}(?:[%_]|{mark})", "", text)


def _parts(text: str, escape: str | None, source: str) -> list[tuple[str, bool]]:
    """Caracteres de ``text`` y, de cada uno, si es un comodín."""
    parts: list[tuple[str, bool]] = []
    index = 0
    while index < len(text):
        char = text[index]
        if escape and char == escape and index + 1 < len(text):
            parts.append((text[index + 1], False))
            index += 2
        elif char == "[" and source == "sqlserver":
            end = text.find("]", index + 1)
            if end != index + 2:  # ``[_]`` es un guion bajo; ``[0-9]``, un conjunto
                raise NotTranslatable("un patrón de LIKE que no significa lo mismo")
            parts.append((text[index + 1], False))
            index += 3
        else:
            parts.append((char, char in "%_"))
            index += 1
    return parts


def _rewrite(parts: list[tuple[str, bool]], target: str) -> tuple[str, bool]:
    special = "%_\\[" if target == "sqlserver" else "%_\\"
    # Sin ningún escape, la barra es un carácter más en SQL Server y Oracle.
    escaped = target in _BACKSLASH or any(not wildcard and char in special and char != "\\" for char, wildcard in parts)
    text = "".join(f"\\{char}" if escaped and not wildcard and char in special else char for char, wildcard in parts)
    return text, escaped


__all__: list[str] = ["like_patterns"]
