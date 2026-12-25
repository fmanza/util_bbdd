"""META-1: vistas de la misma base comparadas por el lector contra ``sa`` (tras ``r_meta1.py``)."""

import logging

from _env import MSSQL, PWD, RO
from sqlalchemy import inspect

import util_bbdd

from util_bbdd import SchemaComparator, SyncDatabaseManager

logging.disable(logging.CRITICAL)
print(util_bbdd.__file__)
BASE = {**MSSQL, "database": "b3"}
with (
    SyncDatabaseManager("sqlserver", {**BASE, "user": "lector", "password": RO}) as ro,
    SyncDatabaseManager("sqlserver", {**BASE, "user": "sa", "password": PWD}) as sa,
):
    left, right = inspect(ro.get_sqlalchemy_engine()), inspect(sa.get_sqlalchemy_engine())
    for title, a, b in (("lector/sa", left, right), ("lector/lector", left, left)):
        diff = SchemaComparator().compare(a, b)
        print(title, "vistas:", [(v.view_name, v.status) for v in diff.view_diffs], "| rutinas:", diff.routine_diffs,
              "| tablas:", [(t.table_name, t.status) for t in diff.table_diffs], "| no comparado:", len(diff.not_compared))  # fmt: skip
