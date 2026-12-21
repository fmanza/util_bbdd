"""B-4: prueba de humo de mssql_python por la API pública (manager con y sin pool, consultas, catálogo, engine, BulkCrud)."""

import os

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import make_url

from util_bbdd import SyncDatabaseManager
from util_bbdd.bulk import BulkCrud

u = make_url(os.environ["UTIL_BBDD_TEST_MSSQL_URL"])
base = {"host": u.host, "port": u.port, "user": u.username, "password": u.password, "database": u.database,
        "tls_mode": "require", "query_timeout": 30}
for driver in ("pymssql", "mssql_python"):
    for use_pool in (True, False):
        with SyncDatabaseManager(db_type="sqlserver", conn_params={**base, "driver": driver}, use_pool=use_pool) as m:

            many = m.execute_custom_many("SELECT name FROM sys.schemas WHERE name = %(s)s", {"s": "dbo"})
            print(driver, "pool", use_pool, "| ping", round(m.ping(), 3), "| server", m.get_server_version(),
                  "| schemas", m.get_schema_names()[:3], "| dbo", many, "| tablas", len(m.get_tables()))
        if use_pool:
            continue
    with SyncDatabaseManager(db_type="sqlserver", conn_params={**base, "driver": driver}) as m:
        engine = m.get_sqlalchemy_engine()
        print("  engine", engine.url.drivername)
        with engine.begin() as c:
            c.exec_driver_sql("IF OBJECT_ID('zz_p04_smoke') IS NOT NULL DROP TABLE zz_p04_smoke")
            c.exec_driver_sql("CREATE TABLE zz_p04_smoke (id INT PRIMARY KEY, txt NVARCHAR(20), at DATETIME)")
        crud = BulkCrud(engine)
        crud.bulk_insert_from_df(pd.DataFrame({"id": [1, 2], "txt": ["ñ€", None], "at": [pd.Timestamp("2026-01-02 03:04:05.998999"), None]}), "zz_p04_smoke", generar_sql=False)
        print("  bulk", crud.db_info, type(crud._batch_statement_executor.insert_strategy).__name__)
        with engine.connect() as c:
            print("  filas", c.execute(text("SELECT * FROM zz_p04_smoke ORDER BY id")).fetchall())
        with engine.begin() as c:
            c.exec_driver_sql("DROP TABLE zz_p04_smoke")
