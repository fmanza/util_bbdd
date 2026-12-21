"""Rechazos de batcherrors en Oracle 11 frente a 23 (sesión 2026-12-21-oracle11-bulk).

Reproduce ``test_oracle_batch_errors_isolate_errors_the_bisection_could_not`` e imprime el CSV de rechazos.
Con ``SIN_DOC=1`` quita la columna CLOB, para ver si el fallo depende del LOB.
"""

import decimal
import os
import tempfile
import uuid

import pandas as pd
import sqlalchemy as sa

if os.environ.get("THICK"):
    import oracledb

    oracledb.init_oracle_client(lib_dir=os.environ.get("ORACLE_CLIENT_LIB"))

from util_bbdd import BulkCrud
from util_bbdd.bulk import BatchOptions, RejectOptions

engine = sa.create_engine(os.environ["UTIL_BBDD_TEST_ORACLE_URL"])
doc = not os.environ.get("SIN_DOC")
cols = [sa.Column("id", sa.Integer, primary_key=True, autoincrement=False), sa.Column("s", sa.String(5)),
        sa.Column("n", sa.Numeric(5, 2)), sa.Column("req", sa.String(5), nullable=False)]
if doc:
    cols.append(sa.Column("doc", sa.Text))
table = sa.Table(f"zz_o11_be_{uuid.uuid4().hex[:6]}", sa.MetaData(), *cols)
table.create(engine)
try:
    rows = [{"id": i, "s": "ok", "n": decimal.Decimal("1.25"), "req": "r", **({"doc": "x" * 9000} if doc else {})}
            for i in range(12)]
    rows[2] = {**rows[2], "id": 1}
    rows[5] = {**rows[5], "s": "demasiado"}
    rows[7] = {**rows[7], "n": decimal.Decimal("1234.5")}
    rows[10] = {**rows[10], "req": None}
    path = os.path.join(tempfile.mkdtemp(), "r.csv")
    crud = BulkCrud(engine, batch=BatchOptions(chunk_size=6), rejects=RejectOptions(on_error="isolate", csv_path=path))
    with crud.bulk_session():
        crud.bulk_insert_from_df(pd.DataFrame(rows), table.name, False)
    with engine.connect() as conn:
        print("doc" if doc else "sin doc", "filas:", [r[0] for r in conn.execute(sa.select(table.c.id).order_by(table.c.id))])
    frame = pd.read_csv(path, sep="\t")
    for fila, error in zip(frame["fila"], frame["error"]):
        print("  rechazo", fila, str(error)[:160])
finally:
    table.drop(engine)
