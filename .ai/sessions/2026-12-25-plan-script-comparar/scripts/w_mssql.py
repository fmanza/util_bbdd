"""CMP-01, CMP-02, CMP-03 y CMP-05 en SQL Server."""

from __future__ import annotations

from common import A, B, case, open_bench, rt

b = open_bench("sqlserver")
P = ["CREATE TABLE pedidos (id INT NOT NULL PRIMARY KEY, total DECIMAL(10,2))"]
F = ["CREATE FUNCTION dbo.fn_iva(@a DECIMAL(10,2)) RETURNS DECIMAL(10,2) AS BEGIN RETURN @a * 1.21 END"]


def views(bench: rt.Bench) -> object:
    return sorted(rt.inspect(bench.sides[B]).get_view_names())


try:
    # CMP-01
    case(b, "CMP-01 DEFAULT con el nombre del schema (dbo.x)",
         ["CREATE TABLE t (id INT, h VARCHAR(40) CONSTRAINT df1 DEFAULT 'dbo.example.com', c INT CONSTRAINT ck_h CHECK (c > 0), e VARCHAR(40), CONSTRAINT ck_e CHECK (e <> 'dbo.a'))"],
         ["CREATE TABLE t (id INT, h VARCHAR(40) CONSTRAINT df1 DEFAULT 'example.com', c INT CONSTRAINT ck_h CHECK (c > 0), e VARCHAR(40), CONSTRAINT ck_e CHECK (e <> 'a'))"])
    case(b, "CMP-01 tabla nueva",
         ["CREATE TABLE t (id INT, h VARCHAR(40) DEFAULT 'dbo.example.com')"], [])
    # CMP-02
    head = "-- Autor: yo\n/* historial */\n"
    case(b, "CMP-02 vista modificada con comentario previo",
         [*P, head + "CREATE VIEW v_com AS SELECT id FROM pedidos"],
         [*P, "CREATE VIEW v_com AS SELECT id, total FROM pedidos"], after=views)
    case(b, "CMP-02 vista nueva con comentario previo", [*P, head + "CREATE VIEW v_com AS SELECT id FROM pedidos"], P, after=views)
    case(b, "CMP-02 comentario dentro de la cabecera",
         [*P, "CREATE VIEW /* c (x) */ dbo.v_com -- nota\n AS SELECT id FROM pedidos"],
         [*P, "CREATE VIEW v_com AS SELECT id, total FROM pedidos"], after=views)
    case(b, "CMP-02 WITH SCHEMABINDING y comentario",
         [*P, head + "CREATE VIEW dbo.v_com WITH SCHEMABINDING AS SELECT id FROM dbo.pedidos"],
         [*P, "CREATE VIEW dbo.v_com AS SELECT id, total FROM pedidos"], after=views)
    case(b, "CMP-02 rutina con comentario previo",
         [head + "CREATE PROCEDURE p_x AS SELECT 1 AS a"], ["CREATE PROCEDURE p_x AS SELECT 2 AS a"], routines=True)
    # CMP-03
    case(b, "CMP-03 vista que llama a una función", [*P, *F, "CREATE VIEW v_iva AS SELECT dbo.fn_iva(total) AS t FROM dbo.pedidos"],
         [*P, *F, "CREATE VIEW v_iva AS SELECT id FROM dbo.pedidos"], after=views)
    case(b, "CMP-03 SCHEMABINDING", [*P, "CREATE VIEW dbo.v_sb WITH SCHEMABINDING AS SELECT id FROM dbo.pedidos"],
         [*P, "CREATE VIEW dbo.v_sb AS SELECT id, total FROM dbo.pedidos"], after=views)
    case(b, "CMP-03 función que llama a otra",
         [*F, "CREATE FUNCTION dbo.fn_mas(@a DECIMAL(10,2)) RETURNS DECIMAL(10,2) AS BEGIN RETURN dbo.fn_iva(@a) + 1 END"],
         [*F, "CREATE FUNCTION dbo.fn_mas(@a DECIMAL(10,2)) RETURNS DECIMAL(10,2) AS BEGIN RETURN 0 END"], routines=True)
    case(b, "CMP-03 calculada, DEFAULT y CHECK con función en tabla nueva",
         [*F, "CREATE TABLE n (id INT, total DECIMAL(10,2) DEFAULT dbo.fn_iva(1), iva AS (dbo.fn_iva(total)), CONSTRAINT ck_n CHECK (dbo.fn_iva(total) > 0))"], F)
    case(b, "CMP-03 calculada, DEFAULT y CHECK con función en tabla modificada",
         [*F, "CREATE TABLE n (id INT, total DECIMAL(10,2) CONSTRAINT dfn DEFAULT dbo.fn_iva(1), iva AS (dbo.fn_iva(total)), CONSTRAINT ck_n CHECK (dbo.fn_iva(total) > 0))"],
         [*F, "CREATE TABLE n (id INT, total DECIMAL(10,2) CONSTRAINT dfn DEFAULT 1, iva AS (total), CONSTRAINT ck_n CHECK (total > 0))"])
    # CMP-05
    base = ["CREATE SCHEMA archivo", "CREATE SCHEMA ventas", "CREATE TABLE archivo.clientes (id INT PRIMARY KEY)", "CREATE TABLE ventas.clientes (id INT PRIMARY KEY)",
            "CREATE TABLE clientes (id INT PRIMARY KEY)"]
    fk = "CREATE TABLE p (id INT PRIMARY KEY, c INT, CONSTRAINT fk_c FOREIGN KEY (c) REFERENCES {x} (id))"

    def fks(bench: rt.Bench) -> object:
        return [(f["referred_schema"], f["referred_table"]) for f in rt.inspect(bench.sides[B]).get_foreign_keys("p")]

    for s, t in (("archivo.clientes", "clientes"), ("archivo.clientes", "ventas.clientes"), ("dbo.clientes", "archivo.clientes")):
        case(b, f"CMP-05 {s} frente a {t}", [*base, fk.format(x=s)], [*base, fk.format(x=t)], after=fks)
    case(b, "CMP-05 tabla nueva", [*base, fk.format(x="archivo.clientes")], base, after=fks)
finally:
    b.drop()
