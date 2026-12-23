"""``target_identity``: si dos conexiones van a la misma base (9.5.0)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from util_bbdd.connection import target_identity
from util_bbdd.exceptions import InvalidDatabaseType

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (
            ("postgresql", {"host": "DB.local", "database": "v", "user": "a", "password": "x"}),
            ("postgresql", {"host": "db.local.", "port": "5432", "database": "v", "user": "b"}),
        ),
        (("mysql", {"host": "localhost", "database": "v"}), ("mariadb", {"host": "127.0.0.1", "database": "v"})),
        (("sqlserver", {"host": "h", "database": "Ventas"}), ("sqlserver", {"host": "h", "database": "ventas"})),
        (("oracle", {"host": "h", "service_name": "PDB1"}), ("oracle", {"dsn": "u/clave@//H:1521/pdb1"})),
        (("hsqldb", {"jdbc_url": "jdbc:hsqldb:mem:a;user=sa"}), ("hsqldb", {"jdbc_url": "jdbc:hsqldb:mem:a"})),
    ],
)
def test_same_target(first: tuple[str, dict[str, Any]], second: tuple[str, dict[str, Any]]) -> None:
    assert target_identity(*first) == target_identity(*second)
    assert target_identity(*first).fingerprint() == target_identity(*second).fingerprint()


@pytest.mark.parametrize(
    "other",
    [{"host": "h2", "database": "v"}, {"host": "h", "database": "V"}, {"host": "h", "database": "v", "port": 5433}],
)
def test_different_target(other: dict[str, Any]) -> None:
    assert target_identity("postgresql", {"host": "h", "database": "v"}) != target_identity("postgresql", other)


def test_no_secrets() -> None:
    identities = [
        target_identity("postgresql", {"host": "h", "database": "v", "user": "ana", "password": "s3creto"}),
        target_identity("oracle", {"dsn": "ana/s3creto@h:1521/x"}),
        target_identity("hsqldb", {"jdbc_url": "jdbc:hsqldb:hsql://h/x;user=ana;password=s3creto"}),
    ]

    assert not any("ana" in repr(identity) or "s3creto" in repr(identity) for identity in identities)


def test_sqlite_path_is_absolute(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    assert target_identity("sqlite", {"database": "a.db"}) == target_identity(
        "sqlite", {"database": str(tmp_path / "x" / ".." / "a.db")}
    )


def test_unknown_engine() -> None:
    with pytest.raises(InvalidDatabaseType):
        target_identity("db2", {})
