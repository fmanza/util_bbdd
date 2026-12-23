# TRAZABILIDAD

## Metadatos de la sesión
- id: 2026-12-22-release-940
- fecha: 2026-12-22
- rama: develop
- skill: version-closure
- fase: PLAN + AUDIT_PLAN + IMPLEMENT (L-1 a L-4) + L-5 (publicación, confirmada: «Sí, publícala»)

## Solicitud recibida
«Cierra la versión 9.4.0». Decisiones D-1 a D-3: «Sí, todas con la opción recomendada». Durante IMPLEMENT el
responsable pidió ampliar la integración: banco levantado («Hazlo», «Levanta Oracle 11 y prueba»).

## Contexto aportado
- `.ai/HANDOFF.md` (pendiente 3), sesión `2026-12-21-r5-retirar-v1` y `.github/prompts/version_closure.prompt.md`.

## Resumen de lo ejecutado por la IA
- **L-1, verificación**:
  - ruff y `ruff format --check`: limpios;
  - mypy: solo los 2 errores anteriores a R-5 (416 ficheros);
  - `pytest` completo: 8863 passed, 868 skipped, 0 failed (`build/logs/r940_pytest.txt`);
  - diagrama de capas: pasa con 415 ficheros (el SVG solo cambiaba el fin de línea y se descartó);
  - `python -m build`: wheel y sdist 9.4.0. El wheel no contiene `type_map_*` ni `_type_mapping`. En un venv limpio,
    `UTIL_BBDD_TYPE_ENGINE=v1` produce el aviso y el plan de Oracle a PostgreSQL da `BIGINT` y `TIMESTAMP(3)`;
  - integración de migración y tipos contra el banco (5 motores): 148 passed, 1 skipped (`EXTENDED`, aparte)
    (`r940_integracion.txt`);
  - Oracle `EXTENDED`: 1 passed (`r940_integracion_extended.txt`);
  - Oracle 11.2 en modo thick (`bulk`, `dump`, índices): 65 passed, 41 skipped, 0 failed (`r940_oracle11.txt`).
    Las 65 que pasan coinciden con las de 9.3.0. Las omisiones son todas de entorno: el contenedor no tiene URL de
    PostgreSQL, ni `graphviz`, `sqlglot` o el paquete `mariadb`.
- **L-2, campos de versión**:
  - `pyproject.toml` 9.4.0 y CHANGELOG `[9.4.0] - 2026-12-22`;
  - README, `docs/index.md`, `docs/roadmap.md` y el pie de figura de `docs/architecture.md`;
  - `.ai/CURRENT_STATE.md`, `.ai/HANDOFF.md`, `SESSIONS_DIGEST.md` e `INDEX.md`;
  - `test_docs_version.py`: 6 passed.
- **L-3**: `TRACEABILITY.md` de R-5 (CLOSED) y el de esta sesión.
- **L-4**: commit `release: v9.4.0 - motor de tipos v1 retirado (R-5 de TY-11)` en `develop`, sin push.
- **L-5**: PR #49 con la CI en verde (Ubuntu y Windows, paquete, documentación), fusionada con commit de merge
  (`b6f61dc8`); tag `v9.4.0`; `docs-release.yml` creó la release con el ZIP y se subieron el wheel recompilado desde
  `main` (mismos ficheros que `src`) y su `.sha256` (`e11aa496…`, comprobado al descargarlo), con el CHANGELOG como
  notas; `develop` sincronizada con `main` y `release/9.4.0` borrada.
- **D-1**: la web sigue en 9.3.0, porque 9.4.0 no le cambia nada.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| PLAN + AUDIT_PLAN | `.ai/sessions/2026-12-22-release-940/PLAN_AUDIT_PLAN.md` | aprobado (D-1 a D-3: a) |
| Logs de verificación | `build/logs/r940_*.txt` | local (no versionado) |
| Wheel y `.sha256` | release `v9.4.0` de GitHub | publicados |

## Directrices para Futuras IAs
- **[release/banco]**: el banco (`docker-compose.bench.yml`) se levanta sin pedir nada si `UTIL_BBDD_BENCH_PASSWORD`
  está en el entorno. URLs: `source scripts/bench_env.example.sh`. El Oracle `EXTENDED` va en
  `docker-compose.bench-oracle-extended.yml`, con el mismo proyecto. Que no haya contenedores no significa que no se
  pueda: levántalos antes de recortar la integración.
- **[release/oracle11]**: Oracle 11 se prueba con
  `bash .ai/sessions/2026-12-20-p09-oracle-tuplas/scripts/oracle11/run.sh tests -m integration -q -rs -k "oracle and (bulk or dump or index_owner)"`.
  El número de omisiones cambia según las pruebas nuevas y las dependencias de la imagen. Lo que se compara son las
  que pasan y los 0 fallos.
- **[release/campos]**: en una MINOR de la librería hay que tocar `pyproject.toml`, CHANGELOG, README (líneas de
  versión, `@vX.Y.Z` y «Current Version»), `docs/index.md`, `docs/roadmap.md` (vigente, «En curso», título de la
  serie y fila), el pie de figura de `docs/architecture.md`, `.ai/CURRENT_STATE.md` y `.ai/HANDOFF.md`.
  `tests/unit/test_docs_version.py` comprueba los principales.

## Veredicto final
CLOSED
