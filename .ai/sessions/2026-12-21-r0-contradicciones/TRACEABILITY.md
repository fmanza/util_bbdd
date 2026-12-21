# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-21-r0-contradicciones
- fecha: 2026-12-21
- rama: develop
- skill: hotfix por olas (`fix(migrate):`), dentro de la ola 16 (R-0 de TY-11)
- fase: PLAN + AUDIT_PLAN + IMPLEMENT (3 olas) + AUDIT_CODE + VERSION (en `[Unreleased]`, 9.3.0)

## Solicitud recibida
«Sí, súbelo y sigue con las contradicciones de R-0». Aprobación del plan: «Sí, apruebo con tus recomendaciones y
empieza por la ola 1» (D-1 = a: olas 1, 2 y 3; D-2 = a: `number_fallback` sigue `DOUBLE`, con aviso; D-3 = a: un
commit por ola). Después: «sigue con la ola 2», «sigue con la ola 3», «haz el commit cuando acabe la suite» y «súbelo
todo y cierra la sesión».

## Contexto aportado
- `../2026-12-20-r0-inventario-tipos/INVENTARIO.md` § 3.1 y § 3.3, `MATRIZ.md` y `scripts_r0/gen_matriz.py`.
- Banco de 5 motores (`UTIL_BBDD_TEST_*_URL`, compuestas en tiempo de ejecución; sin credenciales en el repositorio).
- Contrato de la web: `choiceForProposals` (`util_bbdd_web/frontend/src/features/runs/migrate/typeOverrides.ts`).

## Resumen de lo ejecutado por la IA
- PLAN + AUDIT_PLAN (`c8216da0`): `PLAN_AUDIT_PLAN.md`, matriz de partida (`MATRIZ_actual.md`,
  `matriz_sondas_actual.csv`). Veredicto GO_CONDICIONAL con D-1 a D-3; aprobado.
- S-0: límites medidos en MariaDB 11.4, MySQL 8.4 y SQL Server (`scripts/s0_limites.py`).
- Ola 1 (`523db00a`): DDL inválido o pérdida de datos (C-5, C-6, C-7a, C-9, C-10, C-16, § 3.3, D-a a D-d).
  Nuevos `_mariadb_limits.py` y `_sqlserver_limits.py`. 5 tests de integración nuevos, que fallan sin el arreglo.
- Ola 2 (`2496d6b9`): avisos coherentes entre pares (C-4a, C-8, C-11a, C-13, C-18, C-20, C-21; C-22 documentado).
  `BaseTransformer._add_mapping_warning` y `_numeric_without_precision`, `_sqlserver_limits.mark_max`. Los dorados
  destaparon un aviso de más en `TEXT`/`BLOB` de MariaDB → `(MAX)`; se corrigió antes del commit.
- Ola 3 (ver § Artefactos): decisiones de diseño (C-2, C-7b, C-11b, C-12, C-14, C-17). `BaseTransformer._apply_fractions`
  y `_TARGET_FAMILY`; elecciones nuevas en `type_choices.py`; texto UUID → 16 bytes en `bulk/normalize.py`; test de
  compatibilidad de `type_choices` con 9.2.1. C-15, C-19 y C-4b documentados sin cambios.
- Cada ola: tests unitarios, dorados (`migrate_type_maps.json` y dorados de IR contra el banco), matriz regenerada
  (solo filas de sus IDs), integración contra el banco, ruff, mypy, `zensical build --strict` y suite completa.
  Detalle y desviaciones del plan: `NOTAS.md`.
- AUDIT_CODE (autoauditoría):
  - **Contrato público**: no cambia ningún código de aviso. Las elecciones solo se añaden y nada de 9.2.1 deja de
    valer (`test_type_choices_compat.py`). `proposals` mantiene el orden que espera la web (C-22 sin cambio).
  - **Cambios de comportamiento**, en el CHANGELOG: el DDL por defecto de las olas 1 y 3, y el texto UUID canónico en
    columna binaria, que pasa a ser 16 bytes.
  - **Riesgo residual**:
    - el límite de 65535 bytes por fila de MariaDB/MySQL no se comprueba (documentado);
    - `BIT(n > 64)` de PostgreSQL → MariaDB sigue dando DDL inválido (C-19, R-1).
  - Veredicto: GO.

## Artefactos generados
| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-21-r0-contradicciones/PLAN_AUDIT_PLAN.md` | aprobado (`c8216da0`) |
| Ola 1 | `src/util_bbdd/migrate/transformers/_mariadb_limits.py`, `_sqlserver_limits.py` y 12 transformers/mapas | `523db00a` |
| Ola 2 | `transformers/_base_transformer.py`, 12 transformers, 6 mapas, `tests/unit/migrate/test_r0_ola2_warnings.py` | `2496d6b9` |
| Ola 3 | `transformers/_base_transformer.py`, `_compat/type_choices.py`, 4 mapas, `bulk/normalize.py`, `tests/unit/migrate/test_r0_ola3_design.py`, `test_type_choices_compat.py`, `tests/fixtures/migrate_type_choices_9_2_1.json` | `54314445` |
| Notas y matrices | `NOTAS.md`, `MATRIZ_ola{1,2,3}.md`, `matriz_sondas_ola{1,2,3}.csv`, `scripts/` | completado |
| Documentación | `CHANGELOG.md` [Unreleased] «Corregido»; `docs/guides/ddl_migration_guide.md` § 3.2 y tabla de códigos | completado |

## Directrices para Futuras IAs
- **[migrate/límites]**: los límites de longitud de destino están en `transformers/_mariadb_limits.py` (`CHAR`/`BINARY`
  255, `VARCHAR` `(65535-3)//bytes por carácter` según `charset`) y `transformers/_sqlserver_limits.py` (`VARBINARY`
  8000, `NVARCHAR` 4000; `too_long` y `mark_max`). Medidos en el banco (`scripts/s0_limites.py`); no duplicarlos.
- **[migrate/avisos]**: el aviso de la entrada del mapa se añade solo con `BaseTransformer._add_mapping_warning`,
  después de fijar `new_col.target_type`. Así sale un aviso por decisión, con el tipo final.
- **[migrate/fracciones]**: la precisión fraccionaria se ajusta en `BaseTransformer.transform` (`_apply_fractions`), no
  en `_transform_column`. Quien llame a `_transform_column` directamente (p. ej. `gen_matriz.py` de R-0) no la ve:
  usar `scripts/gen_matriz_con_fracciones.py`.
- **[migrate/type_choices]**: solo se añaden claves y alternativas. Si cambia un `default`, el anterior pasa a
  alternativa (`NVARCHAR(MAX)` → `NCLOB`, con `CLOB` como alternativa). `test_type_choices_compat.py` compara con
  `tests/fixtures/migrate_type_choices_9_2_1.json`.
- **[migrate/proposals]**: no reordenar `proposals` de `TYPE_CHOICE_AVAILABLE`. La web (`choiceForProposals`) reconoce
  la elección por `[default, *alternatives]` exacto. `target_type` es el tipo emitido y puede no coincidir con
  `proposals[0]`.
- **[migrate/claves]**: `column_key` da `CHARACTER VARYING(MAX)` al `CHARACTER VARYING` sin longitud de PostgreSQL. Una
  clave por tipo base (sin parámetros) se aplicaría a todas las longitudes.
- **[bulk/uuid]**: en destino binario, el texto UUID canónico va como 16 bytes (`_UUID_TEXT` en `bulk/normalize.py`),
  también con la dtype `string`. El `UUID` de MariaDB y el `UNIQUEIDENTIFIER` de pyodbc y mssql-python llegan como
  texto; pymssql da `uuid.UUID`.
- **[dorados]**:
  - `migrate_type_maps.json` se regenera con `json.dumps(indent=1, ensure_ascii=False, sort_keys=True)`, CRLF y sin
    salto final;
  - los dorados de IR, con `UTIL_BBDD_UPDATE_GOLDEN=1` y el banco cargado;
  - revisar cada línea del diff contra un ID del plan antes de aceptarlo.
- **[MariaDB/TIMESTAMP]**: el `TIMESTAMP` de MariaDB/MySQL solo admite 1970–2038. No usarlo como destino por defecto de
  un instante; ofrecerlo como alternativa.

## Veredicto final
Veredicto: GO
Pendientes al cierre:
- R-1 a R-3 de TY-11 (C-19 bits, incluido `BIT(n > 64)` → MariaDB; puerta de equivalencia v1 = v2).
- Límite por fila de MariaDB/MySQL (65535 bytes) sin comprobar en el planificador.
- Web B-6/B-7, los 7 tests de `bulk` en Oracle 11 y la publicación de 9.3.0.
