"""Sonda del límite por fila de MariaDB/MySQL (sesión 2026-12-21-limite-fila-mariadb).

Mide contra el banco, en modo estricto y con ``ENGINE=InnoDB``:

1. ``VARCHAR(n)`` máximo junto a otras columnas → bytes que cuenta cada tipo en el límite de 65535 por fila.
2. Si una columna nulable cuesta más (mapa de ``NULL``).
3. Cuánto cuenta un ``TEXT``/``BLOB``/``LONGTEXT``.
4. Si InnoDB rechaza al crear la tabla filas con mucho dato en línea (límite de página de ~8126 bytes, error 1118).
5. (``pagina``) Coste de cada tipo en ese límite de página, con resolución de 1 byte.

Uso (URLs del banco en el entorno; nunca en el repo)::

    python sonda_fila.py                  # [1]-[4] en MariaDB y MySQL
    python sonda_fila.py mariadb          # solo uno
    python sonda_fila.py pagina [motor]   # [5]
"""

from __future__ import annotations

import os
import sys

import sqlalchemy as sa

URLS = {"mariadb": "UTIL_BBDD_TEST_MARIADB_URL", "mysql": "UTIL_BBDD_TEST_MYSQL_URL"}
T = "zz_sonda_fila"


def _create(conn: sa.Connection, columns: str, charset: str) -> str | None:
    """``None`` si se crea; el error (código y texto corto) si no."""
    conn.execute(sa.text(f"DROP TABLE IF EXISTS {T}"))
    try:
        conn.execute(sa.text(f"CREATE TABLE {T} ({columns}) ENGINE=InnoDB DEFAULT CHARSET={charset}"))
        return None
    except sa.exc.DBAPIError as exc:
        orig = exc.orig
        code = orig.args[0] if orig is not None and orig.args else "?"
        return f"{code} {str(orig.args[1] if orig is not None and len(orig.args) > 1 else orig)[:90]}"
    finally:
        conn.execute(sa.text(f"DROP TABLE IF EXISTS {T}"))


def _max_varchar(conn: sa.Connection, extra: str, charset: str, null: str = "NULL") -> int:
    """``n`` máximo de ``v VARCHAR(n)`` con ``id INT NOT NULL PRIMARY KEY`` y ``extra`` (bisección)."""
    lo, hi = 0, 70000
    while lo < hi:
        mid = (lo + hi + 1) // 2
        cols = f"id INT NOT NULL PRIMARY KEY, v VARCHAR({mid}) {null}" + (f", {extra}" if extra else "")
        if _create(conn, cols, charset) is None:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _engine(engine_name: str) -> sa.Engine | None:
    url = os.environ.get(URLS[engine_name])
    if not url:
        print(f"{engine_name}: {URLS[engine_name]} no definida")
        return None
    return sa.create_engine(url, isolation_level="AUTOCOMMIT")


def probe(engine_name: str) -> None:
    engine = _engine(engine_name)
    if engine is None:
        return
    with engine.connect() as conn:
        version = conn.execute(sa.text("SELECT VERSION()")).scalar()
        strict = conn.execute(sa.text("SELECT @@innodb_strict_mode, @@sql_mode, @@innodb_default_row_format")).one()
        print(f"\n== {engine_name} {version} strict={strict[0]} row_format={strict[2]}")
        print(f"   sql_mode={strict[1]}")

        base = _max_varchar(conn, "", "latin1")
        print(f"[1] latin1 base: id INT + v VARCHAR(n) NULL → n máx = {base}")
        print(f"    NOT NULL: n máx = {_max_varchar(conn, '', 'latin1', 'NOT NULL')}")
        extras = [
            "a INT NOT NULL", "a INT NULL", "a BIGINT", "a SMALLINT", "a TINYINT", "a DECIMAL(10,2)",
            "a DECIMAL(38,10)", "a DOUBLE", "a FLOAT", "a DATE", "a DATETIME", "a DATETIME(6)", "a TIMESTAMP(6)",
            "a TIME(6)", "a CHAR(10)", "a CHAR(255)", "a BINARY(16)", "a VARCHAR(10)", "a VARCHAR(255)",
            "a VARCHAR(256)", "a VARBINARY(300)", "a TEXT", "a MEDIUMTEXT", "a LONGTEXT", "a BLOB", "a LONGBLOB",
            "a JSON", "a BIT(1)", "a BIT(64)", "a ENUM('x','y')", "a YEAR", "a UUID",
            "a TEXT, b TEXT", "a INT NULL, b INT NULL, c INT NULL, d INT NULL, e INT NULL, f INT NULL, g INT NULL, "
            "h INT NULL, i INT NULL",
        ]  # fmt: skip
        for extra in extras:
            if engine_name == "mysql" and "UUID" in extra:
                continue
            n = _max_varchar(conn, extra, "latin1")
            print(f"    + {extra:<60} → n máx {n:>6}  coste {base - n}")

        for charset in ("utf8mb4", "utf8mb3"):
            n = _max_varchar(conn, "", charset)
            n2 = _max_varchar(conn, "a VARCHAR(100)", charset)
            n3 = _max_varchar(conn, "a CHAR(10)", charset)
            print(f"[3] {charset}: n máx {n}; con VARCHAR(100) {n2}; con CHAR(10) {n3}")

        print("[4] límite de página (muchas columnas en línea):")
        for kind, charset in (
            ("VARCHAR(63)", "utf8mb4"), ("VARCHAR(255)", "latin1"), ("CHAR(255)", "latin1"),
            ("CHAR(63)", "utf8mb4"), ("VARCHAR(64)", "utf8mb4"), ("VARCHAR(256)", "latin1"),
            ("DECIMAL(38,10)", "latin1"), ("BIGINT", "latin1"),
        ):  # fmt: skip
            lo, hi = 1, 1017
            while lo < hi:
                mid = (lo + hi + 1) // 2
                cols = "id INT NOT NULL PRIMARY KEY, " + ", ".join(f"c{i} {kind}" for i in range(mid))
                if _create(conn, cols, charset) is None:
                    lo = mid
                else:
                    hi = mid - 1
            cols = "id INT NOT NULL PRIMARY KEY, " + ", ".join(f"c{i} {kind}" for i in range(lo + 1))
            err = _create(conn, cols, charset) if lo < 1017 else "(1017 columnas sin error)"
            print(f"    {kind:<15} {charset:<8} máx {lo:>5} columnas; con una más: {err}")


def _page_capacity(conn: sa.Connection, extra: str, charset: str) -> int:
    """Bytes de relleno fijo (``BINARY``) que caben en la fila de InnoDB junto a ``id INT`` y ``extra`` (bisección)."""

    def cols(capacity: int) -> str:
        full, rest = divmod(capacity, 255)
        parts = [f"f{i} BINARY(255) NOT NULL" for i in range(full)] + ([f"r BINARY({rest}) NOT NULL"] if rest else [])
        return ", ".join(["id INT NOT NULL PRIMARY KEY", *parts, *([extra] if extra else [])])

    lo, hi = 0, 9000
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _create(conn, cols(mid), charset) is None:
            lo = mid
        else:
            hi = mid - 1
    return lo


PAGE_EXTRAS = (
    "a INT NOT NULL", "a INT NULL", "a BIGINT NOT NULL", "a DECIMAL(38,10) NOT NULL", "a DATETIME(6) NOT NULL",
    "a VARCHAR(10) NOT NULL", "a VARCHAR(40) NOT NULL", "a VARCHAR(41) NOT NULL", "a VARCHAR(63) NOT NULL",
    "a VARCHAR(64) NOT NULL", "a VARCHAR(100) NOT NULL", "a VARCHAR(255) NOT NULL", "a VARCHAR(256) NOT NULL",
    "a VARCHAR(1000) NOT NULL", "a VARCHAR(16000) NOT NULL", "a CHAR(10) NOT NULL", "a CHAR(63) NOT NULL",
    "a CHAR(64) NOT NULL", "a CHAR(255) NOT NULL", "a VARBINARY(100) NOT NULL", "a VARBINARY(300) NOT NULL",
    "a TEXT NOT NULL", "a LONGTEXT NOT NULL", "a JSON NOT NULL", "a BLOB NOT NULL",
)  # fmt: skip


def page_costs(engine_name: str) -> None:
    """[5] Coste de cada tipo en el límite de página de InnoDB (bytes de relleno que desplaza)."""
    engine = _engine(engine_name)
    if engine is None:
        return
    with engine.connect() as conn:
        for charset in ("latin1", "utf8mb4"):
            base = _page_capacity(conn, "", charset)
            print(f"[5] {engine_name} {charset}: capacidad base {base}")
            for extra in PAGE_EXTRAS:
                print(f"    + {extra:<28} coste {base - _page_capacity(conn, extra, charset)}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "pagina":
        for name in args[1:] or list(URLS):
            page_costs(name)
    else:
        for name in args or list(URLS):
            probe(name)
