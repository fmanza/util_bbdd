# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-20-ola16-pendientes
- fecha: 2026-12-20
- rama: develop
- skill: new_feature (planificación)
- fase: PLAN + AUDIT_PLAN

## Solicitud recibida
1. (2026-12-20) «Pendiene de la ola 16. PLAN y AUDIT_PLAN»
2. (2026-12-20) «Incluir Backlog con condición de entrada (Fase B), una sesión por elemento:»
3. (2026-12-20) «Sí, apruebo con tus recomendaciones y súbelo. D-1, URLs de los motores de prueba: las sacas tu»

## Contexto aportado
- Ver `00_CONTEXT_SNAPSHOT.md`.

## Resumen de lo ejecutado por la IA
- Contraste con el código: tamaño de mapas (12 ficheros, 2793 líneas) y transformers (14, 2609); integración de L5 solo
  MariaDB → PostgreSQL; Oracle del banco en `STANDARD`; la condición de entrada de D-06 ya se cumple.
- PLAN_AUDIT_PLAN emitido: bloques I (integración), R (TY-11 por etapas R-0 a R-5) y B (Fase B, una sesión por
  elemento, B-1 a B-7); decisiones D-1 a D-6.

## Artefactos generados
| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` | emitido |

## Veredicto final
Veredicto: GO (aprobado el 2026-12-20; D-1 = b, D-2 a D-6 según recomendación)

## Directrices para Futuras IAs
- **[migrate/TY-11]**: la puerta de equivalencia v1 = v2 compara DDL, avisos, `type_choices`, `value_adapters` y huella,
  no solo el DDL: `type_choices.py` y `_oracle_strings.py` comparten reglas con los mapas.
- **[banco/Oracle]**: `MAX_STRING_SIZE=EXTENDED` es irreversible en una base; usar un contenedor y un volumen propios.
- **[Fase B]**: una sesión por elemento, abierta solo cuando se cumple su condición de entrada (§ 4 del plan).
