"""``readiness_catalog`` (8.0.0, U-14.5): catálogo estático de las comprobaciones del readiness."""

from __future__ import annotations

import pytest

from util_bbdd.connection import ReadinessCheckInfo, readiness_catalog
from util_bbdd.connection._readiness_checks import CHECKS, checks_for
from util_bbdd.exceptions import InvalidArgumentError, InvalidDatabaseType

ENGINES = ("mysql", "mariadb", "postgresql", "sqlserver", "oracle", "sqlite")


@pytest.mark.parametrize("db_type", ENGINES)
@pytest.mark.parametrize("locale", ["es", "en"])
def test_catalog_mirrors_the_registry_with_texts(db_type: str, locale: str) -> None:
    catalog = readiness_catalog(db_type, locale=locale)
    assert [c.id for c in catalog] == [c.id for c in checks_for(db_type)]
    for info in catalog:
        assert isinstance(info, ReadinessCheckInfo)
        assert info.what and info.why
        check = CHECKS[info.id]
        assert (info.param, info.category, info.purposes, info.dynamic) == (
            check.param,
            check.category,
            check.purposes,
            check.dynamic,
        )


def test_texts_differ_by_locale() -> None:
    es = {c.id: c.what for c in readiness_catalog("postgresql")}
    en = {c.id: c.what for c in readiness_catalog("postgresql", locale="en")}
    assert es["postgresql.max_wal_size"] != en["postgresql.max_wal_size"]


def test_mysql_and_mariadb_share_checks() -> None:
    assert [c.id for c in readiness_catalog("mysql")] == [c.id for c in readiness_catalog("mariadb")]


def test_hsqldb_has_no_checks() -> None:
    assert readiness_catalog("hsqldb") == ()


def test_db_type_is_normalized() -> None:
    assert readiness_catalog(" SQLite ") == readiness_catalog("sqlite")


def test_unknown_engine() -> None:
    with pytest.raises(InvalidDatabaseType):
        readiness_catalog("db2")


def test_unknown_locale() -> None:
    with pytest.raises(InvalidArgumentError) as info:
        readiness_catalog("sqlite", locale="fr")
    assert info.value.code == "LOCALE_UNSUPPORTED"
