"""PostgreSQL: funciones nuevas con sobrecargas que se llaman entre sí, usadas por un CHECK y por una vista."""

from __future__ import annotations

from common import case, open_bench

b = open_bench("postgresql")
t = "CREATE TABLE t (id INT PRIMARY KEY, CONSTRAINT ck CHECK ({c}))"
fn = "CREATE FUNCTION {f} RETURNS int LANGUAGE sql IMMUTABLE AS $$ {q} $$"
textual = fn.format(f="f(x text)", q="SELECT length($1)")
entera = fn.format(f="f(x integer)", q="SELECT f($1::text)")
view = "CREATE VIEW v AS SELECT id AS \"a\", {e} AS \"(total)\" FROM t"
try:
    case(b, "una sobrecarga llama a otra, desde un CHECK", [textual, entera, t.format(c="f(id) > 0")], [t.format(c="id > 0")], routines=True)
    case(b, "a través de otra función", [textual, fn.format(f="g()", q="SELECT f('a')"), fn.format(f="f(x integer)", q="SELECT g() + $1"),
         t.format(c="f(id) > 0")], [t.format(c="id > 0")], routines=True)
    case(b, "vista con un alias entre comillas que empieza por paréntesis", [textual, entera, t.format(c="id > 0"), view.format(e="f(id)")],
         [t.format(c="id > 0"), view.format(e="id")], routines=True)
    case(b, "llamada dentro de ARRAY", [textual, entera, t.format(c="id = ANY (ARRAY[f(id), f('a')])")], [t.format(c="id > 0")], routines=True)
finally:
    b.drop()
