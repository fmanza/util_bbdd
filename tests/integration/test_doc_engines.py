"""Documentación en los cuatro formatos contra cada motor: DDL, ``CHECK``, triggers, secuencias y alcance (9.9.0)."""

from __future__ import annotations

import re

from pathlib import Path
from typing import Any

import pytest

from tests.integration.metadata.test_table_ddl_roundtrip import _MY_TRIGGER, _SEQUENCE, _TRIGGER, _extras
from tests.integration.test_comparar_roundtrip import MY, A, Bench, _bench, _schema  # noqa: F401  (_bench: fixture)
from tests.unit.test_doc_schema_sections import _texts
from util_bbdd import SyncDatabaseManager
from util_bbdd.doc import DatabaseDocumentation

pytestmark = pytest.mark.integration

_MATVIEW = {
    "postgresql": ["CREATE MATERIALIZED VIEW mv AS SELECT 1 AS uno", "CREATE TYPE color AS ENUM ('a', 'b')"],
}


@pytest.fixture
def bench(_bench: Bench) -> Bench:  # noqa: F811
    _bench.reset()
    return _bench


def _manager(bench: Bench) -> SyncDatabaseManager:
    url = bench.sides[A].url
    params: dict[str, Any] = {
        "host": url.host, "port": url.port, "user": url.username, "password": url.password, "database": url.database,
    }  # fmt: skip
    if bench.engine == "oracle":
        params["service_name"] = url.query.get("service_name") or params["database"]
        del params["database"]
    if bench.engine == "sqlserver":
        params["driver"] = "pymssql"
    return SyncDatabaseManager(db_type=bench.engine, conn_params=params)


def test_documents_say_what_there_is(bench: Bench, tmp_path: Path) -> None:
    engine = bench.engine
    if engine == "oracle":
        with bench.admin.connect() as conn:
            conn.exec_driver_sql(f"GRANT CREATE TRIGGER TO {A}")
    bench.run(A, [*_schema(engine, source=True), *_extras(engine), *_TRIGGER.get(engine, _MY_TRIGGER)])
    bench.run(A, _MATVIEW.get(engine, []))
    if engine != "mysql":
        bench.run(A, [_SEQUENCE])
    manager = _manager(bench)
    try:
        DatabaseDocumentation(
            manager,
            tmp_path / "out",
            fichero_salida=Path("doc"),
            imprimir={
                "tablas": dict.fromkeys(("imprimir_tablas", "ddl", "columnas", "pk", "fk", "unicas", "indices"), True),
                "vistas": {"imprimir_vistas": True, "ddl": True, "columnas": True},
                "triggers": {"cuerpo": True},
            },
            formatos=["word", "excel", "html", "markdown"],
            schema=A if engine == "postgresql" else None,
        ).generate()
    finally:
        manager.close()

    for name, text in _texts(tmp_path / "out").items():
        where = f"{engine} {name}"
        assert not re.search(r"No se pudo (leer|comprobar|obtener)", text), where
        assert "Restricciones CHECK" in text, where
        assert "Qué no incluye este documento" in text, where
        assert "trg" in text.lower(), where
        assert ("sq_uno" in text.lower()) is (engine != "mysql"), where
        if engine in ("postgresql", "sqlserver"):
            assert "Reconstruido desde el catálogo" in text, where
        if engine == "postgresql":
            assert "Tipos enumerados" in text, where
            assert "Vista materializada" in text, where
