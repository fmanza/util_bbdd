"""META-10 en SQL Server: ``base_type`` de los tipos CLR del sistema (tras ``r_meta1.py``)."""

import logging

import pymssql

from _env import MSSQL, PWD

import util_bbdd

from util_bbdd import MigrationPlanner, SyncDatabaseManager

logging.disable(logging.CRITICAL)
print(util_bbdd.__file__)
con = pymssql.connect(server=MSSQL["host"], port=str(MSSQL["port"]), user="sa", password=PWD, database="b3", autocommit=True)
con.cursor().execute("DROP TABLE IF EXISTS geo; CREATE TABLE geo (id INT, g GEOGRAPHY, h HIERARCHYID, s SYSNAME)")
with SyncDatabaseManager("sqlserver", {**MSSQL, "database": "b3", "user": "sa", "password": PWD}) as m:
    print([(c.name, c.data_type, c.base_type) for c in m.get_schema_metadata().columns("geo")])
    plan = MigrationPlanner("sqlserver", "postgresql").plan(m, "dbo")
    print([(w.column, w.message[:140]) for w in plan.warnings if w.table == "geo"])
con.cursor().execute("DROP TABLE geo")
