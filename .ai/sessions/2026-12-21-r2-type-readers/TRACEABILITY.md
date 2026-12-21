# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-21-r2-type-readers
- fecha: 2026-12-21
- rama: develop
- skill: refactor (R-2 de TY-11, dentro de la ola 16)
- fase: PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE + VERSION (sin release: R-2 no cambia comportamiento)

## Solicitud recibida
«Sí, súbelo y sigue con R-2, PLAN y AUDIT_PLAN». Aprobación: «Sí, apruebo con tus recomendaciones e implementa R-2»
(D-1 a D-7 = a).

## Contexto aportado
- `../2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` § 3 (etapas de TY-11).
- `../2026-12-20-r0-inventario-tipos/INVENTARIO.md`: § 1.3 (IR), § 3.2 (J-1 a J-12) y § 6 (orden).
- `../2026-12-21-r1-canonical-type/`: `CanonicalType`, puerta de equivalencia y especificación de conceptos.

## Resumen de lo ejecutado por la IA
- PLAN + AUDIT_PLAN (`0e1ec8ce`): GO_CONDICIONAL con D-1 a D-7; aprobado.
- Sondas gemelas (`ad888d93`, `test(migrate):`): tabla `GEMELAS` en la puerta. Solo entran casos nuevos: 200 en
  `probes.json` y 288 en `type_choices.json`, y ninguno de los anteriores cambia.
- Lectores (`0e048776`, `refactor(migrate):`):
  - `migrate/_types/readers/` (Oracle, MariaDB/MySQL, SQL Server y PostgreSQL) y `TypeKind.INTERVAL`;
  - la especificación de R-1 comprueba ahora los lectores;
  - `test_readers.py`: cobertura con `canonical.json`, robustez e independencia de v1;
  - `test_sufficiency.py`: 15 distinciones del origen, cada una con su motivo.
- Desviación: las fracciones que el IR no trae quedan sin declarar, en lugar de tomar el valor por defecto del motor.
  Lo pidió la suficiencia, porque v1 distingue `DATETIME` de `DATETIME(0)`. Detalle en `NOTAS.md`.
- Verificación: ruff, ruff format, mypy (414 ficheros), tests de la puerta y de `types` con dos semillas de hash
  (316 en unos 5 s) y suite completa: 9012 pasan, 0 fallos (`build/logs/r2_readers_pytest.txt`).
- AUDIT_CODE (autoauditoría):
  - **Sin cambio funcional**: nadie fuera de los tests importa los lectores, y la puerta de R-1 conserva todos sus
    casos.
  - **Contrato del lector**: nunca lanza con un IR raro y nunca devuelve un `CanonicalType` inválido. Los dos están
    probados.
  - **Modelo suficiente**: la suficiencia no destapa atributos que falten. Sí destapa dos incoherencias de v1, que
    quedan para una sesión `fix`.

## Artefactos generados
| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `PLAN_AUDIT_PLAN.md` | aprobado |
| Sondas gemelas | `tests/unit/migrate/_gate.py`, `tests/fixtures/migrate_gate/{probes,type_choices}.json` | completado (`ad888d93`) |
| Lectores | `src/util_bbdd/migrate/_types/readers/`, `src/util_bbdd/migrate/_types/canonical.py` | completado (`0e048776`) |
| Pruebas de R-2 | `tests/unit/migrate/types/{test_concepts_spec,test_readers,test_sufficiency}.py`, `tests/fixtures/migrate_gate/canonical.json` | completado (`0e048776`) |
| Notas | `NOTAS.md` | emitido |

## Directrices para Futuras IAs
- **[migrate/_types/readers]**: `read_column(source_engine, column)` es el único punto de entrada IR →
  `CanonicalType`. Una regla nueva va en la tabla `_RULES` del módulo de su familia, con su entrada en
  `test_concepts_spec.py`, y se regenera `canonical.json` (`UTIL_BBDD_UPDATE_GATE=1`).
- **[migrate/_types/readers]**: lo que el IR no trae no se inventa. La unidad de `VARCHAR2`/`CHAR` de Oracle y de
  `VARCHAR`/`CHAR` de SQL Server queda sin declarar, igual que las fracciones que faltan. El extractor ya rellena las
  fracciones por defecto; si un destino necesita más, el cambio va en el extractor (IR) y no en el lector.
- **[migrate/R-3]**: `test_sufficiency.py::SOURCE_DISTINCTIONS` es la lista exacta de casos en que el escritor de R-3
  tendrá que mirar `source_type`, además del `CanonicalType`. Casi todas son de avisos: tipos obsoletos, subtipos y
  claves de `type_choices`. Si R-3 la vacía, una entrada sobrante hace fallar el test.
- **[migrate/v1]**: hay dos incoherencias pendientes de un `fix`, con su efecto en el CHANGELOG y en la puerta:
  - `TINYBLOB` → `BLOB` en Oracle, frente a `TINYTEXT` → `VARCHAR2(255)`;
  - `CLOB` → `LONGTEXT CHARACTER SET utf8mb4`, frente a `LONG` → `LONGTEXT`.
- **[migrate/puerta]**: una sonda nueva que no deba cambiar los casos existentes va en `_gate.TWINS` (tabla aparte) y
  no en `PROBES`: añadirla a `PROBES` renumera las columnas de `SONDAS` y cambia todos los planes.

## Veredicto final
Veredicto: GO (R-2 completado; sin release propia)
Pendientes al cierre:
- R-3: escritores por destino (PostgreSQL, SQL Server, MariaDB/MySQL y Oracle), contra la puerta y
  `SOURCE_DISTINCTIONS`.
- Las dos incoherencias de v1 anotadas (sesión `fix`).
- Del plan de la ola 16, sin cambios: el límite por fila de MariaDB/MySQL, B-6 y B-7 de la web, los 7 fallos de
  `bulk` en Oracle 11 y la release 9.3.0.
