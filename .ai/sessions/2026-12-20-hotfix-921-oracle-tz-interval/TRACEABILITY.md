# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-20-hotfix-921-oracle-tz-interval
- fecha: 2026-12-20
- rama: develop
- skill: hotfix
- fase: PLAN (RCA) + AUDIT_PLAN + IMPLEMENT + AUDIT_CODE + VERSION 9.2.1

## Solicitud recibida
1. (2026-12-20) «Sí, haz el hotfix de C-1 y C-3 en 9.2.1»

## Contexto aportado
- Inventario R-0 de TY-11: `../2026-12-20-r0-inventario-tipos/INVENTARIO.md` (C-1, C-3).

## RCA
- **Síntoma**: Oracle `TIMESTAMP(6) WITH TIME ZONE` → `TIMESTAMP(6)`/`DATETIME2(6)`/`DATETIME(6)` sin aviso (la zona se
  pierde); `INTERVAL DAY(2) TO SECOND(6)` e `INTERVAL YEAR(2) TO MONTH` → «tipo Oracle no reconocido»
  (`TEXT`/`NVARCHAR(MAX)`), aunque `type_choices` anunciaba `BIGINT`.
- **Causa raíz**: `oracle_to_{postgresql,sqlserver,mariadb}.py` calculaban el tipo base con
  `col.source_type.upper().split("(")[0]`. El extractor de Oracle deja los parámetros en medio
  (`TIMESTAMP(6) WITH TIME ZONE`), así que lo que iba detrás del primer `(` se perdía y la búsqueda en el mapa daba
  `TIMESTAMP` o nada. Las entradas `TIMESTAMP WITH TIME ZONE`, `INTERVAL DAY TO SECOND`, etc. de los mapas nunca se
  usaban. Ningún test unitario construía esos `source_type`; el dorado `oracle_migrate_ir.json` (solo con BD) tenía el
  DDL erróneo como esperado.
- **Efecto colateral del fix**: con el destino ya con zona (`TIMESTAMPTZ`/`DATETIMEOFFSET`), el aviso `TYPE_TZ_LOSS`
  del volcado dejaba de salir, pero `python-oracledb` entrega la fecha sin zona y con `timezone_policy="naive"` el
  destino la reinterpretaría en la zona de su sesión. Se amplía `TYPE_TZ_LOSS` a ese caso.

## Resumen de lo ejecutado por la IA
- `source_base_type()` en `migrate/transformers/_base_transformer.py`: quita todos los grupos `(...)` y conserva lo que
  va detrás; usada en los 3 transformers desde Oracle (`_transform_column`). `normalize_type` de `type_choices` no
  servía: solo quita parámetros numéricos (`VARCHAR2(10 CHAR)` quedaba igual).
- `dump/_value_policies.type_warnings(..., source_dialect=, timezone_policy=)` y su llamada en `orchestrator.py`:
  `TYPE_TZ_LOSS` con Oracle con zona → columna con zona y `"naive"`.
- Tests: `tests/unit/migrate/test_oracle_suffixed_types.py` (nuevo; falla sin el fix),
  `tests/unit/dump/test_value_policies.py` (caso nuevo), `tests/integration/test_dump_type_fidelity.py`
  (`ora-intervalds-bigint-mssql`, `-mdb`).
- Dorados `tests/fixtures/metadata_golden/*_migrate_ir.json` regenerados contra el banco
  (`UTIL_BBDD_UPDATE_GOLDEN=1`): además del fix (columnas `TZ`, `TLZ`, `IYM`, `IDS` de Oracle en los 4 destinos),
  recogen lo que 9.2.0 no regeneró: `check_values`/`enum_values` (L5) y `TYPE_CHOICE_AVAILABLE` de `ENUM`.
- Integración contra el banco: caracterización 5 passed; fidelidad de Oracle (zona con `utc` a `TIMESTAMPTZ` y
  `DATETIMEOFFSET`, intervalos a `INTERVAL`, `VARCHAR(30)` y `BIGINT`) y `test_migrate_types_e2e` + `test_migrate_views_e2e`
  en verde (`build/logs/hotfix921_integracion.txt`).
- CHANGELOG `[Unreleased]` y `docs/guides/ddl_migration_guide.md` (nota de `timezone_policy="utc"`).

## Artefactos generados
| Artefacto | Ruta | Estado |
|---|---|---|
| Fix | `src/util_bbdd/migrate/transformers/`, `src/util_bbdd/dump/` | completado |
| Tests | `tests/unit/migrate/test_oracle_suffixed_types.py`, `tests/unit/dump/test_value_policies.py`, `tests/integration/test_dump_type_fidelity.py` | completado |
| Dorados | `tests/fixtures/metadata_golden/*_migrate_ir.json` | regenerados |

## Veredicto final
Veredicto: GO. `pytest` completo 8493 passed, 786 skipped (`build/logs/hotfix921_pytest.txt`); ruff y mypy limpios (402 ficheros); contra el banco, caracterización de los 5 motores, fidelidad del volcado desde Oracle y 54 passed en `test_migrate_types_e2e` + `test_migrate_views_e2e`; `zensical build --strict` sin avisos. Hotfix en `a89b596c`; VERSION 9.2.1 en el commit de release (publicación: PR a `main`, tag `v9.2.1` y release con wheel y `.sha256`, tras confirmación).

## Directrices para Futuras IAs
- **[migrate/Oracle]**: el `source_type` de Oracle puede llevar parámetros en medio (`TIMESTAMP(6) WITH TIME ZONE`,
  `INTERVAL DAY(2) TO SECOND(6)`); para buscar en los mapas usar `source_base_type()`, nunca `split("(")[0]`.
- **[dump/zonas]**: `python-oracledb` entrega `TIMESTAMP WITH TIME ZONE` sin zona; solo `timezone_policy="utc"`
  conserva el instante hacia un destino con zona.
- **[dorados de migrate]**: `*_migrate_ir.json` solo se comprueba con BD (`test_migrate_ir_types.py`); tras cambiar
  tipos o el IR, regenerarlo con `UTIL_BBDD_UPDATE_GOLDEN=1` y revisar el diff (en 9.2.0 no se hizo).
