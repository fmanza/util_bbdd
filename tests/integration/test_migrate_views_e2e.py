"""Vistas de ``MigrationPlanner`` con ``view_strategy="transpile"`` entre los 5 motores reales (20 pares).

Para cada par: crea en el origen dos tablas con datos y un corpus de vistas en el dialecto nativo; planifica con
``MigrationPlanner``; ejecuta el DDL del plan (tablas y vistas) en el destino; copia los datos; comprueba que cada
vista se crea y devuelve lo mismo que en el origen. Los datos evitan la cadena vacía y los NULL en concatenaciones:
en Oracle ``''`` es NULL y ``||`` ignora los NULL (el plan lo avisa; no es un fallo de la reescritura).

Se salta si falta alguna URL (``UTIL_BBDD_TEST_{POSTGRESQL,MYSQL,MARIADB,MSSQL,ORACLE}_URL``, ver
``scripts/bench_env.example.sh``) o sqlglot. Crea y borra bases/schemas ``zz_util_bbdd_vw_src``/``zz_util_bbdd_vw_dst``
(MySQL, MariaDB, SQL Server, PostgreSQL) y tablas/vistas ``ZZVW_*`` en el schema del usuario Oracle.
"""

from __future__ import annotations

import datetime as dt
import os

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from sqlalchemy import Boolean, MetaData, Table, create_engine, inspect, select, text
from sqlalchemy.engine import URL, Engine, make_url

from util_bbdd import SyncDatabaseManager

pytest.importorskip("sqlglot")

from util_bbdd.migrate import MigrationPlanner  # noqa: E402

ENGINES = ["mysql", "mariadb", "postgresql", "sqlserver", "oracle"]
URL_ENV = {
    "mysql": "UTIL_BBDD_TEST_MYSQL_URL",
    "mariadb": "UTIL_BBDD_TEST_MARIADB_URL",
    "postgresql": "UTIL_BBDD_TEST_POSTGRESQL_URL",
    "sqlserver": "UTIL_BBDD_TEST_MSSQL_URL",
    "oracle": "UTIL_BBDD_TEST_ORACLE_URL",
}
MISSING = [env for env in URL_ENV.values() if not os.environ.get(env)]

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(bool(MISSING), reason=f"{', '.join(MISSING)} no definida(s)"),
]

SRC, DST = "zz_util_bbdd_vw_src", "zz_util_bbdd_vw_dst"
C, P, E = "zzvw_clientes", "zzvw_pedidos", "zzvw_empleados"
A = "zzvw_autoinc"  # A2 (hotfix): id autoincremental; sin filas en el origen (IDENTITY de SQL Server no admite ids)
AUTOINC_ID = {
    "mysql": "id INT AUTO_INCREMENT PRIMARY KEY",
    "mariadb": "id INT AUTO_INCREMENT PRIMARY KEY",
    "postgresql": "id SERIAL PRIMARY KEY",
    "sqlserver": "id INT IDENTITY(1,1) PRIMARY KEY",
    "oracle": "id NUMBER(10) PRIMARY KEY",
}
# A4 (hotfix): DEFAULT y comentario con barras invertidas y comilla. MySQL/MariaDB escapan la barra en el literal.
# A6 (fix): nombres de 35 caracteres y 64 bytes que solo difieren en el último; PostgreSQL recorta a 63 bytes.
LONG_NAMES = ("zzvw_" + "ñ" * 29 + "a", "zzvw_" + "ñ" * 29 + "b")
RUTA = "C:\\datos\\x'q"
# C1 (auditoría 0.21.0): comentarios del máximo que admite cada origen; el destino los recorta a su límite con aviso.
L = "zzvw_largo"
LONG_COMMENT = {"postgresql": 5000, "oracle": 3900, "sqlserver": 3700}  # MySQL/MariaDB no admiten más de 1024/2048
COMMENT_LIMIT = {  # (tabla, columna) en caracteres ASCII en el destino
    "mysql": (2048, 1024),
    "mariadb": (2048, 1024),
    "oracle": (4000, 4000),
    "sqlserver": (3750, 3750),
    "postgresql": (None, None),
}


def _long_text(length: int) -> str:
    return ("comentario-largo." * (length // 17 + 1))[:length]


TABLE_COMMENT = "Tabla ñ 'd3'"  # D3: comentario de tabla con ñ y comilla (las barras las prueba RUTA)
# E2 (0.22.0): comentario de vista desde/hacia PostgreSQL, SQL Server y Oracle
VIEW_COMMENT = "Vista ñ 'e2'"
COMMENTED_VIEW = "zzvw_inner_join"
VIEW_COMMENT_ENGINES = ("postgresql", "sqlserver", "oracle")
RUTA_LITERAL = {
    "mysql": "'C:\\\\datos\\\\x''q'",
    "mariadb": "'C:\\\\datos\\\\x''q'",
}

CLIENTES = [
    (1, "Ana", "Madrid", "2024-01-10", "100.50"),
    (2, "Luis", None, "2024-02-20", "0.00"),
    (3, "Eva", "Sevilla", "2023-12-01", "250.00"),
    (4, "Juan", "Madrid", "2024-03-05", "-20.25"),
]
# Jerarquía (V4, CONNECT BY): Luis está inactivo y tiene a Eva debajo. Oracle aplica el WHERE después de recorrer la
# jerarquía, así que Eva sale con nivel 3; un WHERE colocado dentro de la CTE podaría su rama.
EMPLEADOS = [(1, "Ana", None, 1), (2, "Luis", 1, 0), (3, "Eva", 2, 1), (4, "Juan", 1, 1), (5, "Rosa", None, 1)]
PEDIDOS = [
    (1, 1, "2024-01-15", "30.00"),
    (2, 1, "2024-02-01", "45.50"),
    (3, 3, "2024-01-20", "120.00"),
    (4, 4, "2024-03-10", "5.25"),
]


def _per(my: str | None, pg: str | None, ss: str | None, ora: str | None) -> dict[str, str]:
    return {
        k: v for k, v in {"mysql": my, "mariadb": my, "postgresql": pg, "sqlserver": ss, "oracle": ora}.items() if v
    }


# (clave, SQL común | {motor: SQL}); una cabecera "(a, b) AS ..." declara columnas (SQL Server).
CORPUS: list[tuple[str, Any]] = [
    ("inner_join", f"SELECT c.nombre, p.importe FROM {C} c INNER JOIN {P} p ON p.cliente_id = c.id"),
    (
        "nulos",
        _per(
            f"SELECT id, IFNULL(ciudad, 'x') AS ciudad FROM {C}",
            f"SELECT id, COALESCE(ciudad, 'x') AS ciudad FROM {C}",
            f"SELECT id, ISNULL(ciudad, 'x') AS ciudad FROM {C}",
            f"SELECT id, NVL(ciudad, 'x') AS ciudad FROM {C}",
        ),
    ),
    (
        "concatenacion",
        _per(
            f"SELECT id, CONCAT(nombre, ' - ', nombre) AS e FROM {C}",
            f"SELECT id, nombre || ' - ' || nombre AS e FROM {C}",
            f"SELECT id, nombre + ' - ' + nombre AS e FROM {C}",
            f"SELECT id, nombre || ' - ' || nombre AS e FROM {C}",
        ),
    ),
    (
        "sumar_dias",
        _per(
            f"SELECT id, DATE_ADD(alta, INTERVAL 30 DAY) AS vence FROM {C}",
            f"SELECT id, alta + 30 AS vence FROM {C}",
            f"SELECT id, DATEADD(day, 30, alta) AS vence FROM {C}",
            f"SELECT id, alta + 30 AS vence FROM {C}",
        ),
    ),
    (
        "diferencia_dias",
        _per(
            f"SELECT p.id, DATEDIFF(p.fecha, c.alta) AS d FROM {P} p JOIN {C} c ON c.id = p.cliente_id",
            f"SELECT p.id, p.fecha - c.alta AS d FROM {P} p JOIN {C} c ON c.id = p.cliente_id",
            f"SELECT p.id, DATEDIFF(day, c.alta, p.fecha) AS d FROM {P} p JOIN {C} c ON c.id = p.cliente_id",
            f"SELECT p.id, p.fecha - c.alta AS d FROM {P} p JOIN {C} c ON c.id = p.cliente_id",
        ),
    ),
    (
        "cast_texto",
        _per(
            f"SELECT CAST(id AS CHAR(10)) AS t FROM {C}",
            f"SELECT CAST(id AS VARCHAR(10)) AS t FROM {C}",
            f"SELECT CAST(id AS VARCHAR(10)) AS t FROM {C}",
            f"SELECT CAST(id AS VARCHAR2(10)) AS t FROM {C}",
        ),
    ),
    (
        "top_n",
        _per(
            f"SELECT id, importe FROM {P} ORDER BY importe DESC LIMIT 2",
            f"SELECT id, importe FROM {P} ORDER BY importe DESC LIMIT 2",
            f"SELECT TOP 2 id, importe FROM {P} ORDER BY importe DESC",
            f"SELECT * FROM (SELECT id, importe FROM {P} ORDER BY importe DESC) WHERE ROWNUM <= 2",
        ),
    ),
    (
        "cte",
        f"WITH t AS (SELECT cliente_id, SUM(importe) AS total FROM {P} GROUP BY cliente_id) SELECT cliente_id, total FROM t",
    ),
    ("exists", f"SELECT c.id FROM {C} c WHERE EXISTS (SELECT 1 FROM {P} p WHERE p.cliente_id = c.id)"),
    (
        "outer_join_oracle",
        {"oracle": f"SELECT c.nombre, p.id AS pedido FROM {C} c, {P} p WHERE p.cliente_id (+) = c.id"},
    ),
    ("ilike", {"postgresql": f"SELECT id FROM {C} WHERE nombre ILIKE 'a%'"}),
    (
        "agregado_texto",
        _per(
            f"SELECT cliente_id, GROUP_CONCAT(id ORDER BY id SEPARATOR ',') AS ids FROM {P} GROUP BY cliente_id",
            None,
            None,
            f"SELECT cliente_id, LISTAGG(id, ',') WITHIN GROUP (ORDER BY id) AS ids FROM {P} GROUP BY cliente_id",
        ),
    ),
    ("cabecera_columnas", {"sqlserver": f"(codigo, texto) AS SELECT id, nombre FROM {C}"}),
    (
        "jerarquia",
        {
            "oracle": f"SELECT e.id, e.nombre, LEVEL AS nivel FROM {E} e WHERE e.activo = 1 "
            "START WITH e.jefe_id IS NULL CONNECT BY PRIOR e.id = e.jefe_id"
        },
    ),
    (
        "jerarquia_ruta",
        {
            "oracle": f"SELECT id, SYS_CONNECT_BY_PATH(nombre, '/') AS ruta, CONNECT_BY_ROOT nombre AS raiz FROM {E} "
            "START WITH jefe_id IS NULL CONNECT BY jefe_id = PRIOR id"
        },
    ),
    ("generador", {"oracle": "SELECT LEVEL AS n FROM dual CONNECT BY LEVEL <= 5"}),
    # E3 (0.22.0): LEVEL <= n dentro de CONNECT BY y CONNECT_BY_ISLEAF (Luis es hoja por el nivel máximo)
    (
        "jerarquia_nivel",
        {
            "oracle": f"SELECT id, LEVEL AS nivel, CONNECT_BY_ISLEAF AS hoja FROM {E} "
            "START WITH jefe_id IS NULL CONNECT BY PRIOR id = jefe_id AND LEVEL <= 2"
        },
    ),
    (
        "jerarquia_hoja",
        {
            "oracle": f"SELECT e.id, CONNECT_BY_ISLEAF AS hoja FROM {E} e WHERE e.activo = 1 "
            "START WITH e.jefe_id IS NULL CONNECT BY PRIOR e.id = e.jefe_id"
        },
    ),
]


# ─── Conexiones y espacios de nombres ────────────────────────────────────────────


def _base_url(engine_name: str) -> URL:
    return make_url(os.environ[URL_ENV[engine_name]])


def _url(engine_name: str, namespace: str) -> URL:
    url = _base_url(engine_name)
    if engine_name in ("mysql", "mariadb", "sqlserver"):
        return url.set(database=namespace)
    return url


def _engine(engine_name: str, namespace: str | None, *, autocommit: bool = True) -> Engine:
    kwargs: dict[str, Any] = {"isolation_level": "AUTOCOMMIT"} if autocommit else {}
    if engine_name == "postgresql" and namespace:
        kwargs["connect_args"] = {"options": f"-c search_path={namespace}"}
    url = _url(engine_name, namespace) if namespace else _base_url(engine_name)
    if engine_name == "sqlserver" and not namespace:
        url = url.set(database="master")
    return create_engine(url, **kwargs)


def _run(engine_name: str, namespace: str | None, statements: list[str], ignore: bool = False) -> None:
    eng = _engine(engine_name, namespace)
    try:
        with eng.connect() as conn:
            for statement in statements:
                cursor = conn.connection.dbapi_connection.cursor()
                try:
                    cursor.execute(statement)
                except Exception:
                    if not ignore:
                        raise
                finally:
                    cursor.close()
    finally:
        eng.dispose()


def _drop_namespace(engine_name: str, namespace: str) -> None:
    if engine_name in ("mysql", "mariadb"):
        _run(engine_name, None, [f"DROP DATABASE IF EXISTS {namespace}"], ignore=True)
    elif engine_name == "postgresql":
        _run(engine_name, None, [f"DROP SCHEMA IF EXISTS {namespace} CASCADE"], ignore=True)
    elif engine_name == "sqlserver":
        _run(
            engine_name,
            None,
            [
                f"IF DB_ID('{namespace}') IS NOT NULL BEGIN ALTER DATABASE {namespace} SET SINGLE_USER WITH ROLLBACK "
                f"IMMEDIATE; DROP DATABASE {namespace}; END"
            ],
            ignore=True,
        )
    else:
        _run(
            engine_name,
            None,
            [
                "BEGIN FOR v IN (SELECT view_name FROM user_views WHERE view_name LIKE 'ZZVW%') LOOP "
                "EXECUTE IMMEDIATE 'DROP VIEW \"' || v.view_name || '\"'; END LOOP; END;",
                "BEGIN FOR t IN (SELECT table_name FROM user_tables WHERE table_name LIKE 'ZZVW%') LOOP "
                "EXECUTE IMMEDIATE 'DROP TABLE \"' || t.table_name || '\" CASCADE CONSTRAINTS'; END LOOP; END;",
                "BEGIN FOR q IN (SELECT sequence_name FROM user_sequences WHERE sequence_name LIKE 'ZZVW%') LOOP "
                "EXECUTE IMMEDIATE 'DROP SEQUENCE \"' || q.sequence_name || '\"'; END LOOP; END;",
            ],
        )


def _create_namespace(engine_name: str, namespace: str) -> None:
    _drop_namespace(engine_name, namespace)
    if engine_name in ("mysql", "mariadb", "sqlserver"):
        _run(engine_name, None, [f"CREATE DATABASE {namespace}"])
    elif engine_name == "postgresql":
        _run(engine_name, None, [f"CREATE SCHEMA {namespace}"])


def _source_objects(engine_name: str) -> list[str]:
    if engine_name == "oracle":
        i, v, d, n = "NUMBER(10)", "VARCHAR2(50)", "DATE", "NUMBER(10,2)"
    else:
        i, v, d, n = "INT", "VARCHAR(50)", "DATE", "DECIMAL(10,2)"
    date = (lambda x: f"CAST('{x}' AS DATE)") if engine_name == "sqlserver" else (lambda x: f"DATE '{x}'")
    text = lambda x: "NULL" if x is None else f"'{x}'"  # noqa: E731
    statements = [
        f"CREATE TABLE {C} (id {i} PRIMARY KEY, nombre {v} NOT NULL, ciudad {v}, alta {d}, saldo {n})",
        f"CREATE TABLE {P} (id {i} PRIMARY KEY, cliente_id {i}, fecha {d}, importe {n})",
    ]
    statements += [f"INSERT INTO {C} VALUES ({a}, '{b}', {text(c)}, {date(e)}, {f})" for a, b, c, e, f in CLIENTES]
    statements += [f"INSERT INTO {P} VALUES ({a}, {b}, {date(c)}, {e})" for a, b, c, e in PEDIDOS]
    statements.append(f"CREATE TABLE {E} (id {i} PRIMARY KEY, nombre {v} NOT NULL, jefe_id {i}, activo {i})")
    ruta = RUTA_LITERAL.get(engine_name, "'C:\\datos\\x''q'")
    table_comment = "'" + TABLE_COMMENT.replace("'", "''") + "'"
    comment = f" COMMENT {ruta}" if engine_name in ("mysql", "mariadb") else ""
    table_option = f" COMMENT={table_comment}" if engine_name in ("mysql", "mariadb") else ""
    statements.append(
        f"CREATE TABLE {A} ({AUTOINC_ID[engine_name]}, v {i}, ruta {v.replace('50', '80')} DEFAULT {ruta}{comment})"
        + table_option
    )
    if engine_name in ("postgresql", "oracle"):
        statements.append(f"COMMENT ON COLUMN {A}.ruta IS {ruta}")
        statements.append(f"COMMENT ON TABLE {A} IS {table_comment}")
    if engine_name in LONG_COMMENT:  # C1: comentarios largos de tabla y columna
        text = "'" + _long_text(LONG_COMMENT[engine_name]) + "'"
        statements.append(f"CREATE TABLE {L} (id {i} PRIMARY KEY, v {i})")
        if engine_name == "sqlserver":
            prop = (
                "EXEC sys.sp_addextendedproperty N'MS_Description', N"
                + text
                + ", N'SCHEMA', N'dbo', N'TABLE', N'"
                + L
                + "'"
            )
            statements += [prop, prop + ", N'COLUMN', N'v'"]
        else:
            statements += [f"COMMENT ON TABLE {L} IS {text}", f"COMMENT ON COLUMN {L}.v IS {text}"]
    if engine_name == "sqlserver":  # D3: comentarios de SQL Server = propiedad extendida MS_Description
        prop = "EXEC sys.sp_addextendedproperty N'MS_Description', N{value}, N'SCHEMA', N'dbo', N'TABLE', N'" + A + "'"
        statements.append(prop.format(value=table_comment))
        statements.append(prop.format(value=ruta) + ", N'COLUMN', N'ruta'")
    if engine_name in ("mysql", "mariadb", "sqlserver"):
        # A3 (hotfix): mismo nombre de índice en dos tablas (válido aquí; en PostgreSQL y Oracle es único por schema).
        statements += [f"CREATE INDEX zzvw_idx ON {E} (activo)", f"CREATE INDEX zzvw_idx ON {A} (v)"]
        statements += [f"CREATE TABLE {name} (id {i} PRIMARY KEY)" for name in LONG_NAMES]
    statements += [
        f"INSERT INTO {E} VALUES ({emp}, '{name}', {'NULL' if boss is None else boss}, {active})"
        for emp, name, boss, active in EMPLEADOS
    ]
    for key, sql in CORPUS:
        native = sql if isinstance(sql, str) else sql.get(engine_name)
        if native:
            statements.append(
                f"CREATE VIEW zzvw_{key} {native}" if native.startswith("(") else f"CREATE VIEW zzvw_{key} AS {native}"
            )
    # E2: comentario de vista (MySQL/MariaDB no los admiten)
    view_comment = "'" + VIEW_COMMENT.replace("'", "''") + "'"
    if engine_name == "postgresql":
        statements.append(f"COMMENT ON VIEW {COMMENTED_VIEW} IS {view_comment}")
    elif engine_name == "oracle":
        statements.append(f"COMMENT ON TABLE {COMMENTED_VIEW} IS {view_comment}")
    elif engine_name == "sqlserver":
        statements.append(
            f"EXEC sys.sp_addextendedproperty N'MS_Description', N{view_comment}, N'SCHEMA', N'dbo', N'VIEW', "
            f"N'{COMMENTED_VIEW}'"
        )
    return statements


def _view_comment(engine: Engine, target: str, view: str) -> str | None:
    """Comentario de la vista leído del catálogo del destino (PostgreSQL, SQL Server, Oracle)."""
    if target == "postgresql":
        sql = (
            "SELECT obj_description(c.oid, 'pg_class') FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            f"WHERE n.nspname = '{DST}' AND c.relname = '{view}'"
        )
    elif target == "sqlserver":
        sql = (
            "SELECT CAST(value AS NVARCHAR(4000)) FROM sys.extended_properties WHERE name = 'MS_Description' "
            f"AND major_id = OBJECT_ID('{view}') AND minor_id = 0"
        )
    else:
        sql = f"SELECT comments FROM user_tab_comments WHERE table_name = '{view.upper()}'"
    with engine.connect() as conn:
        row = conn.execute(text(sql)).fetchone()
    return None if row is None else row[0]


def _manager(engine_name: str, namespace: str = SRC) -> SyncDatabaseManager:
    url = _url(engine_name, namespace)
    params: dict[str, Any] = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
    if engine_name == "oracle":
        params["service_name"] = url.query.get("service_name")
    else:
        params["database"] = url.database if engine_name != "postgresql" else _base_url(engine_name).database
    return SyncDatabaseManager(engine_name, params, use_pool=False)


def _source_schema(engine_name: str) -> str:
    return {"sqlserver": "dbo", "oracle": str(_base_url("oracle").username).upper()}.get(engine_name, SRC)


# ─── Comparación ─────────────────────────────────────────────────────────────────


def _norm(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return str(Decimal(str(value)).quantize(Decimal("0.01")))
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time(0) else value.isoformat(sep=" ")
    if isinstance(value, dt.date):
        return value.isoformat()
    return str(value).rstrip()


def _rows(engine: Engine, sql: str) -> list[tuple]:
    with engine.connect() as conn:
        rows = conn.exec_driver_sql(sql).fetchall()
    return sorted(
        (tuple(_norm(v) for v in r) for r in rows), key=lambda r: tuple("" if x is None else str(x) for x in r)
    )


def _comments(engine: Engine, target: str, table: str, column: str) -> tuple[str | None, str | None]:
    """(comentario de la tabla, comentario de la columna) leídos del catálogo del destino."""
    if target in ("mysql", "mariadb"):
        sql = (
            f"SELECT (SELECT TABLE_COMMENT FROM information_schema.TABLES WHERE TABLE_SCHEMA = '{DST}' "
            f"AND TABLE_NAME = '{table}'), (SELECT COLUMN_COMMENT FROM information_schema.COLUMNS "
            f"WHERE TABLE_SCHEMA = '{DST}' AND TABLE_NAME = '{table}' AND COLUMN_NAME = '{column}')"
        )
    elif target == "postgresql":
        sql = (
            "SELECT obj_description(c.oid, 'pg_class'), col_description(c.oid, a.attnum) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_attribute a ON a.attrelid = c.oid "
            f"WHERE n.nspname = '{DST}' AND c.relname = '{table}' AND a.attname = '{column}'"
        )
    elif target == "sqlserver":
        sql = (
            "SELECT (SELECT CAST(value AS NVARCHAR(4000)) FROM sys.extended_properties WHERE name = 'MS_Description' "
            f"AND major_id = OBJECT_ID('{table}') AND minor_id = 0), (SELECT CAST(ep.value AS NVARCHAR(4000)) "
            "FROM sys.extended_properties ep JOIN sys.columns c ON c.object_id = ep.major_id "
            f"AND c.column_id = ep.minor_id WHERE ep.name = 'MS_Description' AND ep.major_id = OBJECT_ID('{table}') "
            f"AND c.name = '{column}')"
        )
    else:
        sql = (
            f"SELECT (SELECT comments FROM user_tab_comments WHERE table_name = '{table.upper()}'), "
            f"(SELECT comments FROM user_col_comments WHERE table_name = '{table.upper()}' "
            f"AND column_name = '{column.upper()}') FROM dual"
        )
    with engine.connect() as conn:
        row = conn.exec_driver_sql(sql).fetchone()
    assert row is not None
    return row[0], row[1]


QUOTE = {
    "mysql": lambda n: f"`{n}`",
    "mariadb": lambda n: f"`{n}`",
    "postgresql": lambda n: f'"{n}"',
    "sqlserver": lambda n: f"[{n}]",
    "oracle": lambda n: f'"{n.upper()}"',
}


@pytest.fixture
def source_target(request: pytest.FixtureRequest) -> Iterator[tuple[str, str]]:
    source, target = request.param
    _create_namespace(source, SRC)
    _create_namespace(target, DST)
    try:
        _run(source, SRC, _source_objects(source))
        yield source, target
    finally:
        _drop_namespace(source, SRC)
        _drop_namespace(target, DST)


PAIRS = [(s, t) for s in ENGINES for t in ENGINES if s != t]


@pytest.mark.parametrize("source_target", PAIRS, indirect=True, ids=[f"{s}-{t}" for s, t in PAIRS])
def test_views_are_created_and_return_the_same_rows(source_target: tuple[str, str]) -> None:
    source, target = source_target
    manager = _manager(source)
    try:
        plan = MigrationPlanner(
            source_engine=source,
            target_engine=target,
            view_strategy="transpile",
            pg_schema=DST if target == "postgresql" else None,
        ).plan(manager, _source_schema(source))
    finally:
        manager.close()
    # Solo los objetos del test (el schema del usuario Oracle puede tener otros).
    plan.tables = [t for t in plan.tables if t.original_name.lower().startswith("zzvw_")]
    plan.views = [v for v in plan.views if v.original_name.lower().startswith("zzvw_")]
    expected_views = {v.original_name.lower() for v in plan.views}
    assert len(expected_views) == sum(1 for _, sql in CORPUS if isinstance(sql, str) or source in sql)

    if target in ("postgresql", "sqlserver"):
        # validate_views crea tablas y vistas en una transacción que deshace: todo válido y el destino sigue vacío.
        validation_engine = _engine(target, DST, autocommit=False)
        try:
            results = plan.validate_views(validation_engine)
            assert {r.view.lower() for r in results if r.valid and r.method == "transaction"} == {
                v.name.lower() for v in plan.views
            }, [r for r in results if not r.valid]
            with validation_engine.connect() as conn:
                leftovers = conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables WHERE table_name LIKE :prefix"
                        + (f" AND table_schema = '{DST}'" if target == "postgresql" else "")
                    ),
                    {"prefix": "zzvw%"},
                ).fetchall()
            assert not leftovers
        finally:
            validation_engine.dispose()

    # A1 (hotfix): el plan se aplica con su propia API, por una conexión del manager destino.
    target_manager = _manager(target, DST)
    try:
        plan.execute(target_manager)
    finally:
        target_manager.close()

    src_engine, dst_engine = _engine(source, SRC), _engine(target, DST)
    try:
        src_meta, dst_meta = MetaData(), MetaData()
        for table in plan.tables:
            if table.original_name.lower() in LONG_NAMES:
                continue  # sin filas; SQLAlchemy no aplica su convención de mayúsculas de Oracle a nombres no ASCII
            src_name = table.original_name.lower() if source == "oracle" else table.original_name
            dst_name = table.name.lower() if target == "oracle" else table.name
            src_table = Table(src_name, src_meta, autoload_with=src_engine)
            dst_table = Table(dst_name, dst_meta, autoload_with=dst_engine)
            with src_engine.connect() as conn:
                rows = conn.execute(select(src_table)).fetchall()
            columns = [c.name for c in dst_table.columns]
            if not rows:
                continue
            with dst_engine.begin() as conn:
                conn.execute(dst_table.insert(), [dict(zip(columns, row, strict=True)) for row in rows])

        # A6 (fix): los nombres largos con ñ se crean como tablas distintas en el destino.
        long_tables = [t.name for t in plan.tables if t.original_name.lower() in LONG_NAMES]
        if long_tables:
            assert len(long_tables) == 2 and all(
                len(n.encode("utf-8")) <= 63 for n in long_tables if target == "postgresql"
            )
            dst_names = {n.lower() for n in inspect(dst_engine).get_table_names()}
            assert {n.lower() for n in long_tables} <= dst_names, (long_tables, sorted(dst_names))

        # A2 (hotfix): el id autoincremental migrado se genera en el destino (Oracle: SEQUENCE + TRIGGER válido).
        autoinc = [t for t in plan.tables if t.original_name.lower() == A]
        auto_cols = [c for t in autoinc for c in t.columns if c.auto_increment]
        if auto_cols:
            table_name, value_col = autoinc[0].name, next(c.name for c in autoinc[0].columns if not c.auto_increment)
            with dst_engine.begin() as conn:
                conn.exec_driver_sql(f"INSERT INTO {QUOTE[target](table_name)} ({QUOTE[target](value_col)}) VALUES (7)")
            ruta_col = next(c.name for c in autoinc[0].columns if c.original_name.lower() == "ruta")
            generated = _rows(
                dst_engine,
                f"SELECT {QUOTE[target](auto_cols[0].name)}, {QUOTE[target](ruta_col)} FROM {QUOTE[target](table_name)}",
            )
            assert generated == [("1.00", RUTA)], generated  # A4: el DEFAULT conserva barras y comilla
        else:
            assert source == "oracle", f"{source}: la columna autoincremental no se detectó"

        # D3: comentarios de tabla y de columna, desde los 5 orígenes y en los 5 destinos
        [autoinc_table] = autoinc
        ruta_name = next(c.name for c in autoinc_table.columns if c.original_name.lower() == "ruta")
        assert _comments(dst_engine, target, autoinc_table.name, ruta_name) == (TABLE_COMMENT, RUTA)

        # C1: un comentario largo se recorta al límite del destino (con aviso) y no rompe el DDL
        if source in LONG_COMMENT:
            [long_table] = [t for t in plan.tables if t.original_name.lower() == L]
            v_name = next(c.name for c in long_table.columns if c.original_name.lower() == "v")
            original = _long_text(LONG_COMMENT[source])
            table_limit, column_limit = COMMENT_LIMIT[target]
            expected = (original[:table_limit], original[:column_limit])
            assert _comments(dst_engine, target, long_table.name, v_name) == expected
            truncated = {w.column for w in plan.warnings if w.category == "COMMENT" and w.table == long_table.name}
            assert truncated == {
                c for c, lim in ((None, table_limit), (v_name, column_limit)) if lim and lim < len(original)
            }

        # E2: comentario de vista
        [commented] = [v for v in plan.views if v.original_name.lower() == COMMENTED_VIEW]
        view_comment_warnings = [w for w in plan.warnings if w.category == "COMMENT" and w.table == commented.name]
        if source not in VIEW_COMMENT_ENGINES:
            assert commented.comment == "" and not view_comment_warnings
        elif target in VIEW_COMMENT_ENGINES:
            assert _view_comment(dst_engine, target, commented.name) == VIEW_COMMENT
            assert not view_comment_warnings
        else:
            assert [w.target_type for w in view_comment_warnings] == ["(vista)"]

        differences: dict[str, tuple[list[tuple], list[tuple]]] = {}
        for view in plan.views:
            assert any(w.target_type == "VIEW (reescrita)" for w in view.warnings), f"{view.name} sin reescribir"
            source_rows = _rows(src_engine, f"SELECT * FROM {view.original_name}")
            target_rows = _rows(dst_engine, f"SELECT * FROM {QUOTE[target](view.name)}")
            if source_rows != target_rows:
                differences[view.original_name] = (source_rows, target_rows)
        assert not differences, differences
    finally:
        src_engine.dispose()
        dst_engine.dispose()


# ─── Fechas, límites y conversiones (sesión 2026-12-25) ──────────────────────────

VALUES = "zzvw_valores"
VALUE_TYPES = {  # día, fecha y hora
    "mysql": ("DATE", "DATETIME"),
    "mariadb": ("DATE", "DATETIME"),
    "postgresql": ("DATE", "TIMESTAMP(0)"),
    "sqlserver": ("DATE", "DATETIME2(0)"),
    "oracle": ("DATE", "DATE"),
}
VALUE_ROWS = [
    (1, "2024-01-31", "2024-01-01 23:00:00", "2024-01-02 01:00:00", "12.34"),
    (2, "2024-02-29", "2024-02-29 08:15:30", "2024-03-31 10:45:00", "1.55"),
    (3, "2023-12-31", "2023-12-31 23:59:59", "2024-01-01 00:00:01", "250.00"),
    (4, "2024-05-15", "2024-05-15 13:30:00", "2025-05-14 13:30:00", "-20.25"),
]
_MY = {
    "hora": "SELECT id, ini + INTERVAL 2 HOUR AS r FROM {t}",
    "hora_dia": "SELECT id, alta + INTERVAL 2 HOUR AS r FROM {t}",
    "mes": "SELECT id, alta + INTERVAL 1 MONTH AS r FROM {t}",
    "dias": "SELECT id, DATEDIFF(fin, ini) AS r FROM {t}",
    "decimal": "SELECT id, CAST(sal * 1.21 AS DECIMAL) AS r FROM {t}",
}
VALUE_VIEWS = {  # las que tienen equivalente en los cuatro destinos
    "mysql": _MY,
    "mariadb": _MY,
    "postgresql": {
        "hora": "SELECT id, ini + INTERVAL '2 hours' AS r FROM {t}",
        "dia": "SELECT id, alta - 1 + 1 AS r FROM {t}",
        "resta": "SELECT id, fin::date - ini::date AS r FROM {t}",
        "decimal": "SELECT id, sal::numeric AS r FROM {t}",
        "mascara": "SELECT id, to_char(ini, 'YYYY-MM') AS r FROM {t}",
        "nulo": "SELECT id, ini AS r FROM {t} UNION ALL SELECT id + 100, NULL::timestamp FROM {t}",
        "mes": "SELECT id, date_trunc('month', ini)::timestamp AS r FROM {t}",
    },
    "sqlserver": {
        "horas": "SELECT id, DATEDIFF(HOUR, ini, fin) AS r FROM {t}",
        "meses": "SELECT id, DATEDIFF(MONTH, ini, fin) AS r FROM {t}",
        "suma": "SELECT id, DATEADD(MINUTE, -30, ini) AS r FROM {t}",
        "entero": "SELECT id, CAST(sal AS INT) AS r FROM {t}",
        "decimal": "SELECT id, CAST(sal AS DECIMAL) AS r FROM {t}",
        "todas": "SELECT TOP 100 PERCENT id, sal AS r FROM {t} ORDER BY id",
        "bit": "SELECT id, CAST(CAST(CASE WHEN sal > 0 THEN 1 ELSE 0 END AS BIT) AS VARCHAR(5)) AS r FROM {t}",
        "recursiva": "WITH c AS (SELECT id, 0 AS r FROM {t} UNION ALL SELECT id, r + 1 FROM c WHERE r < 2) "
        "SELECT id, r FROM c",
    },
    "oracle": {
        "hora": "SELECT id, ini + 1/24 AS r FROM {t}",
        "resta": "SELECT id, (fin - ini) * 24 AS r FROM {t}",
        "mascara": "SELECT id, TO_CHAR(ini, 'YYYY-MM-DD HH24:MI') AS r FROM {t}",
        "recursiva": "WITH c(id, r) AS (SELECT id, 0 FROM {t} UNION ALL SELECT id, r + 1 FROM c WHERE r < 2) "
        "SELECT id, r FROM c",
    },
}
# Sin equivalente comprobado en los destinos de otra familia (salvo la de PostgreSQL en Oracle): se copian con su aviso.
VALUE_NOT_REWRITTEN = {
    "postgresql": "SELECT id, fin - ini AS r FROM {t}",
    "sqlserver": "SELECT TOP 40 PERCENT id, sal AS r FROM {t} ORDER BY id",
    "oracle": "SELECT 1 AS id, COUNT(*) AS r FROM {t} WHERE ROWNUM <= 1",
}


# ─── Funciones, BIT y zonas horarias (sesión 2026-12-26) ─────────────────────────

FUNCTIONS = "zzvw_func"
FUNCTION_ROWS = [  # id, dept, ent, nul, txt, nt, sal, flag, ini; cod son las 6 primeras letras de txt
    (1, 10, -7, None, "casa azul", None, "2.500", 1, "2024-01-01 23:00:00"),
    (2, 10, 8, 3, "abcde", "x", "-2.500", 0, "2024-07-01 10:15:00"),
    (3, 20, 15, 20, "banana", "yz", "1.249", 1, "2024-03-05 00:30:00"),
    (4, 20, 2, -1, "ab", None, "-1.999", 0, "2024-12-31 23:59:59"),
    (5, 30, 0, 0, "a", "a", "12.345", 1, "2024-05-15 13:30:00"),
]
#: Un ``CHAR(6)`` leído de una subconsulta y dentro de funciones: cada motor lo da con sus espacios finales o sin ellos.
_CODES = {
    "codigo": "SELECT f.id AS id, {joined} AS r FROM {{t}} f JOIN (SELECT id, cod AS x FROM {{t}}) q ON q.id = f.id",
    "codigo_mayus": "SELECT id, {upper} AS r FROM {{t}}",
    "codigo_fin": "SELECT id, ent AS r FROM {{t}} WHERE cod LIKE '%b'",
}


def _codes(join: str) -> dict[str, str]:
    values = {"joined": join.format("q.x"), "upper": join.format("UPPER(COALESCE(cod, '-'))")}
    return {name: sql.format(**values) for name, sql in _CODES.items()}


_COMMON_FUNCTIONS = {
    "media": "SELECT dept AS id, AVG(ent) AS r FROM {t} GROUP BY dept",
    "media_div": "SELECT dept AS id, AVG(ent) / 3 AS r FROM {t} GROUP BY dept",
    "media_ventana": "SELECT id, AVG(ent) OVER (PARTITION BY dept) AS r FROM {t}",
    "redondeo_div": "SELECT id, ROUND(ent, 0) / 2 AS r FROM {t}",
    "mayor": "SELECT id, GREATEST(ent, nul) AS r FROM {t}",
    "menor": "SELECT id, LEAST(nul, 1) AS r FROM {t}",
}
_MY_FUNCTIONS = (
    _COMMON_FUNCTIONS
    | _codes("CONCAT({}, '|')")
    | {
        "desde_final": "SELECT id, SUBSTR(txt, -3, 2) AS r FROM {t}",
        "posicion_0": "SELECT id, SUBSTR(txt, 0, 3) AS r FROM {t}",
        "izquierda": "SELECT id, LEFT(txt, LOCATE(' ', txt) - 1) AS r FROM {t}",
        "junto": "SELECT id, CONCAT(txt, '-', nt) AS r FROM {t}",
        "condicion": "SELECT dept AS id, SUM(ent > 0) AS r FROM {t} WHERE flag GROUP BY dept",
    }
)
FUNCTION_VIEWS = {
    "mysql": _MY_FUNCTIONS,
    "mariadb": _MY_FUNCTIONS,
    "postgresql": _COMMON_FUNCTIONS
    | _codes("{} || '|'")
    | {
        "ventana_texto": "SELECT id, substr(txt, -1, 4) AS r FROM {t}",
        "izquierda": "SELECT id, left(txt, -1) AS r FROM {t}",
        "junto": "SELECT id, txt || '-' || nt AS r FROM {t}",
        "booleano": "SELECT id, CASE WHEN flag THEN 'S' ELSE 'N' END AS r FROM {t} WHERE flag IS TRUE OR ent > 5",
        "comparacion": "SELECT dept AS id, MAX(ent) AS r FROM {t} GROUP BY dept HAVING bool_or(ent > 10)",
    },
    "sqlserver": _COMMON_FUNCTIONS
    | _codes("{} + '|'")
    | {
        "trunca": "SELECT id, ROUND(sal, 1, 1) AS r FROM {t}",
        "largo": "SELECT id, LEN(txt) / 2 AS r FROM {t}",
        "ventana_texto": "SELECT id, SUBSTRING(txt, -1, 4) AS r FROM {t}",
        "junto": "SELECT id, txt + '-' + nt AS r FROM {t}",
        "nulo_unicode": "SELECT id, ISNULL(nt, '?') AS r FROM {t}",
        "bit": "SELECT id, CASE WHEN ISNULL(flag, 0) = 1 THEN 'S' ELSE 'N' END AS r FROM {t} WHERE flag IN (0, 1)",
        "bit_numero": "SELECT id, flag * ent AS r FROM {t}",
    },
    "oracle": _COMMON_FUNCTIONS
    | _codes("{} || '|'")
    | {
        "desde_final": "SELECT id, SUBSTR(txt, -3, 2) AS r FROM {t}",
        "posicion_0": "SELECT id, SUBSTR(txt, 0, 3) AS r FROM {t}",
        "aparicion": "SELECT id, INSTR(txt, 'a', 1, 1) AS r FROM {t}",
        "junto": "SELECT id, txt || '-' || nt AS r FROM {t}",
        "largo": "SELECT id, LENGTH(txt) AS r FROM {t}",
    },
}
#: Vistas con zona horaria, y su lectura en UTC. MySQL y MariaDB no tienen ``AT TIME ZONE``.
ZONE_VIEWS = {
    "postgresql": "SELECT id, ini AT TIME ZONE 'UTC' AS r FROM {t}",
    "sqlserver": "SELECT id, ini AT TIME ZONE 'UTC' AS r FROM {t}",
    "oracle": "SELECT id, FROM_TZ(CAST(ini AS TIMESTAMP), 'UTC') AS r FROM {t}",
}
ZONE_READ = {
    "postgresql": "SELECT id, to_char(r AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS') FROM {v} AS q(id, r)",
    "sqlserver": "SELECT id, FORMAT(r AT TIME ZONE 'UTC', 'yyyy-MM-dd HH:mm:ss') FROM (SELECT * FROM {v}) AS q(id, r)",
    "oracle": "SELECT id, TO_CHAR(SYS_EXTRACT_UTC(r), 'YYYY-MM-DD HH24:MI:SS') FROM {v}",
}


def _function_objects(engine_name: str) -> list[str]:
    integer, text_type = ("NUMBER(10)", "VARCHAR2(40)") if engine_name == "oracle" else ("INT", "VARCHAR(40)")
    number = "NUMBER(10,3)" if engine_name == "oracle" else "DECIMAL(10,3)"
    flag = {"postgresql": "BOOLEAN", "sqlserver": "BIT", "oracle": "NUMBER(1)"}.get(engine_name, "TINYINT(1)")
    nullable = "NVARCHAR(40)" if engine_name == "sqlserver" else text_type
    moment = VALUE_TYPES[engine_name][1]
    statements = [
        f"CREATE TABLE {FUNCTIONS} (id {integer} NOT NULL PRIMARY KEY, dept {integer}, ent {integer}, nul {integer}, "
        f"txt {text_type}, nt {nullable}, sal {number}, flag {flag}, ini {moment}, cod CHAR(6))"
    ]
    for key, dept, ent, nul, txt, nt, sal, active, ini in FUNCTION_ROWS:
        boolean = str(bool(active)) if engine_name == "postgresql" else active
        when = f"TIMESTAMP '{ini}'" if engine_name == "oracle" else f"'{ini}'"
        maybe = "NULL" if nt is None else f"'{nt}'"
        statements.append(
            f"INSERT INTO {FUNCTIONS} VALUES ({key}, {dept}, {ent}, {'NULL' if nul is None else nul}, '{txt}', "
            f"{maybe}, {sal}, {boolean}, {when}, '{txt[:6]}')"
        )
    views = FUNCTION_VIEWS[engine_name] | ({"zona": ZONE_VIEWS[engine_name]} if engine_name in ZONE_VIEWS else {})
    return statements + [f"CREATE VIEW zzvw_{key} AS {sql.format(t=FUNCTIONS)}" for key, sql in views.items()]


@pytest.mark.parametrize(("source", "target"), PAIRS, ids=[f"{s}-{t}" for s, t in PAIRS])
def test_functions_keep_their_value(source: str, target: str) -> None:
    """Funciones con el mismo nombre y otro resultado, ``BIT``, booleanos y ``AT TIME ZONE``."""
    _create_namespace(source, SRC)
    _create_namespace(target, DST)
    src_engine, dst_engine = _engine(source, SRC), _engine(target, DST)
    try:
        _run(source, SRC, _function_objects(source))
        planner = MigrationPlanner(
            source_engine=source,
            target_engine=target,
            view_strategy="transpile",
            pg_schema=DST if target == "postgresql" else None,
        )
        manager = _manager(source)
        try:
            plan = planner.plan(manager, _source_schema(source))
        finally:
            manager.close()
        plan.tables = [t for t in plan.tables if t.original_name.lower() == FUNCTIONS]
        plan.views = [v for v in plan.views if v.original_name.lower().startswith("zzvw_")]
        zone = next((v for v in plan.views if v.original_name.lower() == "zzvw_zona"), None)
        if zone is not None and target not in ZONE_READ:
            assert "VIEW_NOT_REWRITTEN" in {w.code for w in zone.warnings}, zone.query
            plan.views.remove(zone)
            zone = None
        for view in plan.views:
            assert "VIEW_REWRITTEN" in {w.code for w in view.warnings}, view.warnings[0].message
        plan.execute(dst_engine)

        name = plan.tables[0].name.lower() if target == "oracle" else plan.tables[0].name
        src_table = Table(FUNCTIONS, MetaData(), autoload_with=src_engine)
        dst_table = Table(name, MetaData(), autoload_with=dst_engine)
        columns = [column.name for column in dst_table.columns]
        with src_engine.connect() as conn:
            rows = [dict(zip(columns, row, strict=True)) for row in conn.execute(select(src_table))]
        flag = next(name for name in columns if name.lower() == "flag")
        for row in rows:
            row[flag] = bool(row[flag]) if isinstance(dst_table.c[flag].type, Boolean) else int(row[flag])
        with dst_engine.begin() as conn:
            conn.execute(dst_table.insert(), rows)

        def read(engine: Engine, engine_name: str, view_name: str, zoned: bool) -> list[tuple]:
            sql = ZONE_READ[engine_name].format(v=view_name) if zoned else f"SELECT * FROM {view_name}"
            empty = "oracle" in (source, target)  # allí '' es NULL
            return [tuple(None if empty and value == "" else value for value in row) for row in _rows(engine, sql)]

        differences = {}
        for view in plan.views:
            expected = read(src_engine, source, view.original_name, view is zone)
            obtained = read(dst_engine, target, QUOTE[target](view.name), view is zone)
            if sorted(expected, key=str) != sorted(obtained, key=str):
                differences[view.name] = (expected, obtained, view.query)
        assert not differences, differences
    finally:
        src_engine.dispose()
        dst_engine.dispose()
        _drop_namespace(source, SRC)
        _drop_namespace(target, DST)


def _value_objects(engine_name: str) -> list[str]:
    day, moment = VALUE_TYPES[engine_name]
    integer, text_type = ("NUMBER(10)", "VARCHAR2(20)") if engine_name == "oracle" else ("INT", "VARCHAR(20)")
    number = "NUMBER(10,2)" if engine_name == "oracle" else "DECIMAL(10,2)"

    def date(value: str) -> str:
        return f"TIMESTAMP '{value}'" if engine_name == "oracle" else f"'{value}'"

    statements = [
        f"CREATE TABLE {VALUES} (id {integer} NOT NULL PRIMARY KEY, alta {day}, ini {moment}, fin {moment}, "
        f"sal {number})",
        # FK hacia una clave UNIQUE: el destino la rechazaba porque la clave se creaba después.
        f"CREATE TABLE zzvw_p (id {integer} NOT NULL PRIMARY KEY, cod {text_type} NOT NULL, "
        "CONSTRAINT zzvw_uq UNIQUE (cod))",
        f"CREATE TABLE zzvw_h (id {integer} NOT NULL PRIMARY KEY, cod {text_type}, "
        "CONSTRAINT zzvw_fk FOREIGN KEY (cod) REFERENCES zzvw_p (cod))",
    ]
    statements += [
        f"INSERT INTO {VALUES} VALUES ({key}, {date(f'{alta} 00:00:00')}, {date(ini)}, {date(fin)}, {sal})"
        for key, alta, ini, fin, sal in VALUE_ROWS
    ]
    views = VALUE_VIEWS[engine_name] | ({"copiada": VALUE_NOT_REWRITTEN[engine_name]} if engine_name in
                                        VALUE_NOT_REWRITTEN else {})  # fmt: skip
    return statements + [f"CREATE VIEW zzvw_{key} AS {sql.format(t=VALUES)}" for key, sql in views.items()]


@pytest.mark.parametrize(("source", "target"), PAIRS, ids=[f"{s}-{t}" for s, t in PAIRS])
def test_dates_limits_and_casts_keep_their_value(source: str, target: str) -> None:
    """Una vista reescrita da las filas del origen; la que no tiene equivalente se copia con su aviso."""
    _create_namespace(source, SRC)
    _create_namespace(target, DST)
    src_engine, dst_engine = _engine(source, SRC), _engine(target, DST)
    try:
        _run(source, SRC, _value_objects(source))
        planner = MigrationPlanner(
            source_engine=source,
            target_engine=target,
            view_strategy="transpile",
            pg_schema=DST if target == "postgresql" else None,
        )
        manager = _manager(source)
        try:
            plan = planner.plan(manager, _source_schema(source))
        finally:
            manager.close()
        plan.tables = [t for t in plan.tables if t.original_name.lower().startswith("zzvw_")]
        views = {v.original_name.lower(): v for v in plan.views if v.original_name.lower().startswith("zzvw_")}
        copied = views.pop("zzvw_copiada", None)
        plan.views = list(views.values())
        assert (copied is not None) == (source in VALUE_NOT_REWRITTEN)
        if copied is not None and (source, target) == ("postgresql", "oracle"):  # allí también da un intervalo
            views["zzvw_copiada"], copied = copied, None
            plan.views = list(views.values())
        if copied is not None:
            assert "VIEW_NOT_REWRITTEN" in {w.code for w in copied.warnings}, copied.query
        for view in plan.views:
            assert "VIEW_REWRITTEN" in {w.code for w in view.warnings}, view.warnings[0].message

        plan.execute(dst_engine)
        names = {t.original_name.lower(): t.name.lower() if target == "oracle" else t.name for t in plan.tables}
        foreign_keys = inspect(dst_engine).get_foreign_keys(
            names["zzvw_h"], schema=DST if target == "postgresql" else None
        )
        assert [fk["name"].lower() for fk in foreign_keys] == ["zzvw_fk"]

        src_table = Table(VALUES, MetaData(), autoload_with=src_engine)
        dst_table = Table(names[VALUES], MetaData(), autoload_with=dst_engine)
        columns = [column.name for column in dst_table.columns]
        with src_engine.connect() as conn:
            rows = [dict(zip(columns, row, strict=True)) for row in conn.execute(select(src_table))]
        with dst_engine.begin() as conn:
            conn.execute(dst_table.insert(), rows)

        differences = {}
        for view in plan.views:
            expected = _rows(src_engine, f"SELECT * FROM {view.original_name}")
            obtained = _rows(dst_engine, f"SELECT * FROM {QUOTE[target](view.name)}")
            if expected != obtained:
                differences[view.name] = (expected, obtained, view.query)
        assert not differences, differences
    finally:
        src_engine.dispose()
        dst_engine.dispose()
        _drop_namespace(source, SRC)
        _drop_namespace(target, DST)


# E3 (0.22.0): NOCYCLE → camino de claves (array en PostgreSQL). Ana → Luis → Eva → Ana es un ciclo: Oracle corta al
# volver a un antepasado y da CONNECT_BY_ISLEAF = 1 a Eva (su único hijo es Ana).
# Auditoría 0.22.0: la clave VARCHAR2 o NUMBER(20) (VARCHAR(n)/NUMERIC(20,0) en PostgreSQL) rompía la CTE (C1); una fila
# con NULL en la columna de PRIOR se perdía (C2); SELECT * devolvía las columnas equivocadas (H1).
# F2 (0.23.0): CONNECT_BY_ISCYCLE; «Self» es su propio jefe (ciclo de un nodo). Con LEVEL <= 3, Oracle da 0 a Eva: su
# hijo Ana estaría en el nivel 4 y no cuenta.
CICLO, CICLO_V, CICLO_STAR_V, CICLO_NIVEL_V = "zzvw_ciclo", "zzvw_ciclo_v", "zzvw_ciclo_star", "zzvw_ciclo_nivel"
CICLO_CASE_V = "zzvw_ciclo_mayus"
CICLO_ROWS = [
    (1, "Ana", 3),
    (2, "Luis", 1),
    (3, "Eva", 2),
    (4, "Juan", 1),
    (5, "Rosa", None),
    (None, "Sin id", 1),
    (6, "Self", 6),
]
NOCYCLE_VIEWS = {
    CICLO_V: (
        "SELECT id, LEVEL AS nivel, SYS_CONNECT_BY_PATH(nombre, '/') AS ruta, CONNECT_BY_ISLEAF AS hoja, "
        f"CONNECT_BY_ISCYCLE AS ciclo FROM {CICLO} START WITH nombre IN ('Ana', 'Rosa', 'Self') "
        "CONNECT BY NOCYCLE PRIOR id = jefe_id"
    ),
    CICLO_STAR_V: f"SELECT * FROM {CICLO} START WITH nombre = 'Ana' CONNECT BY NOCYCLE PRIOR id = jefe_id",
    CICLO_CASE_V: f"SELECT id, LEVEL AS nivel FROM {CICLO} START WITH nombre = 'Mayus' CONNECT BY NOCYCLE PRIOR id = jefe_id",
    CICLO_NIVEL_V: (
        f"SELECT nombre, LEVEL AS nivel, CONNECT_BY_ISCYCLE AS ciclo, CONNECT_BY_ISLEAF AS hoja FROM {CICLO} "
        "START WITH nombre IN ('Ana', 'Self') CONNECT BY NOCYCLE PRIOR id = jefe_id AND LEVEL <= 3"
    ),
}
KEY_TYPES = {"NUMBER(10)": int, "VARCHAR2(10)": str, "NUMBER(20)": int}
# F3 (0.23.0): NOCYCLE también en MySQL, MariaDB y SQL Server (camino de texto con búsqueda binaria).
NOCYCLE_TARGETS = ["postgresql", "mysql", "mariadb", "sqlserver"]
# Solo con clave de texto: 'a' cuelga de 'A'. Con una búsqueda que no distinga mayúsculas, 'a' parecería un ciclo y
# se perdería. Vista sin ISCYCLE/ISLEAF: esos comparan hijo y padre con la collation de la columna destino, y en MySQL,
# MariaDB o SQL Server con collation que no distingue mayúsculas 'A' = 'a' también en la condición CONNECT BY.
CASE_ROWS = [("A", "Mayus", None), ("a", "minus", "A")]
NOCYCLE_CASES = [(t, k) for t in NOCYCLE_TARGETS for k in KEY_TYPES]


@pytest.mark.parametrize(("target", "key_type"), NOCYCLE_CASES, ids=[f"{t}-{k}" for t, k in NOCYCLE_CASES])
def test_oracle_nocycle_hierarchy(target: str, key_type: str) -> None:
    to_key = KEY_TYPES[key_type]
    rows = [(None if i is None else to_key(i), n, None if j is None else to_key(j)) for i, n, j in CICLO_ROWS]
    if to_key is str:
        rows += CASE_ROWS
    _create_namespace("oracle", SRC)
    _create_namespace(target, DST)
    try:
        statements = [f"CREATE TABLE {CICLO} (id {key_type}, nombre VARCHAR2(50) NOT NULL, jefe_id {key_type})"]
        statements += [
            f"INSERT INTO {CICLO} VALUES ({'NULL' if i is None else repr(i)}, '{n}', {'NULL' if j is None else repr(j)})"
            for i, n, j in rows
        ]
        statements += [f"CREATE VIEW {name} AS {sql}" for name, sql in NOCYCLE_VIEWS.items()]
        _run("oracle", SRC, statements)
        manager = _manager("oracle")
        try:
            plan = MigrationPlanner(
                source_engine="oracle",
                target_engine=target,
                view_strategy="transpile",
                pg_schema=DST if target == "postgresql" else None,
            ).plan(manager, _source_schema("oracle"))
        finally:
            manager.close()
        plan.tables = [t for t in plan.tables if t.original_name.lower() == CICLO]
        plan.views = [v for v in plan.views if v.original_name.lower() in NOCYCLE_VIEWS]
        assert len(plan.views) == len(NOCYCLE_VIEWS)
        for view in plan.views:
            assert any(w.code == "VIEW_REWRITTEN" for w in view.warnings), view.warnings
            assert any("NOCYCLE" in w.message for w in view.warnings if w.code == "VIEW_HIERARCHY")

        target_manager = _manager(target, DST)
        try:
            plan.execute(target_manager)
        finally:
            target_manager.close()
        src_engine, dst_engine = _engine("oracle", SRC), _engine(target, DST)
        try:
            [table] = plan.tables
            columns = [c.name for c in table.columns]
            with dst_engine.begin() as conn:
                conn.execute(
                    Table(table.name, MetaData(), autoload_with=dst_engine).insert(),
                    [dict(zip(columns, row, strict=True)) for row in rows],
                )
            results = {
                view.original_name.lower(): (
                    _rows(src_engine, f"SELECT * FROM {view.original_name}"),
                    _rows(dst_engine, f"SELECT * FROM {QUOTE[target](view.name)}"),
                )
                for view in plan.views
            }
            star = next(v for v in plan.views if v.original_name.lower() == CICLO_STAR_V)
            with dst_engine.connect() as conn:
                star_columns = [
                    c.lower() for c in conn.exec_driver_sql(f"SELECT * FROM {QUOTE[target](star.name)}").keys()
                ]
        finally:
            src_engine.dispose()
            dst_engine.dispose()
        # Ana, Luis, Juan, «Sin id» y Eva (sin volver a Ana) + Rosa + Self (sin volver a sí mismo)
        assert len(results[CICLO_V][0]) == 7
        if to_key is str:  # 'a' no es un ciclo bajo 'A': la búsqueda en el camino es binaria
            assert len(results[CICLO_CASE_V][1]) == 2
        assert star_columns == ["id", "nombre", "jefe_id"]
        differences = {name: pair for name, pair in results.items() if pair[0] != pair[1]}
        assert not differences, differences
    finally:
        _drop_namespace("oracle", SRC)
        _drop_namespace(target, DST)


# F1 (0.23.0): ORDER SIBLINGS BY. Oracle devuelve las filas en profundidad con los hermanos ordenados; un nombre NULL
# va el último en ASC y el primero en DESC. Se compara en el orden de llegada (PostgreSQL, MySQL, MariaDB); SQL Server no
# admite ORDER BY en una vista, así que ahí solo se comparan las filas.
ARBOL = "zzvw_arbol"
ARBOL_ROWS = [
    (1, "Ana", None),
    (2, "Luis", 1),
    (3, "Eva", 2),
    (4, "Juan", 1),
    (5, "Rosa", None),
    (6, None, 1),
    (7, "Bea", 5),
]
SIBLINGS_VIEWS = {
    "zzvw_arbol_asc": f"SELECT id, nombre, LEVEL AS nivel FROM {ARBOL} START WITH jefe_id IS NULL "
    "CONNECT BY PRIOR id = jefe_id ORDER SIBLINGS BY nombre",
    "zzvw_arbol_desc": f"SELECT id, nombre, LEVEL AS nivel FROM {ARBOL} START WITH jefe_id IS NULL "
    "CONNECT BY PRIOR id = jefe_id ORDER SIBLINGS BY nombre DESC",
    "zzvw_arbol_id": f"SELECT id, LEVEL AS nivel FROM {ARBOL} WHERE id <> 2 START WITH jefe_id IS NULL "
    "CONNECT BY PRIOR id = jefe_id ORDER SIBLINGS BY id DESC",
}


def _rows_in_order(engine: Engine, sql: str) -> list[tuple]:
    with engine.connect() as conn:
        return [tuple(_norm(v) for v in row) for row in conn.exec_driver_sql(sql).fetchall()]


@pytest.mark.parametrize("target", ["postgresql", "mysql", "mariadb", "sqlserver"])
def test_oracle_order_siblings(target: str) -> None:
    _create_namespace("oracle", SRC)
    _create_namespace(target, DST)
    try:
        statements = [f"CREATE TABLE {ARBOL} (id NUMBER(10) PRIMARY KEY, nombre VARCHAR2(20), jefe_id NUMBER(10))"]
        statements += [
            f"INSERT INTO {ARBOL} VALUES ({i}, {'NULL' if n is None else repr(n)}, {'NULL' if j is None else j})"
            for i, n, j in ARBOL_ROWS
        ]
        statements += [f"CREATE VIEW {name} AS {sql}" for name, sql in SIBLINGS_VIEWS.items()]
        _run("oracle", SRC, statements)
        manager = _manager("oracle")
        try:
            plan = MigrationPlanner(
                source_engine="oracle",
                target_engine=target,
                view_strategy="transpile",
                pg_schema=DST if target == "postgresql" else None,
            ).plan(manager, _source_schema("oracle"))
        finally:
            manager.close()
        plan.tables = [t for t in plan.tables if t.original_name.lower() == ARBOL]
        plan.views = [v for v in plan.views if v.original_name.lower() in SIBLINGS_VIEWS]
        assert len(plan.views) == len(SIBLINGS_VIEWS)
        for view in plan.views:
            assert any(w.code == "VIEW_REWRITTEN" for w in view.warnings), view.warnings
            hierarchy = next(w.message for w in view.warnings if w.code == "VIEW_HIERARCHY")
            assert ("no admite ORDER BY" in hierarchy) is (target == "sqlserver"), hierarchy

        target_manager = _manager(target, DST)
        try:
            plan.execute(target_manager)
        finally:
            target_manager.close()
        src_engine, dst_engine = _engine("oracle", SRC), _engine(target, DST)
        try:
            [table] = plan.tables
            columns = [c.name for c in table.columns]
            with dst_engine.begin() as conn:
                conn.execute(
                    Table(table.name, MetaData(), autoload_with=dst_engine).insert(),
                    [dict(zip(columns, row, strict=True)) for row in ARBOL_ROWS],
                )
            differences = {}
            for view in plan.views:
                source_rows = _rows_in_order(src_engine, f"SELECT * FROM {view.original_name}")
                target_rows = _rows_in_order(dst_engine, f"SELECT * FROM {QUOTE[target](view.name)}")
                if target == "sqlserver":
                    source_rows, target_rows = sorted(source_rows, key=str), sorted(target_rows, key=str)
                if source_rows != target_rows:
                    differences[view.original_name] = (source_rows, target_rows)
        finally:
            src_engine.dispose()
            dst_engine.dispose()
        assert not differences, differences
    finally:
        _drop_namespace("oracle", SRC)
        _drop_namespace(target, DST)


# F4 (0.23.0): comentarios de rutinas. Se leen del origen y van al script como ``-- COMMENT:``; no se ejecuta el plan
# (las rutinas se copian tal cual del origen y en otro motor no se crean). Oracle no admite comentarios de rutinas.
ROUTINE_COMMENT = "Rutina ñ 'f4'"
_ROUTINE_COMMENT_SQL = ROUTINE_COMMENT.replace("'", "''")
ROUTINE_WITH_COMMENT = {
    "mysql": [f"CREATE PROCEDURE zzvw_proc() COMMENT '{_ROUTINE_COMMENT_SQL}' BEGIN SELECT 1; END"],
    "mariadb": [f"CREATE PROCEDURE zzvw_proc() COMMENT '{_ROUTINE_COMMENT_SQL}' BEGIN SELECT 1; END"],
    "postgresql": [
        f"CREATE FUNCTION {SRC}.zzvw_proc() RETURNS integer LANGUAGE sql AS 'SELECT 1'",
        f"COMMENT ON FUNCTION {SRC}.zzvw_proc() IS '{_ROUTINE_COMMENT_SQL}'",
    ],
    "sqlserver": [
        "CREATE PROCEDURE zzvw_proc AS SELECT 1",
        f"EXEC sys.sp_addextendedproperty N'MS_Description', N'{_ROUTINE_COMMENT_SQL}', N'SCHEMA', N'dbo', "
        "N'PROCEDURE', N'zzvw_proc'",
    ],
}
ROUTINE_TARGET = {"mysql": "postgresql", "mariadb": "postgresql", "postgresql": "mysql", "sqlserver": "postgresql"}


@pytest.mark.parametrize("source", list(ROUTINE_WITH_COMMENT))
def test_routine_comment_is_read_into_the_script(source: str) -> None:
    _create_namespace(source, SRC)
    try:
        _run(source, SRC, ROUTINE_WITH_COMMENT[source])
        manager = _manager(source)
        try:
            plan = MigrationPlanner(source_engine=source, target_engine=ROUTINE_TARGET[source]).plan(
                manager, _source_schema(source)
            )
        finally:
            manager.close()
        [routine] = [r for r in plan.routines if r.original_name.lower() == "zzvw_proc"]
        assert routine.comment == ROUTINE_COMMENT
        plan.tables, plan.views, plan.routines = [], [], [routine]
        assert any(f"-- COMMENT: {ROUTINE_COMMENT}" in s for s in plan.emit_statements())
    finally:
        _drop_namespace(source, SRC)


# Hotfix R4 (0.23.1): las rutinas no se creaban con execute(). MySQL ↔ MariaDB (el único par en el que el cuerpo vale
# tal cual) las crea y se pueden llamar; en el resto de pares van comentadas en el script y execute() termina bien.
# Funciones también en MySQL: el banco arranca con --log-bin-trust-function-creators=1 (docker-compose.bench.yml); sin
# él, con el binlog activo y sin SUPER, MySQL no deja crear funciones (error 1419). Una función y un procedimiento con el
# mismo nombre (MySQL/MariaDB lo permiten): sus parámetros no se mezclan.
FAMILY_ROUTINES = [
    "CREATE PROCEDURE zzvw_suma(IN a INT, IN b INT, OUT total INT) READS SQL DATA SQL SECURITY INVOKER "
    "COMMENT 'Suma ''a+b''' BEGIN SET total = a + b; END",
    "CREATE FUNCTION zzvw_doble(n INT) RETURNS INT DETERMINISTIC NO SQL COMMENT 'Doble ''x''' RETURN n * 2",
    "CREATE PROCEDURE zzvw_doble(IN texto VARCHAR(20)) BEGIN SELECT texto; END",
]
OTHER_ROUTINES = {
    "postgresql": [f"CREATE FUNCTION {SRC}.zzvw_doble(n integer) RETURNS integer LANGUAGE sql AS 'SELECT n * 2'"],
    "sqlserver": ["CREATE FUNCTION zzvw_doble(@n INT) RETURNS INT AS BEGIN RETURN @n * 2 END"],
    "oracle": ["CREATE OR REPLACE FUNCTION zzvw_doble(n NUMBER) RETURN NUMBER AS BEGIN RETURN n * 2; END;"],
}
ROUTINE_PAIRS = [
    ("mysql", "mariadb"),
    ("mariadb", "mysql"),
    ("postgresql", "mysql"),
    ("sqlserver", "postgresql"),
    ("oracle", "sqlserver"),
]


def _plan_routines(source: str, target: str) -> Any:
    manager = _manager(source)
    try:
        plan = MigrationPlanner(
            source_engine=source, target_engine=target, pg_schema=DST if target == "postgresql" else None
        ).plan(manager, _source_schema(source))
    finally:
        manager.close()
    plan.tables, plan.views = [], []
    plan.routines = [r for r in plan.routines if r.original_name.lower().startswith("zzvw_")]
    return plan


@pytest.mark.parametrize(("source", "target"), ROUTINE_PAIRS, ids=[f"{s}-{t}" for s, t in ROUTINE_PAIRS])
def test_routines_in_execute(source: str, target: str) -> None:
    family = source in ("mysql", "mariadb")
    _create_namespace(source, SRC)
    _create_namespace(target, DST)
    try:
        _run(source, SRC, FAMILY_ROUTINES if family else OTHER_ROUTINES[source])
        plan = _plan_routines(source, target)
        names = sorted((r.name.lower(), r.routine_type) for r in plan.routines)
        expected = (
            [("zzvw_doble", "FUNCTION"), ("zzvw_doble", "PROCEDURE"), ("zzvw_suma", "PROCEDURE")]
            if family
            else [("zzvw_doble", "FUNCTION")]  # Oracle: antes salía con nombre ''
        )
        assert names == expected, names
        target_manager = _manager(target, DST)
        try:
            plan.execute(target_manager)  # antes: error de sintaxis (MySQL/MariaDB sin CREATE, dialecto ajeno)
        finally:
            target_manager.close()
        if family:
            dst_engine = _engine(target, DST)
            try:
                with dst_engine.connect() as conn:
                    conn.exec_driver_sql("CALL zzvw_suma(2, 3, @t)")
                    assert conn.exec_driver_sql("SELECT @t").scalar() == 5
                    assert conn.exec_driver_sql(
                        "SELECT ROUTINE_COMMENT, SECURITY_TYPE, SQL_DATA_ACCESS FROM information_schema.ROUTINES "
                        f"WHERE ROUTINE_SCHEMA = '{DST}' AND ROUTINE_NAME = 'zzvw_suma'"
                    ).one() == ("Suma 'a+b'", "INVOKER", "READS SQL DATA")
                    assert conn.exec_driver_sql("SELECT zzvw_doble(21)").scalar() == 42
                    assert conn.exec_driver_sql("CALL zzvw_doble('hola')").scalar() == "hola"
                    assert conn.exec_driver_sql(
                        "SELECT ROUTINE_COMMENT, IS_DETERMINISTIC, SQL_DATA_ACCESS FROM information_schema.ROUTINES "
                        f"WHERE ROUTINE_SCHEMA = '{DST}' AND ROUTINE_NAME = 'zzvw_doble' AND ROUTINE_TYPE = 'FUNCTION'"
                    ).one() == ("Doble 'x'", "YES", "NO SQL")
            finally:
                dst_engine.dispose()
        else:
            [routine] = plan.routines
            # El cuerpo del origen va comentado en el script y con aviso; execute() no lo envía.
            assert all(line.startswith("--") for line in routine.body.splitlines() if line.strip())
            assert any(w.code == "ROUTINE_PASSTHROUGH" and "no se crea" in w.message for w in routine.warnings)
    finally:
        if source == "oracle":
            _run(
                "oracle",
                None,
                ["BEGIN EXECUTE IMMEDIATE 'DROP FUNCTION zzvw_doble'; EXCEPTION WHEN OTHERS THEN NULL; END;"],
            )
        _drop_namespace(source, SRC)
        _drop_namespace(target, DST)


def test_mariadb_routines_are_recreated_from_the_catalog() -> None:
    """R4: el CREATE reconstruido (parámetros, RETURNS, características, COMMENT) se crea en otra base y funciona.

    Una función y un procedimiento con el mismo nombre (MySQL/MariaDB lo permiten): sus parámetros no se mezclan.
    """
    from util_bbdd.migrate.extractors.mariadb import MariaDBSchemaExtractor

    _create_namespace("mariadb", SRC)
    _create_namespace("mariadb", DST)
    try:
        _run(
            "mariadb",
            SRC,
            [
                "CREATE FUNCTION zzvw_doble(n INT) RETURNS INT DETERMINISTIC NO SQL COMMENT 'Doble ''x''' RETURN n * 2",
                "CREATE PROCEDURE zzvw_doble(IN texto VARCHAR(20)) BEGIN SELECT texto; END",
            ],
        )
        manager = _manager("mariadb")
        try:
            routines = MariaDBSchemaExtractor(manager).extract_routines(SRC)
        finally:
            manager.close()
        _run("mariadb", DST, [r.body for r in routines if r.name == "zzvw_doble"])
        dst_engine = _engine("mariadb", DST)
        try:
            with dst_engine.connect() as conn:
                assert conn.exec_driver_sql("SELECT zzvw_doble(21)").scalar() == 42
                assert conn.exec_driver_sql("CALL zzvw_doble('hola')").scalar() == "hola"
                assert conn.exec_driver_sql(
                    "SELECT ROUTINE_COMMENT, IS_DETERMINISTIC, SQL_DATA_ACCESS FROM information_schema.ROUTINES "
                    f"WHERE ROUTINE_SCHEMA = '{DST}' AND ROUTINE_NAME = 'zzvw_doble' AND ROUTINE_TYPE = 'FUNCTION'"
                ).one() == ("Doble 'x'", "YES", "NO SQL")
        finally:
            dst_engine.dispose()
    finally:
        _drop_namespace("mariadb", SRC)
        _drop_namespace("mariadb", DST)
