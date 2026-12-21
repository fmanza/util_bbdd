"""Sonda de D-5: cómo vuelca hoy util_bbdd ``BIT(n > 1)`` y qué admiten los destinos candidatos.

Reutiliza ``test_dump_value_fidelity`` (tablas ``zzfid_*`` creadas y borradas en cada caso). Necesita las URLs del
banco (``UTIL_BBDD_TEST_*_URL``). Uso: ``python .ai/sessions/2026-12-21-d5-cadenas-de-bits/scripts/sonda_bits.py``.
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile

from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location("fid", ROOT / "tests/integration/test_dump_type_fidelity.py")
assert spec and spec.loader
fid = importlib.util.module_from_spec(spec)
sys.modules["fid"] = fid
spec.loader.exec_module(fid)
Case = fid.Case

BITS = "000000000101"  # 12 bits = 5
ANY = lambda got: True  # noqa: E731 — se imprime el valor

CASES = [
    Case("mdb-bit12-ora-raw2 (hoy)", "mariadb", "oracle", "BIT(12)", "RAW(2)", f"b'{BITS}'", ANY),
    Case("mdb-bit12-mssql-bit (hoy)", "mariadb", "mssql", "BIT(12)", "BIT", f"b'{BITS}'", ANY),
    Case("pg-bit12-mssql-bit (hoy)", "postgresql", "mssql", "BIT(12)", "BIT", f"B'{BITS}'", ANY),
    Case("mdb-bit12-mssql-binary2", "mariadb", "mssql", "BIT(12)", "BINARY(2)", f"b'{BITS}'", ANY),
    Case("pg-bit12-mssql-binary2", "postgresql", "mssql", "BIT(12)", "BINARY(2)", f"B'{BITS}'", ANY),
    Case("mdb-bit12-mssql-varchar12", "mariadb", "mssql", "BIT(12)", "VARCHAR(12)", f"b'{BITS}'", ANY),
    Case("pg-bit12-mssql-varchar12", "postgresql", "mssql", "BIT(12)", "VARCHAR(12)", f"B'{BITS}'", ANY),
    Case("mdb-bit1-mssql-bit", "mariadb", "mssql", "BIT(1)", "BIT", "b'1'", ANY),
    Case("pg-bit1-mssql-bit", "postgresql", "mssql", "BIT(1)", "BIT", "B'1'", ANY),
    # Resto de pares con bits del plan de hoy
    Case("mdb-bit1-ora-number1", "mariadb", "oracle", "BIT(1)", "NUMBER(1,0)", "b'1'", ANY),
    Case("mdb-bit1-pg-bit1", "mariadb", "postgresql", "BIT(1)", "BIT(1)", "b'1'", ANY),
    Case("mdb-bit12-pg-bit12", "mariadb", "postgresql", "BIT(12)", "BIT(12)", f"b'{BITS}'", ANY),
    Case("pg-bit1-ora-char1", "postgresql", "oracle", "BIT(1)", "CHAR(1)", "B'1'", ANY),
    Case("pg-bit12-ora-char12", "postgresql", "oracle", "BIT(12)", "CHAR(12)", f"B'{BITS}'", ANY),
    Case("pg-bit1-mdb-bit1", "postgresql", "mariadb", "BIT(1)", "BIT(1)", "B'1'", ANY),
    Case("pg-varbit12-mssql-varbinary2", "postgresql", "mssql", "BIT VARYING(12)", "VARBINARY(2)", f"B'{BITS}'", ANY),
    Case("pg-varbit12-mdb-varbinary2", "postgresql", "mariadb", "BIT VARYING(12)", "VARBINARY(2)", f"B'{BITS}'", ANY),
    Case("pg-varbit12-ora-varchar2", "postgresql", "oracle", "BIT VARYING(12)", "VARCHAR2(12)", f"B'{BITS}'", ANY),
    Case("mssql-bit-pg-boolean", "mssql", "postgresql", "BIT", "BOOLEAN", "1", ANY),
    Case("mssql-bit-mdb-tinyint1", "mssql", "mariadb", "BIT", "TINYINT(1)", "1", ANY),
    Case("mssql-bit-ora-number1", "mssql", "oracle", "BIT", "NUMBER(1,0)", "1", ANY),
    # D-6: alternativas de BIT(1) hacia Oracle
    Case("d6-mdb-bit1-ora-boolean", "mariadb", "oracle", "BIT(1)", "BOOLEAN", "b'1'", ANY),
    Case("d6-mdb-bit1-ora-char1", "mariadb", "oracle", "BIT(1)", "CHAR(1)", "b'1'", ANY),
    Case("d6-pg-bit1-ora-number1", "postgresql", "oracle", "BIT(1)", "NUMBER(1,0)", "B'1'", ANY),
    Case("d6-pg-bit1-ora-boolean", "postgresql", "oracle", "BIT(1)", "BOOLEAN", "B'0'", ANY),
]

# El test no devuelve el valor: lo capturamos sustituyendo la comprobación por una que lo guarda.
ONLY = set(sys.argv[1:])
for case in CASES:
    if ONLY and not any(o in case.id for o in ONLY):
        continue
    seen: list[object] = []
    probe = Case(**{**case.__dict__, "check": lambda got, seen=seen: seen.append(got) or True})
    try:
        with tempfile.TemporaryDirectory() as tmp:
            fid.test_dump_value_fidelity(probe, Path(tmp))
        print(f"{case.id}: OK -> {seen[0]!r}")
    except BaseException as exc:  # noqa: BLE001 — se informa y se sigue
        print(f"{case.id}: FALLA -> {str(exc).splitlines()[0][:300]}")
