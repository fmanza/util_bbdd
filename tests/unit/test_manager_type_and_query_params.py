"""Tipo de base de datos con espacios y parámetros de las consultas del gestor (11.2.0)."""

from __future__ import annotations

import re

from pathlib import Path

import pytest

from util_bbdd import SyncDatabaseManager
from util_bbdd.managers import async_mgr

pytestmark = pytest.mark.unit


def test_the_sync_manager_also_ignores_spaces_around_the_type(tmp_path: Path) -> None:
    with SyncDatabaseManager(db_type=" SQLite ", conn_params={"database": str(tmp_path / "a.db")}) as manager:
        assert manager.db_type == "sqlite"
        assert manager.get_tables() == []


def test_escaped_braces_are_not_a_parameter_of_the_async_manager() -> None:
    assert re.findall(async_mgr.PARAMETER_PATTERN, "SELECT '{{4}}', {campo}") == ["campo"]
