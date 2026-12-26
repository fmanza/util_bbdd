# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-25-plan-managers-pool
- fecha: 2026-12-25
- rama: `claude/managers-pool-5a2339`
- skill: hotfix
- fase: PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE

## Solicitud recibida
Ver `00_REQUEST.md`. El usuario aprobó el plan con «Apruebo el plan».

## Contexto aportado
- Seis hallazgos de la auditoría por módulos: COR-05, COR-07, COR-09, COR-16, COR-17 y FAC-1.
- Código de la 10.4.0 (`e7120638`).

## Resumen de lo ejecutado por la IA
- Reproducción de los seis hallazgos, plan y auditoría del plan.
- Un commit por hallazgo, con pruebas que fallan con el código anterior.
- Cuatro pasadas de revisión independiente y sus correcciones.
- Suite completa e integración con PostgreSQL, MySQL, MariaDB y Oracle reales.

## Artefactos generados
| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN | `01_PLAN.md` | aprobado |
| AUDIT_PLAN | `02_AUDIT_PLAN.md` | aprobado |
| IMPLEMENT | `03_IMPLEMENT.md` | completado |
| AUDIT_CODE | `04_AUDIT_CODE.md` | GO_CONDICIONAL |

## Directrices para Futuras IAs
- **[managers]**: `SharedOpening` (`managers/_manager_lifecycle.py`) es el punto único de la apertura compartida. El turno va dentro de cada `OpenAttempt`: `discard()` crea otro intento con otro turno, para que una apertura colgada no bloquee las siguientes.
- **[managers async]**: el pool y el Engine tienen turnos distintos. No los unas: `close("graceful")` espera conexiones de tareas que pueden estar pidiendo el Engine.
- **[managers]**: `close()` solo limpia los recursos que ha cerrado (`is`); otro `close()` puede haber dejado de esperarlo y el manager tener ya recursos nuevos.
- **[executors]**: `executors/_transaction.py` es el punto único para saber si una conexión tiene cambios pendientes. `None` o `False` pueden significar «no se sabe».
- **[aiomysql]**: su `connect_timeout` solo cubre abrir el socket. Usa `open_within_connect_timeout` (`connection/_aiomysql.py`) en toda conexión nueva.
- **[aiomysql, PyMySQL]**: `server_status` no se actualiza con una sentencia que devuelve filas.
- **[oracledb]**: `connect_timeout` es por dirección. No limites el total: un RAC tiene varias.
- **[pruebas]**: `tests/conftest.py` antepone su propio `src`. Para probar contra código anterior, copia las pruebas a un árbol de `git archive`; con `PYTHONPATH` no basta.
- **[pruebas]**: un servidor que acepta y calla (`tests/unit/test_aiomysql_connect_timeout.py`) descubre esperas sin límite que los dobles no muestran.

## Veredicto final
Veredicto: GO_CONDICIONAL
Pendientes al cierre:
- Subir la rama y abrir la PR a `develop`.
- Poner el número 10.6.0 a las entradas de `[Unreleased]` del CHANGELOG al cambiar `pyproject.toml`: `test_docs_version.py` exige que coincidan.
- Versión, PR a `main`, tag y release de la 10.6.0: los hace la sesión del bloque 6.
