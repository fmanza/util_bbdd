"""S-0: límites reales de longitud en MariaDB 11.4, MySQL 8.4 y SQL Server (DDL en modo estricto)."""

import os

import sqlalchemy as sa

CASES = {
    "mariadb": ["VARCHAR(16383)", "VARCHAR(16384)", "VARCHAR(21844) CHARACTER SET utf8mb3", "VARCHAR(21845) CHARACTER SET utf8mb3",
                "VARCHAR(65532) CHARACTER SET latin1", "VARCHAR(65533) CHARACTER SET latin1", "CHAR(255)", "CHAR(256)", "BINARY(255)", "BINARY(256)", "VARBINARY(65532)", "VARBINARY(65533)"],
    "mysql": ["VARCHAR(16383)", "VARCHAR(16384)", "CHAR(255)", "CHAR(256)", "BINARY(255)", "BINARY(256)"],
    "mssql": ["VARBINARY(8000)", "VARBINARY(8001)", "NCHAR(4000)", "NCHAR(4001)", "NVARCHAR(4000)", "NVARCHAR(4001)", "CHAR(8000)", "CHAR(8001)"],
}
for eng, types in CASES.items():
    e = sa.create_engine(os.environ[f"UTIL_BBDD_TEST_{eng.upper()}_URL"])
    with e.connect() as c:
        if eng != "mssql":
            print(eng, "sql_mode:", c.exec_driver_sql("SELECT @@sql_mode, @@character_set_database").one())
        for t in types:
            c.exec_driver_sql("DROP TABLE IF EXISTS zz_s0")
            try:
                c.exec_driver_sql(f"CREATE TABLE zz_s0 (id INT PRIMARY KEY, x {t})")
                cols = c.exec_driver_sql("SELECT DATA_TYPE, CHARACTER_MAXIMUM_LENGTH FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME='zz_s0' AND COLUMN_NAME='x'").one()
                print(f"  {eng:8} {t:40} OK -> {tuple(cols)}")
            except Exception as ex:
                print(f"  {eng:8} {t:40} ERROR {str(ex.orig if hasattr(ex,'orig') else ex)[:90]}")
            c.exec_driver_sql("DROP TABLE IF EXISTS zz_s0")
        c.commit()
