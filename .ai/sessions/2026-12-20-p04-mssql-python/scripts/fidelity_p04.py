"""B-4 (P-04): fidelidad de OPENJSON con mssql-python frente a pymssql + OPENJSON, y clases de error.

Misma tabla tipada que tests/integration/test_bulk_insert_mssql.py (DECIMAL, DATETIME2, DATETIME, NVARCHAR(MAX),
VARCHAR, BIT, FLOAT, VARBINARY) cargada con BulkCrud por las dos vías; se comparan las filas leídas con pymssql.
"""

import datetime
import decimal
import os
import sys
import uuid

import pandas as pd
import sqlalchemy as sa
from sqlalchemy.dialects.mssql import BIT, DATETIME, DATETIME2, DECIMAL, NVARCHAR, VARBINARY, VARCHAR
from sqlalchemy.engine import make_url

from util_bbdd.bulk import BulkCrud
from util_bbdd.bulk._execution.insert_strategies import InsertStrategyResolver
from util_bbdd.bulk._execution.mssql_insert import MSSQLOpenJsonInsertStrategy

base = make_url(os.environ["UTIL_BBDD_TEST_MSSQL_URL"]).set(drivername="mssql+pymssql", query={})
pym = sa.create_engine(base)
msp = sa.create_engine(base.set(drivername="mssql+mssqlpython", query={"TrustServerCertificate": "yes"}))


def table(name):
    return sa.Table(name, sa.MetaData(), sa.Column("id", sa.Integer, primary_key=True), sa.Column("amount", DECIMAL(12, 2)),
                    sa.Column("tiny", DECIMAL(20, 10)), sa.Column("at2", DATETIME2), sa.Column("at1", DATETIME),
                    sa.Column("txt", NVARCHAR(None)), sa.Column("code", VARCHAR(10)), sa.Column("flag", BIT),
                    sa.Column("ratio", sa.Float), sa.Column("raw", VARBINARY(None)))


def frame(binary):
    return pd.DataFrame({
        "id": [1, 2, 3, 4],
        "amount": [decimal.Decimal("10.25"), None, decimal.Decimal("0.01"), decimal.Decimal("9999999999.99")],
        "tiny": [decimal.Decimal("0E-10"), decimal.Decimal("1E-10"), None, decimal.Decimal("-12.5")],
        "at2": [datetime.datetime(2026, 1, 2, 3, 4, 5, 123456), None, datetime.datetime(1900, 1, 1), None],
        "at1": [datetime.datetime(2026, 1, 2, 3, 4, 5, 998999), datetime.datetime(2026, 1, 2), None, None],
        "txt": ["ñandú €", None, "x" * 5000, ""],
        "code": ["abc", "z", None, "0123456789"],
        "flag": [True, False, None, True],
        "ratio": [0.1, None, -1e300, 3.5],
        "raw": [b"\x00\x01", None, b"", b"\xff" * 70000] if binary else [None] * 4,
    }, dtype=object)


def load(engine, df):
    name = f"zz_p04_{uuid.uuid4().hex[:8]}"
    t = table(name); t.create(pym)
    try:
        crud = BulkCrud(engine, execution=__import__("util_bbdd.bulk.options", fromlist=["x"]).ExecutionOptions(
            insert_resolver=InsertStrategyResolver(default_strategy=MSSQLOpenJsonInsertStrategy())))
        crud.bulk_insert_from_df(df, name, generar_sql=False)
        with pym.connect() as c:
            return [tuple(r) for r in c.execute(sa.select(t).order_by(t.c.id))]
    finally:
        t.drop(pym)


ok = True
for binary in (False, True):
    a, b = load(pym, frame(binary)), load(msp, frame(binary))
    same = a == b and [[type(v) for v in r] for r in a] == [[type(v) for v in r] for r in b]
    ok &= same
    print(f"binarios={binary}: iguales={same}")
    if not same:
        for x, y in zip(a, b):
            if x != y:
                print("  pymssql    ", x[:9], len(x[9] or b"")); print("  mssqlpython", y[:9], len(y[9] or b""))

# Clases de error (on_error="isolate" aísla IntegrityError y DataError)
name = f"zz_p04_{uuid.uuid4().hex[:8]}"
with msp.begin() as c:
    c.exec_driver_sql(f"CREATE TABLE {name} (id INT PRIMARY KEY, code VARCHAR(3) NOT NULL)")
for label, sql in [("pk duplicada", f"INSERT INTO {name} VALUES (1,'a'),(1,'b')"), ("demasiado largo", f"INSERT INTO {name} VALUES (2,'abcdef')"),
                   ("not null", f"INSERT INTO {name} VALUES (3,NULL)"), ("tabla inexistente", "INSERT INTO zz_no_existe VALUES (1)")]:
    try:
        with msp.begin() as c:
            c.exec_driver_sql(sql)
        print(label, "sin error")
    except sa.exc.DBAPIError as e:
        print(f"{label}: {type(e).__name__} / {type(e.orig).__module__}.{type(e.orig).__name__} / {str(e.orig).splitlines()[0][:110]}")
with msp.begin() as c:
    c.exec_driver_sql(f"DROP TABLE {name}")
sys.exit(0 if ok else 1)
