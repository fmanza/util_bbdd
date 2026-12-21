# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-21-r1-canonical-type
- fecha: 2026-12-21
- rama: develop
- skill: refactor (R-1 de TY-11, dentro de la ola 16), con un `fix(migrate):` previo (D-4)
- fase: PLAN + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE + VERSION (en `[Unreleased]`, 9.3.0)

## Solicitud recibida
«Sigue con R-1, PLAN y AUDIT_PLAN». Aprobación: «Sí, apruebo con tus recomendaciones e implementa R-1»:

- D-1 = a: la puerta y el modelo, en commits separados;
- D-2 = a: v1 no se toca;
- D-3 = a: `migrate/_types/` privado;
- D-4 = a: `fix(migrate)` previo para `BIT(n > 64)`.

## Contexto aportado
- `../2026-12-20-r0-inventario-tipos/INVENTARIO.md` § 2, § 4 y § 5 (huecos G-1 a G-4), `scripts_r0/gen_matriz.py`
  (sondas) y `scripts_r0/reproduce_ir_ddl.py` (prototipo sin BD).
- Banco de 5 motores (`UTIL_BBDD_TEST_*_URL`, compuestas en tiempo de ejecución; sin credenciales en el repositorio).

## Resumen de lo ejecutado por la IA
- PLAN + AUDIT_PLAN (`58a4b909`), GO_CONDICIONAL con D-1 a D-4; aprobado.
- D-4 (`08bf9ae2`, `fix(migrate):`): `BIT(n > 64)` de PostgreSQL a MariaDB/MySQL pasa a `CHAR(n)`/`VARCHAR(n)` con
  aviso. Ampliación: el volcado de cualquier `BIT(n)` de PostgreSQL a `BIT(n)` de MariaDB/MySQL fallaba (error 1406);
  se arregla con la familia `"bits"` de `bulk`. CHANGELOG y guía actualizados; dos casos de fidelidad contra el banco.
- Puerta (`9cedd5ad`, `test(migrate):`): `tests/unit/migrate/_gate.py`, `test_gate_ir.py`, `test_gate_probes.py`,
  `test_gate_type_choices.py` y `tests/fixtures/migrate_gate/{ir_plans,probes,type_choices}.json`.
- Modelo (`2a8be1cf`, `refactor(migrate):`): `src/util_bbdd/migrate/_types/` (`TypeKind`, `CanonicalType`,
  `TypeCapabilities`, `type_capabilities`, `native_type_since`) y `tests/unit/migrate/types/` (169 tests).
- Verificación por commit: ruff, ruff format, mypy (408 ficheros), tests, suite completa; para D-4 además la
  integración de `migrate` y la fidelidad contra el banco, y `zensical build --strict`. Logs en
  `build/logs/r1_*`. Detalle y desviaciones: `NOTAS.md`.
- AUDIT_CODE (autoauditoría):
  - **Contrato público**: D-4 cambia el DDL por defecto de un caso que antes era inválido (sin código de aviso nuevo
    ni cambios en `type_choices`); el resto no toca código público.
  - **Sin cambio funcional en la parte 2**: nadie importa `_types`. La puerta, generada antes del modelo, sigue verde
    después.
  - **Riesgos del plan cubiertos**: determinismo (tres semillas de hash), sensibilidad (prueba de mutación), juegos de
    opciones que no sirven (test que lo exige), tamaño (1,6 MB con referencias) y tiempo (unos 3 s).
  - Hallazgo de la suite: `_types` lanzaba `ValueError` sin código, que `test_error_codes.py` no admite. Queda en
    su lista de errores internos (ver `NOTAS.md`).
  - Sin hallazgos abiertos.

## Artefactos generados
| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `PLAN_AUDIT_PLAN.md` | aprobado |
| D-4 | `src/util_bbdd/migrate/transformers/{_mariadb_limits,postgresql_to_mariadb}.py`, `src/util_bbdd/bulk/{normalize,_support/sql_helpers}.py` | completado (`08bf9ae2`, 9.3.0) |
| Puerta G-1 a G-4 | `tests/unit/migrate/_gate.py`, `tests/unit/migrate/test_gate_*.py`, `tests/fixtures/migrate_gate/` | completado (`9cedd5ad`) |
| `CanonicalType` y `TypeCapabilities` | `src/util_bbdd/migrate/_types/`, `tests/unit/migrate/types/` | completado (`2a8be1cf`) |
| Notas | `NOTAS.md` | emitido |

## Directrices para Futuras IAs
- **[migrate/puerta]**: `tests/unit/migrate/_gate.py` es el punto canónico para planificar sin base de datos
  (`plan_without_db`, que sustituye los extractores del módulo `planner`). Las sondas por concepto están en
  `_gate.PROBES`. Un cambio deliberado de tipos se regenera con `UTIL_BBDD_UPDATE_GATE=1`, y el diff de
  `tests/fixtures/migrate_gate/*.json` se revisa en el mismo commit.
- **[migrate/puerta]**: una sonda nueva va en `_gate.PROBES`, con los atributos como los rellena el extractor real
  (mirar los dorados de IR), y necesita una entrada en `tests/unit/migrate/types/test_concepts_spec.py` si es de un
  concepto nuevo. Un juego de opciones nuevo va en `OPTION_SETS` y tiene que cambiar algún plan.
- **[migrate/_types]**: `TypeCapabilities` no importa las constantes de v1 a propósito: `test_capabilities.py` compara
  las dos copias. En R-3, v1 pasa a leer de `type_capabilities` y ese test se reduce a las capacidades nuevas.
- **[migrate/_types]**: el lector de R-2 describe el origen y no elige el destino. `NUMBER(p,0)` es `DECIMAL`, `RAW(16)`
  es `BINARY` y `TINYINT(1)` es `INTEGER` con `display_width=1`. La elección (entero, UUID, booleano) es del destino y
  de `type_choices`. Está fijado en `test_concepts_spec.py`.
- **[bulk]**: psycopg devuelve `BIT(n)` de PostgreSQL como texto (`'0101'`), y `BIT(n)` de MariaDB/MySQL lo rechaza como
  texto (error 1406) pero lo admite como entero. La familia `"bits"` de `column_targets` lo convierte. Si aparece otro
  driver que devuelva bits, va ahí.
- **[banco]**: MariaDB 11.4 y MySQL 8.4 admiten hasta `BIT(64)`; `BIT(65)` da el error 1439.

## Veredicto final
Veredicto: GO (R-1 completado; en `[Unreleased]`, 9.3.0)
Pendientes al cierre:
- R-2 (lectores de catálogo → `CanonicalType`, contra `test_concepts_spec.py`) y R-3 (v2 contra la puerta).
- Del plan de la ola 16, sin cambios: el límite por fila de 65535 bytes en MariaDB/MySQL, que no comprueba el
  planificador; B-6 y B-7 de la web; los 7 fallos de `bulk` en Oracle 11; la release 9.3.0 (con el pie de figura de
  `docs/architecture.md`).
