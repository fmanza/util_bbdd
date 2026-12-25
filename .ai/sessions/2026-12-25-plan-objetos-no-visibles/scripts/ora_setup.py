import os, oracledb
P, R = os.environ["RV_PWD"], os.environ["RV_RO"]
con = lambda u, p: oracledb.connect(user=u, password=p, dsn="127.0.0.1:58521/FREEPDB1")
s = con("system", P); k = s.cursor()
k.execute("GRANT CREATE SESSION, CREATE TABLE, CREATE VIEW, CREATE PROCEDURE, CREATE TRIGGER, CREATE SEQUENCE, CREATE TYPE, CREATE SYNONYM, UNLIMITED TABLESPACE TO app")
o = con("app", P); j = o.cursor()
for q in ["CREATE TABLE t (id INT PRIMARY KEY, n INT DEFAULT 5)", "CREATE TABLE t2 (id INT PRIMARY KEY, t_id INT CONSTRAINT fk1 REFERENCES t(id))",
  "CREATE VIEW v AS SELECT id FROM t", "CREATE PROCEDURE p1 AS BEGIN NULL; END;", "CREATE PROCEDURE p2 AS BEGIN NULL; END;",
  "CREATE FUNCTION fs(a INT) RETURN INT AS BEGIN RETURN a; END;", "CREATE TRIGGER tr BEFORE INSERT ON t FOR EACH ROW BEGIN :NEW.n := 1; END;",
  "CREATE TRIGGER tr2 BEFORE INSERT ON t2 FOR EACH ROW BEGIN NULL; END;",
  "CREATE SEQUENCE sq", "CREATE TYPE ty AS OBJECT (a INT)", "CREATE PACKAGE pk AS PROCEDURE x; END;"]:
    try: j.execute(q)
    except oracledb.DatabaseError as e: print("!", q[:40], str(e)[:80])
G = {"l_t2": ["SELECT ON app.t2"], "l_t2_x": ["SELECT ON app.t2", "EXECUTE ON app.p1"], "l_sel": ["SELECT ANY TABLE"], "l_all": ["SELECT ON app.t", "SELECT ON app.t2", "SELECT ON app.v"],
     "l_xany": ["SELECT ANY TABLE", "EXECUTE ANY PROCEDURE"], "l_dbg": ["SELECT ANY TABLE", "DEBUG ANY PROCEDURE"], "l_dic": ["SELECT ANY DICTIONARY"], "l_cat": ["SELECT_CATALOG_ROLE"],
     "l_cre": ["CREATE ANY PROCEDURE"], "l_trg": ["CREATE ANY TRIGGER"], "l_sch": ["SELECT ANY TABLE ON SCHEMA app", "EXECUTE ANY PROCEDURE ON SCHEMA app"]}
for u, gr in G.items():
    try: k.execute(f'CREATE USER {u} IDENTIFIED BY "{R}"')
    except oracledb.DatabaseError: pass
    k.execute(f"GRANT CREATE SESSION TO {u}")
    for g in gr: k.execute(f"GRANT {g} TO {u}")
Q = {"rutinas": "SELECT object_name FROM all_objects WHERE owner='APP' AND object_type IN ('PROCEDURE','FUNCTION','PACKAGE') ORDER BY 1",
 "con código": "SELECT DISTINCT name FROM all_source WHERE owner='APP' AND type IN ('PROCEDURE','FUNCTION') ORDER BY 1",
 "tablas": "SELECT object_name FROM all_objects WHERE owner='APP' AND object_type IN ('TABLE','VIEW') ORDER BY 1",
 "triggers": "SELECT trigger_name FROM all_triggers WHERE table_owner='APP' ORDER BY 1",
 "sec/tipos": "SELECT object_name FROM all_objects WHERE owner='APP' AND object_type IN ('SEQUENCE','TYPE') ORDER BY 1",
 "fk (R)": "SELECT c.constraint_name || '>' || NVL((SELECT r.table_name FROM all_constraints r WHERE r.owner=c.r_owner AND r.constraint_name=c.r_constraint_name),'¿?') FROM all_constraints c WHERE c.owner='APP' AND c.constraint_type='R'",
 "session_privs": "SELECT privilege FROM session_privs WHERE privilege NOT LIKE 'CREATE SESSION' ORDER BY 1"}
for u in ["app", *G]:
    c = con(u, P if u == "app" else R); z = c.cursor(); print("==", u)
    for n, q in Q.items():
        if u == "app" and n == "session_privs": continue
        try: z.execute(q); print(f"  {n:13}", " ".join(str(r[0]).replace(" ", "_") for r in z.fetchall()) or "—")
        except oracledb.DatabaseError as e: print(f"  {n:13} ERROR", str(e)[:100])
