"""Tests unitarios para PKSequenceSyncer y PKSyncResult."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from sqlalchemy import create_engine
from sqlalchemy.sql.elements import TextClause

from util_bbdd.bulk._models import PKSyncResult
from util_bbdd.bulk._support import pk_sync
from util_bbdd.bulk._support.pk_sync import PKSequenceSyncer, _get_identity_pk_cols

# ---------------------------------------------------------------------------
# Helpers de construcción de mocks
# ---------------------------------------------------------------------------


def _make_engine(dialect_name: str) -> MagicMock:
    engine = MagicMock()
    engine.dialect.name = dialect_name
    engine.dialect.identifier_preparer.quote.side_effect = lambda name: name
    conn = MagicMock()
    conn.__enter__ = MagicMock(return_value=conn)
    conn.__exit__ = MagicMock(return_value=False)
    engine.connect.return_value = conn
    return engine


def _make_col(name: str, *, autoincrement: bool = False, identity=None) -> MagicMock:
    col = MagicMock()
    col.name = name
    col.autoincrement = autoincrement
    col.identity = identity
    return col


def _make_table(name: str, pk_cols: list, schema: str | None = None) -> MagicMock:
    table = MagicMock()
    table.name = name
    table.schema = schema
    table.primary_key.columns = pk_cols
    return table


def _make_identity(always: bool = False) -> MagicMock:
    identity = MagicMock()
    identity.always = always
    return identity


def _text_sql_calls(conn: MagicMock) -> list[str]:
    """Extrae el SQL de las llamadas conn.execute(text(...)).

    Filtra sólo los argumentos que son TextClause (DDL/DML literales);
    ignora select() y otros objetos compilados.
    """
    result = []
    for c in conn.execute.call_args_list:
        if c.args and isinstance(c.args[0], TextClause):
            result.append(str(c.args[0]))
    return result


# ---------------------------------------------------------------------------
# PKSyncResult
# ---------------------------------------------------------------------------


class TestPKSyncResult:
    def test_defaults(self):
        r = PKSyncResult(
            table_name="users",
            column_name="id",
            engine_dialect="postgresql",
            max_value=42,
            status="synced",
        )
        assert r.error_msg == ""
        assert r.max_value == 42
        assert r.status == "synced"

    def test_no_rows_status(self):
        r = PKSyncResult(
            table_name="t",
            column_name="id",
            engine_dialect="mssql",
            max_value=None,
            status="no_rows",
        )
        assert r.max_value is None

    def test_error_status(self):
        r = PKSyncResult(
            table_name="t",
            column_name="id",
            engine_dialect="oracle",
            max_value=None,
            status="error",
            error_msg="ORA-00942",
        )
        assert "ORA-00942" in r.error_msg


# ---------------------------------------------------------------------------
# _get_identity_pk_cols
# ---------------------------------------------------------------------------


class TestGetIdentityPkCols:
    def test_returns_autoincrement_col(self):
        col = _make_col("id", autoincrement=True)
        natural = _make_col("code", autoincrement=False)
        table = _make_table("t", [col, natural])
        result = _get_identity_pk_cols(table)
        assert result == [col]

    def test_returns_identity_col(self):
        identity = _make_identity()
        col = _make_col("id", identity=identity)
        table = _make_table("t", [col])
        result = _get_identity_pk_cols(table)
        assert result == [col]

    def test_empty_when_no_identity(self):
        col = _make_col("code", autoincrement=False)
        table = _make_table("t", [col])
        assert _get_identity_pk_cols(table) == []

    def test_empty_table_pk(self):
        table = _make_table("t", [])
        assert _get_identity_pk_cols(table) == []


# ---------------------------------------------------------------------------
# PKSequenceSyncer — dialecto no soportado
# ---------------------------------------------------------------------------


class TestUnsupportedDialect:
    def test_sync_table_returns_unsupported(self):
        engine = _make_engine("sqlite")
        col = _make_col("id", autoincrement=True)
        table = _make_table("t", [col])
        syncer = PKSequenceSyncer(engine)
        results = syncer.sync_table(table)
        assert len(results) == 1
        assert results[0].status == "unsupported"
        assert "sqlite" in results[0].error_msg

    def test_sync_table_no_identity_cols_returns_empty(self):
        engine = _make_engine("sqlite")
        col = _make_col("code", autoincrement=False)
        table = _make_table("t", [col])
        syncer = PKSequenceSyncer(engine)
        assert syncer.sync_table(table) == []


# ---------------------------------------------------------------------------
# PostgreSQL
# ---------------------------------------------------------------------------


class TestPostgreSQL:
    def _make_pg_engine(self) -> MagicMock:
        return _make_engine("postgresql")

    @pytest.fixture(autouse=True)
    def _new_sequence(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(pk_sync.facts, "sequence_next_value", lambda *_: 1)

    def test_synced_with_rows(self):
        engine = self._make_pg_engine()
        conn = engine.connect.return_value
        # Llamadas a .scalar() en orden: pg_get_serial_sequence → seq name, MAX → 99
        conn.execute.return_value.scalar.side_effect = ["public.users_id_seq", 99]

        col = _make_col("id", identity=_make_identity())
        table = _make_table("users", [col], schema="public")

        syncer = PKSequenceSyncer(engine, schema="public")
        results = syncer.sync_table(table)

        assert len(results) == 1
        r = results[0]
        assert r.status == "synced"
        assert r.max_value == 99
        assert r.column_name == "id"

        # Verificar que se llamó setval con is_called=true
        sql_calls = _text_sql_calls(conn)
        assert any("setval" in s and "true" in s for s in sql_calls)

    @pytest.mark.parametrize(("next_value", "moves"), [(1, True), (99, True), (100, False), (500, False)])
    def test_only_moves_forward(self, monkeypatch: pytest.MonkeyPatch, next_value: int, moves: bool):
        """B-9: con ids borrados por encima del máximo, el contador no retrocede y no se repiten."""
        engine = self._make_pg_engine()
        conn = engine.connect.return_value
        conn.execute.return_value.scalar.side_effect = ["public.users_id_seq", 99]
        monkeypatch.setattr(pk_sync.facts, "sequence_next_value", lambda *_: next_value)

        results = PKSequenceSyncer(engine).sync_table(_make_table("users", [_make_col("id", autoincrement=True)]))

        assert results[0].status == "synced"
        assert any("setval" in s for s in _text_sql_calls(conn)) is moves

    @pytest.mark.parametrize("allow_rewind", [False, True])
    def test_no_rows_empty_table(self, allow_rewind: bool):
        engine = self._make_pg_engine()
        conn = engine.connect.return_value
        conn.execute.return_value.scalar.side_effect = ["public.orders_id_seq", None]

        col = _make_col("id", autoincrement=True)
        table = _make_table("orders", [col], schema="public")

        syncer = PKSequenceSyncer(engine, allow_rewind=allow_rewind)
        results = syncer.sync_table(table)

        assert results[0].status == "no_rows"
        assert results[0].max_value is None
        # La tabla vacía solo vuelve a su valor inicial con allow_rewind (9.5.0; antes, siempre)
        sql_calls = _text_sql_calls(conn)
        assert ("ALTER SEQUENCE public.orders_id_seq RESTART" in sql_calls) is allow_rewind

    def test_skipped_when_no_sequence(self):
        engine = self._make_pg_engine()
        conn = engine.connect.return_value
        conn.execute.return_value.scalar.return_value = None

        col = _make_col("id", autoincrement=True)
        table = _make_table("t", [col])

        syncer = PKSequenceSyncer(engine)
        results = syncer.sync_table(table)

        assert results[0].status == "skipped"

    def test_error_is_captured(self):
        from sqlalchemy.exc import OperationalError

        engine = self._make_pg_engine()
        conn = engine.connect.return_value
        conn.execute.side_effect = OperationalError("stmt", {}, RuntimeError("permission denied"))

        col = _make_col("id", autoincrement=True)
        table = _make_table("t", [col])

        syncer = PKSequenceSyncer(engine)
        results = syncer.sync_table(table)

        assert results[0].status == "error"
        assert results[0].error_msg != ""


# ---------------------------------------------------------------------------
# SQL Server
# ---------------------------------------------------------------------------


class TestSQLServer:
    def _make_mssql_engine(self) -> MagicMock:
        return _make_engine("mssql")

    @pytest.fixture(autouse=True)
    def _new_counter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(pk_sync.facts, "identity_last_value", lambda *_: (None, 0))

    def test_synced_with_rows(self):
        engine = self._make_mssql_engine()
        conn = engine.connect.return_value
        conn.execute.return_value.scalar.return_value = 500

        col = _make_col("id", identity=_make_identity())
        table = _make_table("orders", [col], schema="dbo")

        syncer = PKSequenceSyncer(engine, schema="dbo")
        results = syncer.sync_table(table)

        assert results[0].status == "synced"
        assert results[0].max_value == 500

        sql_calls = _text_sql_calls(conn)
        assert any("RESEED" in s and "500" in s for s in sql_calls)

    @pytest.mark.parametrize(("last_value", "moves"), [(None, True), (10, True), (500, False), (900, False)])
    def test_only_moves_forward(self, monkeypatch: pytest.MonkeyPatch, last_value: int | None, moves: bool):
        engine = self._make_mssql_engine()
        conn = engine.connect.return_value
        conn.execute.return_value.scalar.return_value = 500
        monkeypatch.setattr(pk_sync.facts, "identity_last_value", lambda *_: (last_value, 0))

        PKSequenceSyncer(engine).sync_table(_make_table("t", [_make_col("id", identity=_make_identity())]))

        assert any("RESEED, 500" in s for s in _text_sql_calls(conn)) is moves

    @pytest.mark.parametrize(
        ("allow_rewind", "last_value", "reseeds"), [(False, 15, False), (True, 15, True), (True, None, False)]
    )
    def test_no_rows(self, monkeypatch: pytest.MonkeyPatch, allow_rewind: bool, last_value: int | None, reseeds: bool):
        monkeypatch.setattr(pk_sync.facts, "identity_last_value", lambda *_: (last_value, 0))
        engine = self._make_mssql_engine()
        conn = engine.connect.return_value
        conn.execute.return_value.scalar.return_value = None

        col = _make_col("id", identity=_make_identity())
        table = _make_table("t", [col])

        syncer = PKSequenceSyncer(engine, allow_rewind=allow_rewind)
        results = syncer.sync_table(table)

        assert results[0].status == "no_rows"
        sql_calls = _text_sql_calls(conn)
        assert any("RESEED" in s and ", 0" in s for s in sql_calls) is reseeds

    def test_skipped_when_no_identity_property(self):
        engine = self._make_mssql_engine()

        # autoincrement=True pero sin propiedad identity declarativa
        col = _make_col("id", autoincrement=True, identity=None)
        table = _make_table("t", [col])

        syncer = PKSequenceSyncer(engine)
        results = syncer.sync_table(table)

        assert results[0].status == "skipped"


class TestSQLServerTableRefQuoting:
    """BLK-06: DBCC CHECKIDENT debe citar table/schema igual que _sync_mariadb.

    A diferencia del resto de tests de esta clase (que mockean
    ``identifier_preparer.quote`` como passthrough), aquí se usa el
    ``identifier_preparer`` real del dialecto ``mssql`` de SQLAlchemy para
    verificar el bracket-quoting (``[nombre]``) efectivo.
    """

    @pytest.fixture(autouse=True)
    def _used_counter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(pk_sync.facts, "identity_last_value", lambda *_: (3, 0))

    @staticmethod
    def _make_mssql_engine_real_quoting() -> MagicMock:
        from sqlalchemy.dialects import mssql

        engine = MagicMock()
        engine.dialect.name = "mssql"
        engine.dialect.identifier_preparer = mssql.dialect().identifier_preparer
        conn = MagicMock()
        conn.__enter__ = MagicMock(return_value=conn)
        conn.__exit__ = MagicMock(return_value=False)
        engine.connect.return_value = conn
        return engine

    def test_reserved_word_table_name_is_bracket_quoted(self):
        engine = self._make_mssql_engine_real_quoting()
        conn = engine.connect.return_value
        conn.execute.return_value.scalar.return_value = 5

        col = _make_col("id", identity=_make_identity())
        table = _make_table("order", [col], schema="dbo")

        syncer = PKSequenceSyncer(engine, schema="dbo")
        results = syncer.sync_table(table)

        assert results[0].status == "synced"
        sql_calls = _text_sql_calls(conn)
        assert any("DBCC CHECKIDENT ('dbo.[order]', RESEED, 5)" in s for s in sql_calls)

    def test_embedded_single_quote_in_table_name_is_escaped(self):
        """Un nombre de tabla con comilla simple no debe romper el literal DBCC."""
        engine = self._make_mssql_engine_real_quoting()
        conn = engine.connect.return_value
        conn.execute.return_value.scalar.return_value = None

        col = _make_col("id", identity=_make_identity())
        table = _make_table("weird'table", [col])

        syncer = PKSequenceSyncer(engine, allow_rewind=True)
        results = syncer.sync_table(table)

        assert results[0].status == "no_rows"
        sql_calls = _text_sql_calls(conn)
        # [weird'table] cita la comilla simple sin escapar (los corchetes no la necesitan),
        # pero al embeber ese identificador en el literal DBCC ('...') la comilla debe
        # duplicarse para no romper el literal ni dejarlo sin cerrar.
        assert any("DBCC CHECKIDENT ('[weird''table]', RESEED, 0)" in s for s in sql_calls)


# ---------------------------------------------------------------------------
# MariaDB / MySQL
# ---------------------------------------------------------------------------


class TestMariaDB:
    @pytest.fixture(autouse=True)
    def _counter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(pk_sync.facts, "auto_increment_value", lambda *_: 1)

    @pytest.mark.parametrize(("current", "moves"), [(200, True), (201, False), (900, False)])
    def test_only_moves_forward(self, monkeypatch: pytest.MonkeyPatch, current: int, moves: bool):
        monkeypatch.setattr(pk_sync.facts, "auto_increment_value", lambda *_: current)
        engine = _make_engine("mysql")
        conn = engine.connect.return_value
        conn.execute.return_value.scalar.return_value = 200

        PKSequenceSyncer(engine).sync_table(_make_table("t", [_make_col("id", autoincrement=True)]))

        assert any("AUTO_INCREMENT = 201" in s for s in _text_sql_calls(conn)) is moves

    @pytest.mark.parametrize("dialect", ["mariadb", "mysql"])
    def test_synced_with_rows(self, dialect):
        engine = _make_engine(dialect)
        conn = engine.connect.return_value
        conn.execute.return_value.scalar.return_value = 200

        col = _make_col("id", autoincrement=True)
        table = _make_table("products", [col])

        syncer = PKSequenceSyncer(engine)
        results = syncer.sync_table(table)

        assert results[0].status == "synced"
        assert results[0].max_value == 200

        sql_calls = _text_sql_calls(conn)
        assert any("AUTO_INCREMENT" in s and "201" in s for s in sql_calls)

    @pytest.mark.parametrize("allow_rewind", [False, True])
    @pytest.mark.parametrize("dialect", ["mariadb", "mysql"])
    def test_no_rows(self, dialect, allow_rewind: bool):
        engine = _make_engine(dialect)
        conn = engine.connect.return_value
        conn.execute.return_value.scalar.return_value = None

        col = _make_col("id", autoincrement=True)
        table = _make_table("t", [col])

        syncer = PKSequenceSyncer(engine, allow_rewind=allow_rewind)
        results = syncer.sync_table(table)

        assert results[0].status == "no_rows"
        assert results[0].max_value is None
        sql_calls = _text_sql_calls(conn)
        assert any("AUTO_INCREMENT" in s and "= 1" in s for s in sql_calls) is allow_rewind


# ---------------------------------------------------------------------------
# Oracle >= 12c
# ---------------------------------------------------------------------------


class TestOracle:
    # La secuencia de una identity (ISEQ$$_n) no admite ALTER SEQUENCE (ORA-32793, hallazgo 9 de la auditoría de bulk
    # 2026-09-24): se modifica la identity con ALTER TABLE … MODIFY, conservando su tipo de generación. El catálogo
    # devuelve (generation_type, default_on_null).
    def _make_oracle_engine(self) -> MagicMock:
        engine = _make_engine("oracle")
        engine.dialect.denormalize_name.side_effect = lambda name: name.upper()
        return engine

    @pytest.fixture(autouse=True)
    def _bound(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(pk_sync.facts, "identity_sequence_bound", lambda *_: 1)

    @pytest.mark.parametrize(("bound", "expected"), [(1, 51), (900, 900), (None, 51)])
    def test_only_moves_forward(self, monkeypatch: pytest.MonkeyPatch, bound: int | None, expected: int):
        monkeypatch.setattr(pk_sync.facts, "identity_sequence_bound", lambda *_: bound)
        engine = self._make_oracle_engine()
        conn = engine.connect.return_value
        conn.execute.return_value.fetchone.return_value = ("ALWAYS", "NO")
        conn.execute.return_value.scalar.return_value = 50

        PKSequenceSyncer(engine).sync_table(_make_table("t", [_make_col("id", identity=_make_identity())]))

        assert any(f"(START WITH {expected})" in s for s in _text_sql_calls(conn))

    def test_synced_12c_with_schema(self):
        engine = self._make_oracle_engine()
        conn = engine.connect.return_value

        # fetchone devuelve la fila del catálogo; scalar devuelve MAX
        conn.execute.return_value.fetchone.return_value = ("BY DEFAULT", "NO")
        conn.execute.return_value.scalar.return_value = 1000

        col = _make_col("id", identity=_make_identity(always=False))
        table = _make_table("employees", [col], schema="HR")

        syncer = PKSequenceSyncer(engine, schema="HR")
        results = syncer.sync_table(table)

        assert results[0].status == "synced"
        assert results[0].max_value == 1000

        sql_calls = _text_sql_calls(conn)
        assert "ALTER TABLE HR.employees MODIFY (id GENERATED BY DEFAULT AS IDENTITY (START WITH 1001))" in sql_calls
        assert not any("ALTER SEQUENCE" in s for s in sql_calls)

    @pytest.mark.parametrize(
        ("catalog_row", "generated"),
        [(("ALWAYS", "NO"), "ALWAYS"), (("BY DEFAULT", "YES"), "BY DEFAULT ON NULL")],
    )
    def test_keeps_generation_type(self, catalog_row: tuple[str, str], generated: str):
        engine = self._make_oracle_engine()
        conn = engine.connect.return_value
        conn.execute.return_value.fetchone.return_value = catalog_row
        conn.execute.return_value.scalar.return_value = 7

        table = _make_table("t", [_make_col("id", identity=_make_identity())])
        PKSequenceSyncer(engine).sync_table(table)

        assert f"ALTER TABLE t MODIFY (id GENERATED {generated} AS IDENTITY (START WITH 8))" in _text_sql_calls(conn)

    def test_synced_12c_no_schema_uses_user_view(self):
        engine = self._make_oracle_engine()
        conn = engine.connect.return_value

        conn.execute.return_value.fetchone.return_value = ("BY DEFAULT", "NO")
        conn.execute.return_value.scalar.return_value = 50

        col = _make_col("id", identity=_make_identity())
        table = _make_table("orders", [col], schema=None)

        syncer = PKSequenceSyncer(engine)
        results = syncer.sync_table(table)

        assert results[0].status == "synced"
        # Verificar que se usó user_tab_identity_cols (sin schema → USER view)
        sql_calls = _text_sql_calls(conn)
        assert any("user_tab_identity_cols" in s.lower() for s in sql_calls)

    def test_unsupported_pre_12c_no_identity_attr(self):
        engine = self._make_oracle_engine()

        # Oracle pre-12c: autoincrement=True pero identity=None
        col = _make_col("id", autoincrement=True, identity=None)
        table = _make_table("t", [col])

        syncer = PKSequenceSyncer(engine)
        results = syncer.sync_table(table)

        assert results[0].status == "unsupported"
        assert "pre-12c" in results[0].error_msg.lower()

    def test_unsupported_sequence_not_found_in_catalog(self):
        engine = self._make_oracle_engine()
        conn = engine.connect.return_value
        conn.execute.return_value.fetchone.return_value = None

        col = _make_col("id", identity=_make_identity())
        table = _make_table("t", [col])

        syncer = PKSequenceSyncer(engine)
        results = syncer.sync_table(table)

        assert results[0].status == "unsupported"
        assert "not found" in results[0].error_msg.lower()

    @pytest.mark.parametrize("allow_rewind", [False, True])
    def test_no_rows(self, allow_rewind: bool):
        engine = self._make_oracle_engine()
        conn = engine.connect.return_value

        conn.execute.return_value.fetchone.return_value = ("BY DEFAULT", "NO")
        conn.execute.return_value.scalar.return_value = None  # tabla vacía

        col = _make_col("id", identity=_make_identity())
        table = _make_table("t", [col])

        syncer = PKSequenceSyncer(engine, allow_rewind=allow_rewind)
        results = syncer.sync_table(table)

        assert results[0].status == "no_rows"
        assert results[0].max_value is None
        sql_calls = _text_sql_calls(conn)
        assert any("AS IDENTITY (START WITH 1)" in s for s in sql_calls) is allow_rewind


# ---------------------------------------------------------------------------
# sync_all
# ---------------------------------------------------------------------------


class TestSyncAll:
    @pytest.fixture(autouse=True)
    def _new_sequences(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(pk_sync.facts, "sequence_next_value", lambda *_: 1)

    def test_aggregates_results_from_all_tables(self):
        engine = _make_engine("postgresql")
        conn = engine.connect.return_value
        # Dos tablas: cada sync_table abre su propio with engine.connect() as conn
        # Ambas comparten el mismo mock conn. side_effect consume en orden.
        conn.execute.return_value.scalar.side_effect = [
            "seq_a",
            10,  # tabla a: pg_get_serial_sequence → seq, MAX → 10
            "seq_b",
            20,  # tabla b: pg_get_serial_sequence → seq, MAX → 20
        ]

        col_a = _make_col("id", autoincrement=True)
        col_b = _make_col("id", autoincrement=True)
        table_a = _make_table("a", [col_a])
        table_b = _make_table("b", [col_b])

        syncer = PKSequenceSyncer(engine)
        results = syncer.sync_all([table_a, table_b])

        assert len(results) == 2
        assert all(r.status == "synced" for r in results)
        assert {r.table_name for r in results} == {"a", "b"}

    def test_empty_table_list_returns_empty(self):
        engine = _make_engine("postgresql")
        syncer = PKSequenceSyncer(engine)
        assert syncer.sync_all([]) == []

    def test_table_without_identity_cols_not_in_results(self):
        engine = _make_engine("postgresql")
        natural_pk = _make_col("code", autoincrement=False)
        table = _make_table("lookup", [natural_pk])

        syncer = PKSequenceSyncer(engine)
        assert syncer.sync_all([table]) == []


def test_sync_inside_a_session_warns_that_it_does_not_see_pending_rows(caplog: pytest.LogCaptureFixture) -> None:
    """Usa otra conexión: dentro de ``bulk_session()`` el contador puede quedar por detrás (11.2.0)."""
    from sqlalchemy.pool import StaticPool

    from util_bbdd.bulk import BulkCrud

    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    crud = BulkCrud(engine)

    crud.sync_pk_sequences(["t"])
    assert "bulk_session" not in caplog.text
    with crud.bulk_session():
        crud.sync_pk_sequences(["t"])
    assert "no ve las filas sin confirmar" in caplog.text
