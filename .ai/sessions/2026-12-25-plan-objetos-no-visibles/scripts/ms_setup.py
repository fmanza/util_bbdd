"""Crea la base de prueba y los usuarios de SQL Server, y dice qué ve cada uno."""
import os, pymssql
P, R = os.environ["RV_PWD"], os.environ["RV_RO"]
def con(user="sa", pwd=P, db="master"):
    return pymssql.connect("127.0.0.1", user, pwd, db, port="58433", autocommit=True, login_timeout=10)
c = con(); k = c.cursor()
k.execute("IF DB_ID('nv') IS NOT NULL BEGIN ALTER DATABASE nv SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE nv END")
k.execute("CREATE DATABASE nv"); c.close()
c = con(db="nv"); k = c.cursor()
for s in ["app", "otro"]:
    k.execute(f"CREATE SCHEMA {s}")
    for q in [
        f"CREATE TABLE {s}.t (id INT PRIMARY KEY, n INT NOT NULL CONSTRAINT df_{s} DEFAULT 5, d AS (n*2), e AS (n*3) PERSISTED NOT NULL, x INT NOT NULL)",
        f"CREATE TABLE {s}.t2 (id INT PRIMARY KEY, t_id INT CONSTRAINT fk_{s} REFERENCES {s}.t(id))",
        f"CREATE VIEW {s}.v AS SELECT id FROM {s}.t",
        f"CREATE PROCEDURE {s}.p1 AS SELECT 1", f"CREATE PROCEDURE {s}.p2 AS SELECT 2",
        f"CREATE FUNCTION {s}.fs(@a INT) RETURNS INT AS BEGIN RETURN @a END",
        f"CREATE FUNCTION {s}.ft(@a INT) RETURNS TABLE AS RETURN SELECT @a AS a",
        f"CREATE FUNCTION {s}.fm(@a INT) RETURNS @r TABLE (a INT) AS BEGIN RETURN END",
        f"CREATE TRIGGER {s}.tr ON {s}.t AFTER INSERT AS SELECT 1",
        f"CREATE TRIGGER {s}.trv ON {s}.v INSTEAD OF INSERT AS SELECT 1",
        f"CREATE SEQUENCE {s}.sq AS INT START WITH 1", f"CREATE SYNONYM {s}.sy FOR {s}.t",
        f"CREATE TYPE {s}.ty FROM INT"]:
        k.execute(q)
G = {
    "dbo_ow": ["ALTER ROLE db_owner ADD MEMBER {u}"],
    "reader": ["ALTER ROLE db_datareader ADD MEMBER {u}"],
    "rd_exec": ["ALTER ROLE db_datareader ADD MEMBER {u}", "GRANT EXECUTE ON SCHEMA::app TO {u}"],
    "rd_exec1": ["ALTER ROLE db_datareader ADD MEMBER {u}", "GRANT EXECUTE ON app.p1 TO {u}"],
    "rd_vdsch": ["ALTER ROLE db_datareader ADD MEMBER {u}", "GRANT VIEW DEFINITION ON SCHEMA::app TO {u}"],
    "rd_vddb": ["ALTER ROLE db_datareader ADD MEMBER {u}", "GRANT VIEW DEFINITION TO {u}"],
    "rd_vd_deny": ["ALTER ROLE db_datareader ADD MEMBER {u}", "GRANT VIEW DEFINITION ON SCHEMA::app TO {u}", "DENY VIEW DEFINITION ON app.p2 TO {u}"],
    "rd_alter": ["ALTER ROLE db_datareader ADD MEMBER {u}", "GRANT ALTER ON SCHEMA::app TO {u}"],
    "rd_refs": ["ALTER ROLE db_datareader ADD MEMBER {u}", "GRANT REFERENCES ON SCHEMA::app TO {u}"],
    "rd_ddl": ["ALTER ROLE db_datareader ADD MEMBER {u}", "ALTER ROLE db_ddladmin ADD MEMBER {u}"],
    "one_tab": ["GRANT SELECT ON app.t TO {u}"],
    "rd_deny": ["ALTER ROLE db_datareader ADD MEMBER {u}", "DENY SELECT ON app.t2 TO {u}"],
}
for u, gr in G.items():
    k.execute(f"IF SUSER_ID('{u}') IS NULL CREATE LOGIN {u} WITH PASSWORD='{R}', CHECK_POLICY=OFF ELSE ALTER LOGIN {u} WITH PASSWORD='{R}'")
    k.execute(f"CREATE USER {u} FOR LOGIN {u}")
    for g in gr: k.execute(g.format(u=u))
c.close()
Q = {
 "rutinas": "SELECT CONCAT(name COLLATE DATABASE_DEFAULT, '/', RTRIM(type) COLLATE DATABASE_DEFAULT) FROM sys.objects WHERE schema_id=SCHEMA_ID('app') AND type IN ('P','FN','IF','TF') ORDER BY name",
 "tablas": "SELECT name FROM sys.objects WHERE schema_id=SCHEMA_ID('app') AND type IN ('U','V') ORDER BY name",
 "triggers": "SELECT name FROM sys.triggers WHERE OBJECT_SCHEMA_NAME(parent_id)='app' ORDER BY name",
 "fk": "SELECT name FROM sys.foreign_keys WHERE schema_id=SCHEMA_ID('app')",
 "seq/sin/tipo": "SELECT name COLLATE DATABASE_DEFAULT FROM sys.sequences WHERE schema_id=SCHEMA_ID('app') UNION ALL SELECT name COLLATE DATABASE_DEFAULT FROM sys.synonyms WHERE schema_id=SCHEMA_ID('app') UNION ALL SELECT name COLLATE DATABASE_DEFAULT FROM sys.types WHERE schema_id=SCHEMA_ID('app')",
}
PERMS = ["VIEW DEFINITION", "EXECUTE", "ALTER", "SELECT", "REFERENCES", "CONTROL"]
for u in G:
    c = con(u, R, "nv"); k = c.cursor(); print("==", u)
    for n, q in Q.items():
        k.execute(q); print(f"  {n:13}", " ".join(str(r[0]) for r in k.fetchall()) or "—")
    k.execute("SELECT " + ",".join(f"HAS_PERMS_BY_NAME('app','SCHEMA','{p}')" for p in PERMS)); r = k.fetchone()
    print("  schema app   ", {p: v for p, v in zip(PERMS, r)})
    k.execute("SELECT HAS_PERMS_BY_NAME('app.p2','OBJECT','VIEW DEFINITION'), HAS_PERMS_BY_NAME('app.noexiste','OBJECT','VIEW DEFINITION'), OBJECT_ID('app.p2'), (SELECT COUNT(*) FROM sys.trigger_events)")
    print("  p2/no existe ", k.fetchone())
    c.close()
