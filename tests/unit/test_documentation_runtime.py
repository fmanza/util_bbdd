"""Tests de helpers internos del runtime documental."""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3

from datetime import datetime
from pathlib import Path
from typing import Any, cast

import pytest

from util_bbdd.doc.application.use_cases.documentation_orchestrator import (
    DocumentationBootstrap,
    DocumentationOutputPlanner,
    DocumentationSession,
)
from util_bbdd.doc.database_documentation import DatabaseDocumentation
from util_bbdd.doc.domain.models import DocumentationBootstrapState, DocumentationSettings
from util_bbdd.doc.infrastructure.renderers.registry import build_default_renderer_registry
from util_bbdd.doc.infrastructure.renderers.shared.print_config_manager import PrintConfigManager
from util_bbdd.doc.infrastructure.runtime.headers_runtime import DocumentationHeadersRuntime
from util_bbdd.doc.infrastructure.runtime.metadata_runtime import DocumentationMetadataRuntimeFactory
from util_bbdd.doc.infrastructure.runtime.output_runtime import DocumentationOutputRuntime
from util_bbdd.doc.infrastructure.storage.runtime import StorageInventoryReportService, StorageInventoryRuntime
from util_bbdd.exceptions import DatabaseOperationError, QueryNotFoundError
from util_bbdd.managers import SyncDatabaseManager
from util_bbdd.metadata.model import ColumnMeta, Kind, PrimaryKeyMeta, RoutineMeta, SchemaSnapshot, TableMeta, ViewMeta


def _session(manager: Any, tmp_path: Path, formatos: list[str] | None = None) -> DocumentationSession:
    """Sesión de una generación sobre ``manager`` (lo que hace ``DatabaseDocumentation.generate``)."""
    settings = DocumentationSettings(
        print_config=PrintConfigManager.normalize({}),
        formatos=formatos or ["word"],
        headers_config={"headers": {}},
        headers={},
        table_style="Table Grid",
    )
    state = DocumentationBootstrapState(
        settings=settings,
        directorio_salida=tmp_path,
        fichero_salida=Path("report"),
        tablas=[],
        vistas=[],
        rutinas=[],
        catalog=None,
    )
    return DocumentationSession.from_state(
        state,
        db_manager=cast(Any, manager),
        logger=logging.getLogger(__name__),
        output_policy=DocumentationOutputRuntime(),
        metadata_runtime_factory=DocumentationMetadataRuntimeFactory(),
        storage_report_service=StorageInventoryReportService(),
    )


def test_normalize_output_formats_without_duplicates() -> None:
    output_runtime = DocumentationOutputRuntime()
    assert output_runtime.normalize_output_formats([" WORD ", "html", "word", "", "HTML"]) == ["word", "html"]


def test_get_format_output_dir_creates_execution_root(tmp_path: Path) -> None:
    fichero_salida = Path("nested/report.docx")
    output_runtime = DocumentationOutputRuntime()

    word_dir = output_runtime.get_format_output_dir(tmp_path, fichero_salida, "word")
    html_dir = output_runtime.get_format_output_dir(tmp_path, fichero_salida, "html")

    assert word_dir == tmp_path / "report" / "WORD"
    assert html_dir == tmp_path / "report" / "HTML"
    assert word_dir.is_dir()
    assert html_dir.is_dir()


def test_generate_auto_output_filename_reuses_recent_name_within_batch_window(tmp_path: Path) -> None:
    cache: dict[tuple[str, ...], tuple[float, str]] = {}
    output_runtime = DocumentationOutputRuntime()

    first = output_runtime.generate_auto_output_filename(
        db_type="postgresql",
        database="demo",
        conn_params={},
        output_dir=tmp_path,
        output_cache=cache,
        batch_window_seconds=90,
        current_time=100.0,
        current_datetime=datetime(2026, 4, 1, 10, 0, 0),
    )
    second = output_runtime.generate_auto_output_filename(
        db_type="postgresql",
        database="demo",
        conn_params={},
        output_dir=tmp_path,
        output_cache=cache,
        batch_window_seconds=90,
        current_time=130.0,
        current_datetime=datetime(2026, 4, 1, 10, 1, 0),
    )
    third = output_runtime.generate_auto_output_filename(
        db_type="postgresql",
        database="demo",
        conn_params={},
        output_dir=tmp_path,
        output_cache=cache,
        batch_window_seconds=90,
        current_time=191.0,
        current_datetime=datetime(2026, 4, 1, 10, 2, 0),
    )

    assert first == Path("demo-20260401_100000")
    assert second == first
    assert third == Path("demo-20260401_100200")


@pytest.mark.parametrize(
    ("first", "second", "shared"),
    [
        (
            ("postgresql", "demo", {"host": "a", "port": 5432}),
            ("postgresql", "demo", {"host": "a", "port": 5432}),
            True,
        ),
        (
            ("postgresql", "demo", {"host": "a", "port": 5432}),
            ("postgresql", "demo", {"host": "b", "port": 5432}),
            False,
        ),
        (
            ("postgresql", "demo", {"host": "a", "port": 5432}),
            ("postgresql", "demo", {"host": "a", "port": 5433}),
            False,
        ),
        (("postgresql", "demo", {"host": "a"}), ("mysql", "demo", {"host": "a"}), False),
        (("sqlite", "/datos/a/app.db", {}), ("sqlite", "/datos/b/app.db", {}), False),
    ],
    ids=["mismo_servidor", "otro_host", "otro_puerto", "otro_motor", "sqlite_homonimo"],
)
def test_batch_window_groups_only_the_same_database_of_the_same_server(
    tmp_path: Path,
    first: tuple[str, str, dict[str, Any]],
    second: tuple[str, str, dict[str, Any]],
    shared: bool,
) -> None:
    """util_bbdd_web G2 (4.1.0): dos bases de datos homónimas de servidores distintos no comparten carpeta."""
    cache: dict[tuple[str, ...], tuple[float, str]] = {}
    output_runtime = DocumentationOutputRuntime()
    names = [
        output_runtime.generate_auto_output_filename(
            db_type=db_type,
            database=database,
            conn_params=conn_params,
            output_dir=tmp_path,
            output_cache=cache,
            batch_window_seconds=90,
            current_time=100.0 + index,
            current_datetime=datetime(2026, 4, 1, 10, 0, index),
        )
        for index, (db_type, database, conn_params) in enumerate((first, second))
    ]

    assert (names[0] == names[1]) is shared


def _auto_names(tmp_path: Path, batch_window_seconds: int, count: int) -> list[Path]:
    """``count`` nombres automáticos de la misma base de datos en el mismo segundo (tiempo inyectado)."""
    cache: dict[tuple[str, ...], tuple[float, str]] = {}
    output_runtime = DocumentationOutputRuntime()
    return [
        output_runtime.generate_auto_output_filename(
            db_type="postgresql",
            database="demo",
            conn_params={},
            output_dir=tmp_path,
            output_cache=cache,
            batch_window_seconds=batch_window_seconds,
            current_time=100.0,
            current_datetime=datetime(2026, 4, 1, 10, 0, 0),
        )
        for _ in range(count)
    ]


def test_without_batch_window_each_generation_has_its_own_name_in_the_same_second(tmp_path: Path) -> None:
    """U-8.3 (G2 de util_bbdd_web, 5.0.0): con ventana 0 el nombre no se reutiliza aunque coincida el segundo."""
    assert _auto_names(tmp_path, 0, 3) == [
        Path("demo-20260401_100000"),
        Path("demo-20260401_100000-2"),
        Path("demo-20260401_100000-3"),
    ]


def test_without_batch_window_skips_folders_already_on_disk(tmp_path: Path) -> None:
    (tmp_path / "demo-20260401_100000").mkdir()  # p. ej. de otro proceso
    (tmp_path / "demo-20260401_100000-2").mkdir()

    assert _auto_names(tmp_path, 0, 1) == [Path("demo-20260401_100000-3")]


def test_explicit_batch_window_still_groups_in_the_same_second(tmp_path: Path) -> None:
    assert _auto_names(tmp_path, 90, 2) == [Path("demo-20260401_100000")] * 2


def test_cache_key_never_contains_credentials(tmp_path: Path) -> None:
    cache: dict[tuple[str, ...], tuple[float, str]] = {}
    DocumentationOutputRuntime().generate_auto_output_filename(
        db_type="postgresql",
        database="demo",
        conn_params={"host": "h", "port": 5432, "user": "usuario", "password": "secreto"},
        output_dir=tmp_path,
        output_cache=cache,
        batch_window_seconds=90,
    )

    (key,) = cache
    assert "secreto" not in key
    assert "usuario" not in key


@pytest.mark.parametrize(
    ("db_type", "database", "expected"),
    [
        ("sqlite", ":memory:", "_memory_"),
        ("postgresql", 'a<b>c:d"e|f?g*h', "a_b_c_d_e_f_g_h"),
        ("postgresql", "tab\there", "tab_here"),
    ],
)
def test_generate_auto_output_filename_replaces_characters_invalid_on_windows(
    tmp_path: Path, db_type: str, database: str, expected: str
) -> None:
    """Hotfix 2026-10-11: ``:memory:`` daba la carpeta ``:memory:-<fecha>`` y ``generate()`` fallaba en Windows
    (WinError 123): solo se sustituían espacios y barras."""
    name = DocumentationOutputRuntime().generate_auto_output_filename(
        db_type=db_type,
        database=database,
        conn_params={},
        output_dir=tmp_path,
        output_cache={},
        batch_window_seconds=90,
        current_datetime=datetime(2026, 4, 1, 10, 0, 0),
    )

    assert name == Path(f"{expected}-20260401_100000")
    (tmp_path / name).mkdir()  # creable en cualquier sistema


def test_database_documentation_generates_with_sqlite_memory_without_output_name(tmp_path: Path) -> None:
    """Hotfix 2026-10-11: el caso mínimo de la documentación (SQLite ``:memory:`` sin ``fichero_salida``)."""
    from util_bbdd import SyncDatabaseManager
    from util_bbdd.doc import DatabaseDocumentation

    with SyncDatabaseManager("sqlite", {"database": ":memory:"}, use_pool=False) as manager:
        result = DatabaseDocumentation(db_manager=manager, directorio_salida=tmp_path, formatos=["html"]).generate()

    assert result.outputs["html"].is_dir()
    assert result.outputs["html"].parent.name.startswith("_memory_-")


def test_database_documentation_output_dir_error_is_documentation_render_error(tmp_path: Path) -> None:
    """Hotfix 2026-10-11 (D3.2): un fallo al preparar la carpeta de salida llegaba como ``OSError`` crudo; el contrato
    de ``generate()`` es ``DocumentationRenderError`` con la causa en ``__cause__``."""
    from util_bbdd import SyncDatabaseManager
    from util_bbdd.doc import DatabaseDocumentation
    from util_bbdd.exceptions import DocumentationRenderError

    not_a_dir = tmp_path / "salida.txt"
    not_a_dir.write_text("no soy un directorio", encoding="utf-8")
    with SyncDatabaseManager("sqlite", {"database": ":memory:"}, use_pool=False) as manager:
        doc = DatabaseDocumentation(
            db_manager=manager, directorio_salida=not_a_dir, fichero_salida=Path("demo"), formatos=["html"]
        )
        with pytest.raises(DocumentationRenderError) as exc_info:
            doc.generate()

    assert isinstance(exc_info.value.__cause__, OSError)


def test_resolve_document_output_filename_uses_manager_context_when_missing(tmp_path: Path) -> None:
    cache: dict[tuple[str, ...], tuple[float, str]] = {}
    output_runtime = DocumentationOutputRuntime()

    class _DbManagerWithoutConnParams:
        db_type = "oracle"
        database = "xe"

    resolved = output_runtime.resolve_document_output_filename(
        fichero_salida=None,
        db_manager=cast(Any, _DbManagerWithoutConnParams()),
        output_dir=tmp_path,
        output_cache=cache,
        batch_window_seconds=90,
    )

    assert resolved.name.startswith("xe-")


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("informe v1.2", "informe v1.2"),  # DC-1: lo que va detrás del punto es parte del nombre
        ("ventas.2023-20261225_163807", "ventas.2023-20261225_163807"),  # nombre automático de la base «ventas.2023»
        ("informe.txt", "informe.txt"),
        ("informe v1.2.docx", "informe v1.2"),
        ("carpeta/informe.docx", "informe"),
        ("informe.XLSX", "informe"),
        ("informe.HTML", "informe"),
        ("informe.md", "informe"),
        ("informe", "informe"),
        ("informe.", "informe"),
        ("..", "documentacion"),
        (" ", "documentacion"),
    ],
)
def test_output_name_only_loses_the_extension_of_a_format(given: str, expected: str) -> None:
    output_runtime = DocumentationOutputRuntime()

    assert output_runtime.get_execution_root_name(Path(given)) == expected
    assert output_runtime.get_output_base_filename(Path(given)) == expected


def test_databases_whose_names_differ_after_a_dot_do_not_share_the_output(tmp_path: Path) -> None:
    """DC-1: ``ventas.2023`` y ``ventas.2024`` escribían en ``ventas/`` y la segunda pisaba a la primera."""
    outputs: list[Path] = []
    for year in (2023, 2024):
        db = tmp_path / f"ventas.{year}.db"
        with contextlib.closing(sqlite3.connect(db)) as connection:
            connection.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
        with SyncDatabaseManager("sqlite", {"database": str(db)}, use_pool=False) as manager:
            result = DatabaseDocumentation(manager, tmp_path / "out", formatos=["excel"]).generate()
        outputs.append(result.outputs["excel"])

    assert outputs[0].parent.parent != outputs[1].parent.parent
    for year, output in zip((2023, 2024), outputs, strict=True):
        assert output.is_file()
        assert output.name.startswith(f"ventas.{year}-")
        assert output.suffix == ".xlsx"


def test_documentation_output_planner_builds_ordered_paths(tmp_path: Path) -> None:
    class _ManagerStub:
        db_type = "postgresql"
        database = "demo"
        conn_params: dict[str, Any] = {}

        def get_query_context_database(self) -> str:
            return "demo"

    session = _session(_ManagerStub(), tmp_path, formatos=["word", "excel", "html"])
    plans = DocumentationOutputPlanner(session, build_default_renderer_registry()).build_plans()

    assert [(plan.output_format, plan.output_path) for plan in plans] == [
        ("word", tmp_path / "report" / "WORD" / "report.docx"),
        ("excel", tmp_path / "report" / "EXCEL" / "report.xlsx"),
        ("html", tmp_path / "report" / "HTML"),
    ]
    assert [plan.include_graph_generator for plan in plans] == [True, False, True]


def test_documentation_bootstrap_builds_initial_state(tmp_path: Path) -> None:
    class _DbManager:
        db_type = "postgresql"
        database = "demo"
        conn_params: dict[str, Any] = {}

        def get_schema_metadata(self, schema: str | None = None, *, kinds: Any = ()) -> SchemaSnapshot:
            data = {
                Kind.TABLES: (TableMeta("users", "usuarios"),),
                Kind.VIEWS: (ViewMeta("active_users", "SELECT 1"),),
                Kind.ROUTINES: (RoutineMeta("refresh_users", "PROCEDURE"),),
            }
            return SchemaSnapshot("postgresql", "demo", {k: data.get(k, ()) for k in kinds})

    headers_file = tmp_path / "headers.json"
    headers_file.write_text(
        json.dumps({"headers": {"tables": {"base": ["Nombre", "Propietario"]}}}),
        encoding="utf-8",
    )

    bootstrap = DocumentationBootstrap(
        db_manager=cast(Any, _DbManager()),
        directorio_salida=tmp_path,
        fichero_salida=Path("report"),
        imprimir={"table_style": "Light Grid", "grafo": {"enabled": True}},
        formatos=[" WORD ", "html", "word"],
        headers_file=headers_file,
        output_cache={},
        batch_window_seconds=90,
        print_config_policy=PrintConfigManager(),
        headers_runtime=DocumentationHeadersRuntime(),
        output_policy=DocumentationOutputRuntime(),
    )
    settings = bootstrap.settings()
    state = bootstrap.build(settings)

    assert settings.print_config == PrintConfigManager.normalize(
        {"table_style": "Light Grid", "grafo": {"enabled": True}}
    )
    assert settings.formatos == ["word", "html"]
    assert settings.table_style == "Light Grid"
    assert settings.headers_config["headers"]["tables"]["base"] == ["Nombre", "Propietario"]
    assert settings.headers == {"tables": ["Nombre", "Propietario"]}
    assert state.settings is settings
    assert state.directorio_salida == tmp_path
    assert state.fichero_salida == Path("report")
    # D1: filas neutras desde el snapshot (nombre, comentario[, collation | tipo])
    assert state.tablas == [("users", "usuarios", "")]
    assert state.vistas == [("active_users", "")]
    assert state.rutinas == [("refresh_users", "PROCEDURE", "")]


def test_documentation_session_caches_manager_metadata_calls(tmp_path: Path) -> None:
    class _DbManager:
        db_type = "postgresql"
        database = "demo"
        conn_params: dict[str, Any] = {}

        def __init__(self) -> None:
            self.calls: dict[str, int] = {"get_query_context_database": 0, "get_ddl": 0}
            self.loaded: list[frozenset[Kind]] = []

        def get_query_context_database(self) -> str:
            self.calls["get_query_context_database"] += 1
            return "demo"

        def get_ddl(self, tabla: str) -> str:
            self.calls["get_ddl"] += 1
            return f"DDL {tabla}"

        def get_schema_metadata(self, schema: str | None = None, *, kinds: Any = ()) -> SchemaSnapshot:
            self.loaded.append(frozenset(kinds))
            data = {
                Kind.COLUMNS: (ColumnMeta("users", "users_id", 1, "integer", "integer", False, identity="always"),),
                Kind.PRIMARY_KEYS: (PrimaryKeyMeta("users", "pk_users", ("users_id",)),),
            }
            return SchemaSnapshot("postgresql", "demo", {k: data.get(k, ()) for k in kinds})

    manager = _DbManager()

    session = _session(manager, tmp_path)

    assert session.database == "demo"
    assert session.get_ddl("users") == "DDL users"
    assert session.get_ddl("users") == "DDL users"
    expected_column = ("users_id", "integer", "NO", "", "IDENTITY (ALWAYS)", "")
    assert session.get_columns("users") == [expected_column]
    assert session.get_columns("users") == [expected_column]
    assert session.get_primary_keys("users") == [("users_id",)]
    assert session.get_primary_keys("users") == [("users_id",)]
    assert manager.calls == {"get_query_context_database": 1, "get_ddl": 1}
    # D1: cada tipo de objeto se lee una vez para todo el schema, no por tabla. El DDL, también (9.9.0); aquí no viene y
    # se lee el de la tabla
    assert manager.loaded == [
        frozenset({kind}) for kind in (Kind.TABLE_DDL, Kind.COLUMNS, Kind.IDENTITY, Kind.PRIMARY_KEYS)
    ]


def test_documentation_session_metadata_helpers_delegate_successfully(tmp_path: Path) -> None:
    class _MetadataDbManager:
        db_type = "postgresql"
        database = "demo"
        conn_params: dict[str, Any] = {}

        def get_query_context_database(self) -> str:
            return "demo"

        def get_database_version(self) -> str:
            return "15.2"

        def get_database_charset_collation(self) -> dict[str, str]:
            return {"charset": "UTF8", "collation": "en_US.UTF-8"}

        def get_columns_charset_collation(self, tabla: str) -> list[tuple[str, str | None, str | None]]:
            assert tabla == "users"
            return [("name", "UTF8", "en_US.UTF-8")]

    session = _session(_MetadataDbManager(), tmp_path)

    assert session.get_database_version() == "15.2"
    assert session.get_database_charset_collation() == {"charset": "UTF8", "collation": "en_US.UTF-8"}
    assert session.get_columns_charset_collation("users") == [("name", "UTF8", "en_US.UTF-8")]


def test_documentation_session_metadata_helpers_return_none_on_error(tmp_path: Path) -> None:
    class _BrokenMetadataDbManager:
        db_type = "postgresql"
        database = "demo"
        conn_params: dict[str, Any] = {}

        def get_query_context_database(self) -> str:
            return "demo"

        def get_database_version(self) -> str:
            raise DatabaseOperationError("version boom")

        def get_database_charset_collation(self) -> dict[str, str]:
            raise DatabaseOperationError("charset boom")

        def get_columns_charset_collation(self, _tabla: str) -> list[tuple[str, str | None, str | None]]:
            raise DatabaseOperationError("columns boom")

    session = _session(_BrokenMetadataDbManager(), tmp_path)

    assert session.get_database_version() is None
    assert session.get_database_charset_collation() is None
    assert session.get_columns_charset_collation("users") is None


def test_documentation_session_falls_back_to_schema_context_when_query_context_is_empty(tmp_path: Path) -> None:
    class _SchemaDbManager:
        db_type = "postgresql"
        database = "demo"
        conn_params = {"schema": "analytics"}

        def get_query_context_database(self) -> str:
            return ""

    session = _session(_SchemaDbManager(), tmp_path)

    assert session.database == "analytics"


def test_documentation_session_caches_database_version_calls(tmp_path: Path) -> None:
    class _VersionDbManager:
        db_type = "postgresql"
        database = "demo"
        conn_params: dict[str, Any] = {}

        def __init__(self) -> None:
            self.calls: dict[str, int] = {
                "get_query_context_database": 0,
                "get_database_version": 0,
            }

        def get_query_context_database(self) -> str:
            self.calls["get_query_context_database"] += 1
            return "demo"

        def get_database_version(self) -> str:
            self.calls["get_database_version"] += 1
            return "15.2"

    manager = _VersionDbManager()

    session = _session(manager, tmp_path)

    assert session.get_database_version() == "15.2"
    assert session.get_database_version() == "15.2"
    assert manager.calls == {
        "get_query_context_database": 1,
        "get_database_version": 1,
    }


def test_documentation_session_storage_inventory_report_returns_runtime_output(tmp_path: Path) -> None:
    class _MariadbStorageManager:
        db_type = "mariadb"
        database = "demo"
        conn_params: dict[str, Any] = {}

        def get_query_context_database(self) -> str:
            return "demo"

        def get_storage_rows(self, query_name: str, **kwargs: Any) -> list[tuple[str, str]]:
            if query_name != "temp_storage_variables":
                raise QueryNotFoundError(query_name)
            assert kwargs["schema"] == "demo"
            return [("innodb_temp_data_file_path", "ibtmp1:12M:autoextend:max:5G")]

    session = _session(_MariadbStorageManager(), tmp_path)
    report = session.get_storage_inventory_report()

    assert report["db_type"] == "mariadb"
    assert report["database"] == "demo"
    assert report["total_rows"] == 1
    assert [section["status"] for section in report["sections"]] == ["not_supported", "not_supported", "ok"]
    assert report["sections"][-1]["rows"] == [
        [
            "innodb_temp_data_file_path",
            "ibtmp1",
            "12,00",
            "Si",
            "5120,00",
            "ibtmp1:12M:autoextend:max:5G",
        ]
    ]


def test_storage_inventory_runtime_parses_mariadb_temp_storage_variables() -> None:
    class _MariadbStorageManager:
        db_type = "mariadb"
        conn_params: dict[str, Any] = {}

        def get_storage_rows(self, query_name: str, **kwargs: Any) -> list[tuple[str, str]]:
            if query_name != "temp_storage_variables":
                raise QueryNotFoundError(query_name)
            assert kwargs["schema"] == "demo"
            return [("innodb_temp_data_file_path", "ibtmp1:12M:autoextend:max:5G")]

    runtime = StorageInventoryRuntime(
        db_manager=cast(Any, _MariadbStorageManager()),
        logger=logging.getLogger(__name__),
        db_type="mariadb",
        database="demo",
        print_config={},
    )

    report = runtime.get_storage_inventory_report()

    assert report["db_type"] == "mariadb"
    assert report["database"] == "demo"
    assert report["total_rows"] == 1
    assert report["tablespace"] == ""
    assert [section["status"] for section in report["sections"]] == ["not_supported", "not_supported", "ok"]
    temp_section = report["sections"][-1]
    assert temp_section["headers"] == [
        "Variable",
        "Archivo",
        "Inicial (MB)",
        "Autoextend",
        "Maximo (MB)",
        "Valor bruto",
    ]
    assert temp_section["rows"] == [
        [
            "innodb_temp_data_file_path",
            "ibtmp1",
            "12,00",
            "Si",
            "5120,00",
            "ibtmp1:12M:autoextend:max:5G",
        ]
    ]
    assert temp_section["numeric_columns"] == [2, 4]


def test_storage_inventory_runtime_unregistered_engine_adds_fallback_notice(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """DOC-03 (AUDIT_CODE 2026-09-22): un motor sin inventario propio (HSQLDB, sin consultas de almacenamiento)
    debe advertir explícitamente que usa el fallback genérico, no caer en silencio."""

    class _UnregisteredEngineManager:
        db_type = "hsqldb"
        conn_params: dict[str, Any] = {}

        def get_storage_rows(self, query_name: str, **kwargs: Any) -> list[tuple[str, str]]:
            raise QueryNotFoundError(query_name)

    runtime = StorageInventoryRuntime(
        db_manager=cast(Any, _UnregisteredEngineManager()),
        logger=logging.getLogger(__name__),
        db_type="hsqldb",
        database="demo",
        print_config={},
    )

    with caplog.at_level(logging.WARNING):
        report = runtime.get_storage_inventory_report()

    notice_sections = [s for s in report["sections"] if s["query"] == "generic_storage_fallback_notice"]
    assert len(notice_sections) == 1
    assert notice_sections[0]["status"] == "not_supported"
    assert "fallback genérico" in notice_sections[0]["message"]
    assert any("hsqldb" in message.lower() and "genérico" in message.lower() for message in caplog.messages)
    assert [s["status"] for s in report["sections"][1:]] == ["not_supported", "not_supported"]


def test_storage_inventory_runtime_registered_engine_has_no_fallback_notice() -> None:
    """DOC-03 (AUDIT_CODE 2026-09-22): un motor con estrategia dedicada (mariadb)
    no debe generar la sección de aviso de fallback genérico."""

    class _MariadbStorageManager:
        db_type = "mariadb"
        conn_params: dict[str, Any] = {}

        def get_storage_rows(self, query_name: str, **kwargs: Any) -> list[tuple[str, str]]:
            raise QueryNotFoundError(query_name)

    runtime = StorageInventoryRuntime(
        db_manager=cast(Any, _MariadbStorageManager()),
        logger=logging.getLogger(__name__),
        db_type="mariadb",
        database="demo",
        print_config={},
    )

    report = runtime.get_storage_inventory_report()

    assert not any(s["query"] == "generic_storage_fallback_notice" for s in report["sections"])


def test_normalize_output_formats_rejects_invalid_values() -> None:
    output_runtime = DocumentationOutputRuntime()
    with pytest.raises(ValueError, match="Formato no soportado"):
        output_runtime.normalize_output_formats(["pdf"])
