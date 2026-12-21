"""Fixtures comunes de los tests de ``migrate``."""

from __future__ import annotations

import pytest

from util_bbdd.migrate._types.engine import ENV_VAR


@pytest.fixture(params=["v1", "v2"])
def type_engine(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Motor de tipos del test (R-3 de TY-11): la puerta se ejecuta con v1 y con v2 contra las mismas fixtures."""
    monkeypatch.setenv(ENV_VAR, request.param)
    engine: str = request.param
    return engine
