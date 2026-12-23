"""Coste de resolver charset, collation y claves largas en ``check_target(validate_objects=True)`` (F5, 9.11.0): 300 tablas.

Uso (desde la raíz, con las URLs del banco): ``python <este fichero>``. Crea y borra ``zz_util_bbdd_migd``.
Compara, intercaladas, la llamada completa y la misma sin la comprobación nueva. Escribe la mediana de cada una.
"""

from __future__ import annotations

import statistics
import sys
import time

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests" / "integration"))

import test_migrate_target_failures_e2e as e2e  # noqa: E402

from util_bbdd.migrate import TextSettings, _text_settings as ts  # noqa: E402

TABLES, ROUNDS = 300, 25
original = ts.resolve_text_settings


def crear(motor: str) -> None:
    tipo = "NUMBER(9)" if motor == "oracle" else "INT"
    texto = "VARCHAR2(30)" if motor == "oracle" else "VARCHAR(30)"
    columnas = ", ".join(f"C{i} {texto if i % 2 else tipo}" for i in range(12))
    sentencias = [f"CREATE TABLE ZZMIGD_T{i} (ID {tipo} PRIMARY KEY, {columnas})" for i in range(TABLES)]
    e2e.run_sql(motor, e2e.DST, *sentencias, e2e.external_table(motor))


for motor in e2e.ENGINES:
    e2e.create_namespace(motor)
    try:
        crear(motor)
        plan = e2e.build_plan(motor, **({"pg_schema": e2e.DST} if motor == "postgresql" else {}))
        manager = e2e.manager_for(motor)
        ejecutor = manager.metadata_source.executor
        consultas: list[str] = []
        leer = ejecutor.fetch_all
        ejecutor.fetch_all = lambda sql, params, leer=leer, consultas=consultas: (
            consultas.append(sql),
            leer(sql, params),
        )[1]
        medidas: dict[bool, list[float]] = {False: [], True: []}
        numero: dict[bool, int] = {}
        for vuelta in range(ROUNDS + 3):
            for nueva in (False, True):
                ts.resolve_text_settings = (
                    original
                    if nueva
                    else (lambda *a: TextSettings(None, None, "database", "database", None, None, None, None))
                )
                consultas.clear()
                inicio = time.perf_counter()
                check = plan.check_target(manager, validate_objects=True)
                if vuelta >= 3:  # las primeras calientan
                    medidas[nueva].append((time.perf_counter() - inicio) * 1000)
                numero[nueva] = len(consultas)
                assert check.missing_references == ()
        antes, ahora = (statistics.median(medidas[n]) for n in (False, True))
        print(
            f"{motor:<11} antes {antes:7.1f} ms ({numero[False]} consultas)  ahora {ahora:7.1f} ms "
            f"({numero[True]} consultas)  diferencia {ahora - antes:+6.1f} ms",
            flush=True,
        )
        manager.close()
    finally:
        e2e.drop_namespace(motor)
