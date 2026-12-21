"""Códigos de error estables (G58 de util_bbdd_web, 6.0.0): inventario de ``raise`` y catálogo al día."""

from __future__ import annotations

import ast
import pickle
import subprocess
import sys
import typing

from pathlib import Path

import pytest

import util_bbdd.exceptions as public

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "util_bbdd"

#: ``raise ValueError``/``TypeError`` que siguen siéndolo: errores de programación internos, no de quien usa la
#: librería (fichero relativo a ``src/util_bbdd`` → número de ``raise`` y motivo).
ALLOWED_BUILTIN_RAISES: dict[str, tuple[int, str]] = {
    "bulk/_execution/executors.py": (1, "estrategia interna sin bloques por columnas"),
    "bulk/_support/sql_helpers.py": (1, "marcador de plantilla interna"),
    "models.py": (4, "invariantes de dataclasses internas (QueryDefinition, ResolvedQuery)"),
    "_core/export_safety.py": (1, "uso interno de SafeWorkbook"),
    "_core/i18n.py": (2, "format_int/format_decimal con un tipo erróneo (bug del llamador interno)"),
    "_core/timing.py": (1, "decorador medir_tiempo sobre una corrutina o generador"),
    "migrate/_types/canonical.py": (1, "invariantes de CanonicalType, privado (lo crean los lectores de R-2 de TY-11)"),
    "migrate/_types/capabilities.py": (
        7,
        "argumentos de type_capabilities, privado: el planificador valida antes las opciones con su código",
    ),
    "migrate/_types/engine.py": (1, "UTIL_BBDD_TYPE_ENGINE no válido: interruptor privado de R-3 de TY-11"),
}


def _builtin_raises() -> dict[str, int]:
    counts: dict[str, int] = {}
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Raise)
                and isinstance(node.exc, ast.Call)
                and isinstance(node.exc.func, ast.Name)
                and node.exc.func.id in {"ValueError", "TypeError"}
            ):
                key = path.relative_to(SRC).as_posix()
                counts[key] = counts.get(key, 0) + 1
    return counts


def test_no_bare_value_or_type_error_outside_the_allowed_list() -> None:
    assert _builtin_raises() == {file: count for file, (count, _) in ALLOWED_BUILTIN_RAISES.items()}


def test_error_codes_page_is_up_to_date() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "gen_error_codes.py"), "--check"], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("name", public.__all__)
def test_every_public_exception_has_a_distinct_default_code(name: str) -> None:
    cls = getattr(public, name)
    codes = [getattr(public, other).default_code for other in public.__all__]
    assert cls.default_code.isupper()
    assert codes.count(cls.default_code) == 1


def test_code_and_params_defaults_and_pickle() -> None:
    plain = public.DumpConstraintError("x")
    assert (plain.code, plain.params) == ("DUMP_CONSTRAINT_ERROR", {})

    exc = public.InvalidArgumentError("mensaje", code="X_CODE", params={"a": 1})
    restored = pickle.loads(pickle.dumps(exc))
    assert (str(restored), restored.code, restored.params) == ("mensaje", "X_CODE", {"a": 1})
    assert isinstance(exc, ValueError) and isinstance(exc, public.ValidationError)
    assert isinstance(public.InvalidArgumentTypeError("t"), TypeError)


def test_custom_init_exceptions_accept_code_and_params() -> None:
    exc = public.OperationCancelledError("parada", phase="tables", code="C", params={"p": 1})
    assert (exc.code, exc.params, exc.phase) == ("C", {"p": 1}, "tables")
    assert public.PoolTimeoutError().code == "POOL_TIMEOUT_ERROR"


def test_a_real_validation_carries_code_and_params() -> None:
    from util_bbdd.migrate import MigrationPlanner

    with pytest.raises(ValueError) as raised:
        MigrationPlanner("mariadb", "oracle", type_overrides={"DATETIME": "VARCHAR2(30)"})

    exc = raised.value
    assert isinstance(exc, public.InvalidArgumentError)
    assert exc.code == "MIGRATE_TYPE_OVERRIDE_INVALID"
    assert exc.params["source_type"] == "DATETIME"
    assert exc.params["valid"] == ["DATE", "TIMESTAMP"]


#: Familia esperada de cada clase pública (7.1.0, util_bbdd_web G63); el resto, ``other``.
EXPECTED_CATEGORIES: dict[str, str] = {
    "ConnectionError": "connection",
    "PoolConnectionError": "connection",
    "PoolTimeoutError": "timeout",
    "QueryTimeoutError": "timeout",
    "DatabaseConfigurationError": "connection",
    "DriverError": "driver",
    "DriverNotFoundError": "driver",
    "DriverConfigurationError": "driver",
    "ValidationError": "config",
    "InvalidDatabaseType": "config",
    "InvalidConnectionConfig": "config",
    "InvalidQueryParameters": "config",
    "InvalidArgumentError": "config",
    "InvalidArgumentTypeError": "config",
    "MigrationPlanValidationError": "config",
    "DocumentationConfigError": "config",
    "AuditConfigError": "config",
}


@pytest.mark.parametrize("name", public.__all__)
def test_every_public_exception_has_its_category(name: str) -> None:
    cls = getattr(public, name)
    assert cls.category == EXPECTED_CATEGORIES.get(name, "other")
    assert cls.category in typing.get_args(public.ErrorCategory)


def test_category_is_available_on_instances_and_survives_pickle() -> None:
    error = public.QueryTimeoutError("lenta")
    assert error.category == "timeout"
    assert pickle.loads(pickle.dumps(error)).category == "timeout"
