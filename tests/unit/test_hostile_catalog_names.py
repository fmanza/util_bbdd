"""10.2.0 (DC-3, DC-4, DC-16, COR-19, CMP-10, CMP-13): un nombre del catálogo no puede salirse de su sitio.

Quien puede crear una tabla en la base documentada o comparada elige esos textos.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess

from pathlib import Path

import pandas as pd
import pytest

from util_bbdd import DatabaseDocumentation, SyncDatabaseManager
from util_bbdd._core.export_safety import safe_frame
from util_bbdd.analysis.graphviz_ext import graph_node_id
from util_bbdd.comparar.models import (
    ColumnDiff,
    CommentDiff,
    ConstraintDiff,
    ForeignKeyDiff,
    IndexDiff,
    RoutineDiff,
    SchemaDiff,
    TableDiff,
    ViewDiff,
)
from util_bbdd.comparar.reporters.markdown_reporter import MarkdownDiffReporter
from util_bbdd.comparar.reporters.sql_reporter import SqlDiffReporter
from util_bbdd.doc.infrastructure.renderers.markdown._text import md_text

SRC = Path(__file__).resolve().parents[2] / "src" / "util_bbdd"
BREAKS = ["\n", "\r", "\r\n", "\u2028", "\x85"]


def _code_only(script: str) -> str:
    """El SQL de ``script`` sin comentarios ``--``, literales ni identificadores entre comillas."""
    token = re.compile(r"--[^\r\n\u2028\x85]*|'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|`(?:[^`]|``)*`|\[(?:[^\]]|\]\])*\]")
    return token.sub(" ", script)


def _hostile_diff(brk: str) -> SchemaDiff:
    name = f"x{brk}DROP TABLE victima;"
    tables = tuple(
        TableDiff(
            f"{status}{name}",
            status,
            column_diffs=(
                ColumnDiff(name, "existence", "", name),
                ColumnDiff(f"c{name}", "type", "BIGINT", "INT"),
                ColumnDiff(f"d{name}", "primary_key", "True", "False"),
                ColumnDiff(f"e{name}", "generated", "(a) STORED", name),
                ColumnDiff(f"f{name}", "nullable", "NO", "YES"),
            )
            if status == "modified"
            else (),
            index_diffs=(IndexDiff(name, name, "added", source_engine_specific=True, source_definition=name),),
            fk_diffs=(
                ForeignKeyDiff(name, name, "added", "a", "", name, "", "b"),
                ForeignKeyDiff(f"r{name}", name, "removed", "", "a", "", name, "", "b"),
            ),
            constraint_diffs=(
                ConstraintDiff(name, name, "CHECK", "added", name),
                ConstraintDiff(name, name, "PRIMARY KEY", "modified", name, name),
            ),
            comment_diffs=(CommentDiff(name, None, name, ""), CommentDiff(name, name, name, "")),
        )
        for status in ("added", "removed", "modified")
    )
    return SchemaDiff(
        name,
        name,
        tables,
        (ViewDiff(name, "added"), ViewDiff(name, "modified"), ViewDiff(name, "removed")),
        (RoutineDiff(name, "PROCEDURE", "added"), RoutineDiff(name, "FUNCTION", "modified")),
    )


@pytest.mark.parametrize("dialect", ["generic", "mariadb", "mysql", "oracle", "postgresql", "sqlite", "sqlserver"])
@pytest.mark.parametrize("brk", BREAKS)
def test_sql_script_comments_do_not_become_statements(tmp_path: Path, dialect: str, brk: str) -> None:
    """CMP-10."""
    path = SqlDiffReporter(dialect=dialect).render(_hostile_diff(brk), tmp_path / "s.sql")
    script = path.read_bytes().decode("utf-8")
    assert "victima" in script
    assert "victima" not in _code_only(script)


def test_markdown_definition_cannot_close_its_block(tmp_path: Path) -> None:
    """CMP-13."""
    body = "SELECT 1\n```\n<img src=x onerror=alert(1)>\n````\nfin"
    diff = SchemaDiff(
        "a",
        "b",
        view_diffs=(ViewDiff("v", "modified", body, "SELECT 2"),),
        routine_diffs=(RoutineDiff("r", "FUNCTION", "modified", body, "x"),),
    )
    text = MarkdownDiffReporter().render(diff, tmp_path / "d.md").read_text(encoding="utf-8")
    fence, outside = "", []
    for line in text.splitlines():
        run = re.match(r"`{3,}", line)
        if not fence and run:
            fence = run[0]
        elif fence and line.strip() == fence:
            fence = ""
        elif not fence:
            outside.append(line)
    assert not fence
    assert "onerror" in text
    assert not any("onerror" in line for line in outside)


@pytest.mark.parametrize("text", ["x{: onclick=alert(1) }", "{#id}", "a{b}c"])
def test_markdown_text_has_no_attribute_lists(text: str) -> None:
    """DC-4."""
    assert "{" not in md_text(text) and "}" not in md_text(text)


def test_markdown_attribute_list_is_not_applied() -> None:
    markdown = pytest.importorskip("markdown")
    html = markdown.markdown(f"# {md_text('t{: onclick=alert(1) }')}\n", extensions=["attr_list", "tables"])
    assert html.startswith("<h1>t&#123;: onclick=alert(1) &#125;")


def test_excel_frame_headers_are_cleaned() -> None:
    """COR-19: openpyxl rechaza los caracteres de control también en la cabecera."""
    frame = safe_frame(pd.DataFrame({"a\x01": ["x\x02"], "n": [1]}))
    assert list(frame.columns) == ["a", "n"]
    assert frame["a"].tolist() == ["x"]


@pytest.mark.skipif(shutil.which("node") is None, reason="sin Node.js")
def test_html_table_export_does_not_write_formulas() -> None:
    """DC-16: función real de la plantilla, ejecutada con Node.js."""
    template = (SRC / "doc" / "templates" / "pages" / "collection.html.j2").read_text(encoding="utf-8")
    function = re.search(r"    function delimitedCell\(value\) \{.*?\n    \}\n", template, re.DOTALL)
    assert function is not None
    values = ["=1+1", "+cmd", "-cmd", "@SUM(1)", "-5", "+3,14", "-1.234,5", "clientes", 'a"b', "", "-", "-1+1"]
    code = f"{function[0]}\nconsole.log(JSON.stringify({json.dumps(values)}.map(delimitedCell)))"
    output = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True, timeout=60).stdout
    expected = ["'=1+1", "'+cmd", "'-cmd", "'@SUM(1)", "-5", "+3,14", "-1.234,5", "clientes", 'a""b', "", "'-", "'-1+1"]
    assert json.loads(output) == [f'"{value}"' for value in expected]


def test_graph_node_id_keeps_normal_names() -> None:
    assert graph_node_id("ventas.Líneas pedido") == "ventas.Líneas pedido"
    assert graph_node_id("a:b") == "a%3Ab"


@pytest.mark.skipif(shutil.which("dot") is None, reason="sin Graphviz")
@pytest.mark.parametrize("show_columns", [True, False])
def test_diagram_names_cannot_add_nodes_or_links(tmp_path: Path, show_columns: bool) -> None:
    """DC-3: un salto de línea salía del comentario del DOT, ``a:b`` creaba otro nodo y ``<…>`` era HTML."""
    graphviz = pytest.importorskip("graphviz")
    if not show_columns:  # se dibuja con ``circo``, que no traen todos los Graphviz (el del CI de Linux, no)
        try:
            graphviz.Digraph(engine="circo").pipe(format="svg")
        except graphviz.CalledProcessError:
            pytest.skip("Graphviz sin circo")
    broken = 'x\n"malo" [URL="javascript:alert(1)"]\n//'
    markup = '<<TABLE HREF="javascript:alert(2)"><TR><TD>t</TD></TR></TABLE>>'
    names = [broken, markup, "puerto:n", "barra\\N"]
    quoted = ['"' + name.replace('"', '""') + '"' for name in names]
    database = tmp_path / "h.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE raiz (id INTEGER PRIMARY KEY)")
        for name in quoted:
            connection.execute(f"CREATE TABLE {name} (id INTEGER PRIMARY KEY, r INTEGER REFERENCES raiz (id))")
    connection.close()
    config = {
        "tablas": {"imprimir_tablas": True, "diagramas_relacionales": True},
        "grafo": {"enabled": True, "max_depth": 1, "show_columns": show_columns},
    }
    out = tmp_path / "salida"
    with SyncDatabaseManager("sqlite", {"database": str(database)}, use_pool=False) as manager:
        DatabaseDocumentation(manager, out, Path("demo"), imprimir=config, formatos=["html"]).generate()

    drawings = list(out.rglob("*.svg"))
    assert drawings
    nodes: set[str] = set()
    for path in drawings:
        svg = path.read_text(encoding="utf-8")
        assert not re.search(r'href="\s*javascript', svg)
        nodes |= set(re.findall(r'class="node">\s*(?:<[^>]*>\s*)?<title>(.*?)</title>', svg, re.DOTALL))
    assert "malo" not in nodes and "puerto" not in nodes
    assert "puerto%3An" in nodes
    linked = [p for p in drawings if re.search(r"<a [^>]*>\s*<title>puerto%3An</title>", p.read_text(encoding="utf-8"))]
    assert linked
