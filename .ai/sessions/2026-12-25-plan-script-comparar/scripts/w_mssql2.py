"""Casos límite de SQL Server: schemas con otro nombre, nombres de tres partes y cambio de clase de una función."""

from __future__ import annotations

from common import A, case, open_bench

b = open_bench("sqlserver")
fn = "CREATE FUNCTION {s}.fn_iva(@a INT) RETURNS INT AS BEGIN RETURN @a * 2 END"
tab = "CREATE TABLE {s}.pedidos (id INT NOT NULL PRIMARY KEY, total INT)"
try:
    case(b, "CMP-03 schema ventas en el origen y dbo en el destino",
         ["CREATE SCHEMA ventas", fn.format(s="ventas"), tab.format(s="ventas"),
          "CREATE VIEW ventas.v AS SELECT ventas.fn_iva(total) AS t FROM ventas.pedidos",
          "CREATE TABLE ventas.n (id INT, g AS (ventas.fn_iva(id)))"],
         [fn.format(s="dbo"), tab.format(s="dbo"), "CREATE VIEW dbo.v AS SELECT id FROM dbo.pedidos"],
         schemas=("ventas", "dbo"))
    case(b, "CMP-03 mismas definiciones en ventas y dbo",
         ["CREATE SCHEMA ventas", fn.format(s="ventas"), "CREATE TABLE ventas.n (id INT, g AS (ventas.fn_iva(id)))",
          "CREATE VIEW ventas.v AS SELECT ventas.fn_iva(id) AS t FROM ventas.n"],
         [fn.format(s="dbo"), "CREATE TABLE n (id INT, g AS (dbo.fn_iva(id)))", "CREATE VIEW v AS SELECT dbo.fn_iva(id) AS t FROM n"],
         schemas=("ventas", "dbo"), routines=True)
    ref = f"SELECT x.id FROM {A}.dbo.pedidos x"
    case(b, "CMP-01 nombre de tres partes (otra base)",
         [tab.format(s="dbo"), f"CREATE VIEW v AS {ref}"], [tab.format(s="dbo"), "CREATE VIEW v AS SELECT 1 AS id"])
    case(b, "D: función escalar que pasa a devolver una tabla",
         ["CREATE FUNCTION dbo.f(@a INT) RETURNS TABLE AS RETURN (SELECT @a AS a)"],
         ["CREATE FUNCTION dbo.f(@a INT) RETURNS INT AS BEGIN RETURN @a END"], routines=True)
    multi = "CREATE FUNCTION dbo.f(@a INT) RETURNS @r TABLE (a INT) AS BEGIN INSERT @r VALUES (@a); RETURN END"
    case(b, "D: función de tabla en línea que pasa a varias sentencias", [multi],
         ["CREATE FUNCTION dbo.f(@a INT) RETURNS TABLE AS RETURN (SELECT @a AS a)"], routines=True)
    case(b, "D: vista de la que depende otra con SCHEMABINDING",
         [tab.format(s="dbo"), "CREATE VIEW dbo.v1 WITH SCHEMABINDING AS SELECT id, total FROM dbo.pedidos",
          "CREATE FUNCTION dbo.f() RETURNS INT WITH SCHEMABINDING AS BEGIN RETURN (SELECT COUNT(*) FROM dbo.v1) END"],
         [tab.format(s="dbo"), "CREATE VIEW dbo.v1 WITH SCHEMABINDING AS SELECT id FROM dbo.pedidos",
          "CREATE FUNCTION dbo.f() RETURNS INT WITH SCHEMABINDING AS BEGIN RETURN (SELECT COUNT(*) FROM dbo.v1) END"])
finally:
    b.drop()
