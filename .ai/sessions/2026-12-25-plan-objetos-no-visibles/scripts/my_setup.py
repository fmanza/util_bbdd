"""MariaDB/MySQL: qué ve cada usuario y qué privilegios puede leer de sí mismo."""
import os, sys, pymysql
P, R = os.environ["RV_PWD"], os.environ["RV_RO"]
eng, port = sys.argv[1], int(sys.argv[2])
con = lambda u, p: pymysql.connect(host="127.0.0.1", port=port, user=u, password=p, autocommit=True)
c = con("root", P); k = c.cursor()
k.execute("DROP DATABASE IF EXISTS app"); k.execute("CREATE DATABASE app")
if eng == "mysql": k.execute("SET GLOBAL log_bin_trust_function_creators=1")
for q in ["CREATE TABLE app.t (id INT PRIMARY KEY, n INT)", "CREATE TABLE app.t2 (id INT PRIMARY KEY, t_id INT, CONSTRAINT fk1 FOREIGN KEY (t_id) REFERENCES app.t(id))",
          "CREATE VIEW app.v AS SELECT id FROM app.t", "CREATE PROCEDURE app.p1() SELECT 1", "CREATE PROCEDURE app.p2() SELECT 2",
          "CREATE FUNCTION app.fs(a INT) RETURNS INT DETERMINISTIC RETURN a", "CREATE TRIGGER app.tr BEFORE INSERT ON app.t FOR EACH ROW SET NEW.n=1",
          "CREATE EVENT app.ev ON SCHEDULE EVERY 1 DAY DO SELECT 1"]: k.execute(q)
G = {"u_sel": ["GRANT SELECT ON app.* TO {u}"], "u_selg": ["GRANT SELECT ON *.* TO {u}"], "u_exec": ["GRANT SELECT, EXECUTE ON app.* TO {u}"],
     "u_exec1": ["GRANT SELECT ON app.* TO {u}", "GRANT EXECUTE ON PROCEDURE app.p1 TO {u}"],
     "u_trg": ["GRANT SELECT, TRIGGER, EVENT ON app.* TO {u}"], "u_altr": ["GRANT SELECT, ALTER ROUTINE ON app.* TO {u}"],
     "u_crer": ["GRANT SELECT, CREATE ROUTINE ON app.* TO {u}"],
     "u_show": ["GRANT SELECT ON app.* TO {u}", "GRANT SHOW CREATE ROUTINE ON app.* TO {u}" if eng == "mariadb" else "GRANT SHOW_ROUTINE ON *.* TO {u}"],
     "u_all": ["GRANT ALL ON app.* TO {u}"], "u_tab": ["GRANT SELECT ON app.t2 TO {u}"],
     "u_rol": ["GRANT r_exec TO {u}"]}
k.execute("DROP ROLE IF EXISTS r_exec"); k.execute("CREATE ROLE r_exec"); k.execute("GRANT SELECT, EXECUTE, TRIGGER ON app.* TO r_exec")
if eng == "mysql": k.execute("SET GLOBAL activate_all_roles_on_login=ON")
for u, g in G.items():
    k.execute(f"DROP USER IF EXISTS {u}"); k.execute(f"CREATE USER {u} IDENTIFIED BY '{R}'")
    for q in g: k.execute(q.format(u=u))
if eng == "mariadb": k.execute("SET DEFAULT ROLE r_exec FOR u_rol")
c.close()
Q = {"rutinas": "SELECT CONCAT(ROUTINE_NAME, IF(ROUTINE_DEFINITION IS NULL,'(sin def)','')) FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA='app'",
     "triggers": "SELECT TRIGGER_NAME FROM information_schema.TRIGGERS WHERE EVENT_OBJECT_SCHEMA='app'",
     "eventos": "SELECT EVENT_NAME FROM information_schema.EVENTS WHERE EVENT_SCHEMA='app'",
     "tablas": "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA='app'",
     "fk": "SELECT CONCAT(CONSTRAINT_NAME,'>',REFERENCED_TABLE_NAME) FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA='app' AND REFERENCED_TABLE_NAME IS NOT NULL",
     "SCHEMA_PRIV": "SELECT CONCAT(GRANTEE,':',GROUP_CONCAT(PRIVILEGE_TYPE)) FROM information_schema.SCHEMA_PRIVILEGES WHERE TABLE_SCHEMA='app' GROUP BY GRANTEE",
     "USER_PRIV": "SELECT CONCAT(GRANTEE,':',GROUP_CONCAT(PRIVILEGE_TYPE)) FROM information_schema.USER_PRIVILEGES GROUP BY GRANTEE",
     "GRANTS": "SHOW GRANTS", "ROLES": "SELECT IFNULL(CURRENT_ROLE(),'NONE')"}
print("#####", eng)
for u in G:
    c = con(u, R); k = c.cursor(); print("==", u)
    for n, q in Q.items():
        try:
            k.execute(q); v = " | ".join(str(r[0])[:230] for r in k.fetchall()) or "—"
        except Exception as e: v = "ERROR " + str(e)[:120]
        print(f"  {n:12}", v)
    c.close()
