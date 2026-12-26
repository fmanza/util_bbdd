"""MA-2 en MySQL o MariaDB reales: AUTO_INCREMENT cuya clave sale en una sentencia posterior. Uso: ma2.py <mysql|mariadb>"""
import logging, sys; logging.disable(logging.CRITICAL)
from banco import engine, run, wait
from util_bbdd.migrate.emitters.mariadb import MariaDBDDLEmitter
from util_bbdd.migrate.emitters.mysql import MySQLDDLEmitter
from util_bbdd.migrate.ir.models import CanonicalColumn as C, CanonicalIndex as I, CanonicalTable as T
import inspect
e = sys.argv[1]; wait(e); run(engine(e), ["DROP DATABASE IF EXISTS b5ma2", "CREATE DATABASE b5ma2"]); eng = engine(e, "b5ma2")
def col(n, auto=False):
    k = dict(name=n, original_name=n, source_type="INT", target_type="INT", nullable=False, default=None, auto_increment=auto)
    p = inspect.signature(C).parameters; return C(**{a: b for a, b in k.items() if a in p}, **{a: None for a, q in p.items() if q.default is q.empty and a not in k})
p = inspect.signature(T).parameters; k = dict(name="t", original_name="t", schema="b5ma2", columns=[col("tenant"), col("id", True)], primary_key=["tenant", "id"], foreign_keys=[], indexes=[I("ix_id", "ix_id", ["id"], False)])
t = T(**{a: b for a, b in k.items() if a in p}, **{a: None for a, q in p.items() if q.default is q.empty and a not in k})
s = (MySQLDDLEmitter if e == "mysql" else MariaDBDDLEmitter)("utf8mb4", "utf8mb4_general_ci").emit_statements([t]); print(e, "hoy:", run(eng, s, stop=False))
fix = s[0].replace("PRIMARY KEY (`tenant`, `id`)", "PRIMARY KEY (`tenant`, `id`), KEY `ix_id` (`id`)"); assert fix != s[0]; print(e, "con la clave dentro:", run(eng, [fix], stop=False))
