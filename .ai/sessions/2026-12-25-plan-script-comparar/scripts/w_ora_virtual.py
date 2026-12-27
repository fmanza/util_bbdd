"""Oracle: cambios de la expresión, el tipo o los dos en columnas calculadas."""

from __future__ import annotations

from common import case, open_bench

b = open_bench("oracle")
t = "CREATE TABLE t (id NUMBER(10), a VARCHAR2(20 CHAR), n NUMBER(10,2), f DATE, g {tipo} GENERATED ALWAYS AS ({e}) VIRTUAL)"
CASES = {
    "texto, solo la expresión": ("VARCHAR2(200 CHAR)", "a || 'x'", "VARCHAR2(200 CHAR)", "a || 'yy'"),
    "texto en bytes": ("VARCHAR2(200)", "a || 'x'", "VARCHAR2(200)", "a || 'yy'"),
    "texto, tipo y expresión, crece": ("VARCHAR2(200 CHAR)", "a || 'x'", "VARCHAR2(100 CHAR)", "a || 'yy'"),
    "texto, tipo y expresión, encoge": ("VARCHAR2(40 CHAR)", "a || 'x'", "VARCHAR2(100 CHAR)", "a || 'yy' || a"),
    "texto, solo el tipo": ("VARCHAR2(200 CHAR)", "a || 'x'", "VARCHAR2(100 CHAR)", "a || 'x'"),
    "NVARCHAR2": ("NVARCHAR2(400)", "TO_NCHAR(a)", "NVARCHAR2(400)", "TO_NCHAR(a || 'x')"),
    "NUMBER sin precisión": ("NUMBER", "n * 2", "NUMBER", "n * 3"),
    "NUMBER con decimales": ("NUMBER(12,2)", "n * 2", "NUMBER(12,2)", "n * 3"),
    "NUMBER a otra precisión": ("NUMBER(14,2)", "n * 2", "NUMBER(12,2)", "n * 3"),
    "FLOAT": ("FLOAT(63)", "n / 2", "FLOAT(63)", "n / 3"),
    "BINARY_DOUBLE": ("BINARY_DOUBLE", "TO_BINARY_DOUBLE(n)", "BINARY_DOUBLE", "TO_BINARY_DOUBLE(n * 2)"),
    "DATE": ("DATE", "f + 1", "DATE", "f + 2"),
    "TIMESTAMP": ("TIMESTAMP(6)", "CAST(f AS TIMESTAMP)", "TIMESTAMP(6)", "CAST(f + 1 AS TIMESTAMP)"),
    "INTERVAL": ("INTERVAL DAY(2) TO SECOND(6)", "NUMTODSINTERVAL(n, 'DAY')", "INTERVAL DAY(2) TO SECOND(6)", "NUMTODSINTERVAL(n, 'HOUR')"),
}
filas = "INSERT INTO t (id, a, n, f) VALUES (1, 'abc', 1.5, DATE '2026-01-01')"
try:
    for name, (ts, es, td, ed) in CASES.items():
        try:
            case(b, name, [t.format(tipo=ts, e=es), filas], [t.format(tipo=td, e=ed), filas])
        except Exception as exc:  # el caso no se puede montar en este Oracle
            print("NO SE PUEDE:", str(exc)[:300])
finally:
    b.drop()
