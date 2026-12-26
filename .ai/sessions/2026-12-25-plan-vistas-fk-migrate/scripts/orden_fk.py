"""¿Admite el motor una FK compuesta que nombra las columnas en otro orden que la clave (PK o UNIQUE)? Uso: orden_fk.py <motor>"""
import sys
from banco import engine, fresh, run, wait
e = sys.argv[1]; wait(e); eng = fresh(e, "b5ord")
for clave in ("PRIMARY KEY (a, b)", "CONSTRAINT uq_p UNIQUE (a, b)"):
    for o in ("b, a", "a, b"):
        r = run(eng, [f"CREATE TABLE p (a INT NOT NULL, b INT NOT NULL, {clave})", f"CREATE TABLE h (id INT NOT NULL PRIMARY KEY, a INT, b INT, CONSTRAINT fk_h FOREIGN KEY ({o}) REFERENCES p ({o}))", "DROP TABLE h", "DROP TABLE p"], stop=False)
        print(e, clave, "| FK", o, "|", "se crea" if r[1] is None else r[1][:110])
