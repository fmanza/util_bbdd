"""Tests para MariaDBToOracleTransformer."""

from __future__ import annotations

from util_bbdd.migrate.ir.models import (
    CanonicalColumn,
    CanonicalFK,
    CanonicalIndex,
    CanonicalTable,
    CanonicalView,
)
from util_bbdd.migrate.transformers.mariadb_to_oracle import MariaDBToOracleTransformer


def _col(
    name: str = "COL",
    mariadb_type: str = "VARCHAR",
    nullable: bool = True,
    default: str | None = None,
    char_length: int | None = 255,
    precision: int | None = None,
    scale: int | None = None,
    auto_increment: bool = False,
    is_primary_key: bool = False,
) -> CanonicalColumn:
    return CanonicalColumn(
        name=name,
        original_name=name,
        source_type=mariadb_type,  # campo histórico = tipo fuente MariaDB
        target_type="",
        nullable=nullable,
        default=default,
        comment="",
        ordinal=1,
        char_length=char_length,
        precision=precision,
        scale=scale,
        auto_increment=auto_increment,
        is_primary_key=is_primary_key,
    )


def _table(
    name: str = "MY_TABLE",
    columns: list[CanonicalColumn] | None = None,
    pk: list[str] | None = None,
    fks: list[CanonicalFK] | None = None,
    indexes: list[CanonicalIndex] | None = None,
) -> CanonicalTable:
    return CanonicalTable(
        name=name,
        original_name=name,
        schema="TEST",
        columns=columns or [],
        primary_key=pk or [],
        indexes=indexes or [],
        foreign_keys=fks or [],
        comment="",
        warnings=[],
    )


class TestColumnTypeMappingOracle:
    def setup_method(self) -> None:
        self.t = MariaDBToOracleTransformer()

    def test_int_maps_to_number10(self) -> None:
        col = _col(mariadb_type="INT", char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "NUMBER(10,0)"

    def test_bigint_maps_to_number19(self) -> None:
        col = _col(mariadb_type="BIGINT", char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "NUMBER(19,0)"

    def test_varchar_maps_to_varchar2_with_length(self) -> None:
        col = _col(mariadb_type="VARCHAR", char_length=200)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "VARCHAR2(200 CHAR)"

    def test_varchar_over_4000_maps_to_clob(self) -> None:
        col = _col(mariadb_type="VARCHAR", char_length=5000)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "CLOB"

    def test_char_maps_to_char_with_length(self) -> None:
        col = _col(mariadb_type="CHAR", char_length=10)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "CHAR(10)"

    def test_text_maps_to_clob(self) -> None:
        col = _col(mariadb_type="TEXT", char_length=65535)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "CLOB"

    def test_decimal_maps_to_number_with_ps(self) -> None:
        col = _col(mariadb_type="DECIMAL", precision=10, scale=2, char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "NUMBER(10,2)"

    def test_datetime_maps_to_date(self) -> None:
        col = _col(mariadb_type="DATETIME", char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "DATE"

    def test_timestamp_maps_to_timestamp_with_warning(self) -> None:
        col = _col(mariadb_type="TIMESTAMP", char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "TIMESTAMP"
        assert any(w.severity == "WARNING" for w in result.columns[0].warnings)

    def test_blob_maps_to_blob(self) -> None:
        col = _col(mariadb_type="BLOB", char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "BLOB"

    def test_bool_maps_to_number1(self) -> None:
        col = _col(mariadb_type="BOOL", char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "NUMBER(1,0)"

    def test_tinytext_maps_to_varchar2_255(self) -> None:
        col = _col(mariadb_type="TINYTEXT", char_length=255)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "VARCHAR2(255 CHAR)"

    def test_binary_maps_to_raw_with_length(self) -> None:
        col = _col(mariadb_type="BINARY", char_length=16)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "RAW(16)"

    def test_varbinary_within_2000_maps_to_raw(self) -> None:
        col = _col(mariadb_type="VARBINARY", char_length=500)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "RAW(500)"

    def test_varbinary_over_2000_maps_to_blob(self) -> None:
        col = _col(mariadb_type="VARBINARY", char_length=3000)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "BLOB"

    def test_bit1_maps_to_number1(self) -> None:
        col = _col(mariadb_type="BIT", precision=1, char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "NUMBER(1,0)"

    def test_bit8_maps_to_char8(self) -> None:
        """La cadena de bits como texto, como desde PostgreSQL (D-5, 9.3.0; antes RAW(1))."""
        col = _col(mariadb_type="BIT", precision=8, char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "CHAR(8)"

    def test_enum_maps_to_varchar2_255(self) -> None:
        col = _col(mariadb_type="ENUM", char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "VARCHAR2(255 CHAR)"
        assert any(w.severity == "WARNING" for w in result.columns[0].warnings)

    def test_unknown_type_maps_to_clob_with_warning(self) -> None:
        col = _col(mariadb_type="UNKNOWNTYPE", char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "CLOB"
        assert len(result.columns[0].warnings) > 0

    def test_auto_increment_flag_preserved(self) -> None:
        col = _col(mariadb_type="INT", char_length=None, auto_increment=True, is_primary_key=True)
        result = self.t.transform([_table(columns=[col], pk=["COL"])])[0]
        assert result.columns[0].auto_increment is True

    def test_year_maps_to_number4(self) -> None:
        col = _col(mariadb_type="YEAR", char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "NUMBER(4,0)"

    def test_json_maps_to_clob_with_warning(self) -> None:
        col = _col(mariadb_type="JSON", char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert result.columns[0].target_type == "CLOB"
        assert any("JSON" in w.message for w in result.columns[0].warnings)


class TestIdentifierTruncationOracle:
    def setup_method(self) -> None:
        self.t = MariaDBToOracleTransformer()

    def test_long_table_name_truncated(self) -> None:
        long_name = "A" * 40
        table = _table(name=long_name)
        result = self.t.transform([table])[0]
        assert len(result.name) <= 30
        assert len(result.warnings) > 0

    def test_short_table_name_not_truncated(self) -> None:
        table = _table(name="MY_TABLE")
        result = self.t.transform([table])[0]
        assert result.name == "MY_TABLE"
        assert not any(w.category == "IDENTIFIER" for w in result.warnings)

    def test_long_column_name_truncated(self) -> None:
        col = _col(name="C" * 35, mariadb_type="INT", char_length=None)
        result = self.t.transform([_table(columns=[col])])[0]
        assert len(result.columns[0].name) <= 30


class TestFKTransformOracle:
    def setup_method(self) -> None:
        self.t = MariaDBToOracleTransformer()

    def test_on_update_cascade_generates_warning(self) -> None:
        fk = CanonicalFK(
            name="FK_TEST",
            original_name="FK_TEST",
            columns=["COL_A"],
            ref_table="OTHER_TABLE",
            ref_columns=["ID"],
            on_delete="NO ACTION",
            on_update="CASCADE",
            is_external=False,
        )
        table = _table(name="MY_TABLE", fks=[fk])
        result = self.t.transform([table])[0]
        assert any("ON UPDATE" in w.message for w in result.warnings)

    def test_external_fk_flagged(self) -> None:
        fk = CanonicalFK(
            name="FK_EXT",
            original_name="FK_EXT",
            columns=["COL_A"],
            ref_table="EXTERNAL_TABLE",
            ref_columns=["ID"],
            on_delete="NO ACTION",
            on_update="NO ACTION",
            is_external=True,
        )
        table = _table(name="MY_TABLE", fks=[fk])
        result = self.t.transform([table])[0]
        assert result.foreign_keys[0].is_external is True
        assert any("fuera del schema" in w.message for w in result.warnings)

    def test_on_update_no_action_no_warning(self) -> None:
        fk = CanonicalFK(
            name="FK_OK",
            original_name="FK_OK",
            columns=["COL_A"],
            ref_table="OTHER_TABLE",
            ref_columns=["ID"],
            on_delete="CASCADE",
            on_update="NO ACTION",
            is_external=False,
        )
        table = _table(name="MY_TABLE", fks=[fk])
        result = self.t.transform([table])[0]
        assert not any("ON UPDATE" in w.message for w in result.warnings)


class TestViewTransformOraclePassThrough:
    def setup_method(self) -> None:
        self.t = MariaDBToOracleTransformer()

    def test_view_query_preserved(self) -> None:
        view = CanonicalView(
            name="MY_VIEW",
            original_name="MY_VIEW",
            schema="TEST",
            query="SELECT id, name FROM users WHERE active = 1",
            columns=["id", "name"],
            comment="",
            warnings=[],
        )
        result = self.t.transform_views([view])[0]
        assert result.query == "SELECT id, name FROM users WHERE active = 1"

    def test_view_gets_manual_review_warning(self) -> None:
        view = CanonicalView(
            name="MY_VIEW",
            original_name="MY_VIEW",
            schema="TEST",
            query="SELECT NOW()",
            columns=[],
            comment="",
            warnings=[],
        )
        result = self.t.transform_views([view])[0]
        assert any("pass-through" in w.message.lower() for w in result.warnings)
        assert any(w.severity == "WARNING" for w in result.warnings)

    def test_long_view_name_truncated(self) -> None:
        view = CanonicalView(
            name="V" * 40,
            original_name="V" * 40,
            schema="TEST",
            query="SELECT 1",
            columns=[],
            comment="",
            warnings=[],
        )
        result = self.t.transform_views([view])[0]
        assert len(result.name) <= 30
