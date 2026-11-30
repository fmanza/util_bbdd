# TRACEABILITY

## Session metadata
- id: 2026-11-30-huecos-g59-g61
- fecha: 2026-11-30
- rama: develop
- skill: new_feature
- fase: PLAN + AUDIT_PLAN

## Prompt issued
Revisa los huecos que tenemos en util_bbdd resuelva G59, G60, G61 y mira si queda alguno más como deuda. plan Y AUDIT_PLAN

## Context supplied
- `util_bbdd_web/docs/plan/UTIL_BBDD_GAPS.md` (G58–G61 abiertos; G7 y G16 informativos)
- `util_bbdd_web/.ai/sessions/2026-11-29-ejecuciones-resultados/PLAN.md` y `TRACEABILITY.md` (E5/E6, P2/P3)
- `.ai/CURRENT_STATE.md` y `.ai/sessions/2026-11-25-i18n-resultados/TRACEABILITY.md` (pendientes de 5.10.0)

## AI output summary
- Verificados G59–G61 contra el código de 5.10.0 (`migrate/`, `analysis/`, `metadata/table_filter.py`).
- Resueltas P2 (origen MySQL usa los transformers de MariaDB) y P3 (el IR no conserva el `fsp`).
- Emitido `PLAN_AUDIT_PLAN.md` v1: bloques A (G59), B (G60), C (G61), deuda restante y decisiones D1–D7.
- Petición del usuario: «incluir toda la deuda en el PLAN y AUDIT_PLAN y proponer fases para su implementación».
- Emitido v2: inventario completo (G58–G61, G7, G16, I-1, I-2, DT-1, DT-2, F5a/F5b, W-1), fases F1–F7 + FW,
  releases 5.11.0–5.14.0 y 6.0.0, decisiones D1–D8, AUDIT_PLAN GO_CONDICIONAL.
- Decisiones del usuario: «D1. Una solo por todo. D8. Hacer ya 6.0.0. El resto lo recomendado» → v3: release única
  6.0.0 con F1–F7, AUDIT_PLAN GO.

## Artefactos generados
| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | .ai/sessions/2026-11-30-huecos-g59-g61/PLAN_AUDIT_PLAN.md | emitido |

## Directrices para Futuras IAs
- **[migrate]**: los `proposals` de `migrate/_compat/type_map_*.py` son texto libre para el aviso, no tipos aplicables; un selector de tipos necesita un catálogo estructurado aparte.
- **[migrate]**: el origen MySQL reutiliza los transformers `MariaDBTo*` (salvo hacia MariaDB); `CanonicalColumn` no guarda la precisión fraccionaria (`fsp`) en 5.10.0.
- **[analysis]**: `prefetch()` (lotes `dot -O`, `render_workers`) solo lo usaba la documentación; `generate_all_tables_graphs_ext` renderizaba grafo a grafo en serie.

## Veredicto final
Veredicto: GO (D1 = una sola release, D8 = 6.0.0 ya; resto recomendado → release única 6.0.0)
Pendientes al cierre:
- IMPLEMENT por fases F1 → F7, con AUDIT_CODE y commit por fase; VERSION 6.0.0 al final.
