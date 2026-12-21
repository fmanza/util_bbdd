# Notas de R-4 (motor de tipos v2 por defecto)

## Commits

| Commit | Qué |
|---|---|
| `2be8f4a3` | PLAN + AUDIT_PLAN |
| `2f8e370d` | `refactor(migrate)`: v2 por defecto, aviso de v1, `MIGRATE_TYPE_ENGINE_INVALID`, puerta regenerada con v2, documentación |

## Decisiones aplicadas (D-1 a D-7, todas a)

- **D-1**: `_gate.check_snapshot` reescribe con `UTIL_BBDD_UPDATE_GATE=1` solo en v2; v1 siempre compara. Regenerar la
  puerta, la cobertura de lectores y las sondas con v2 no cambió ninguna fixture.
- **D-2**: v1 = v2 estricto hasta R-5. Una corrección de tipos sigue tocando el transformer o el mapa de v1 y el
  escritor de v2, como F-1 a F-4.
- **D-3**: `UTIL_BBDD_TYPE_ENGINE` documentada como respaldo temporal fuera de la API estable, en
  `docs/guides/ddl_migration_guide.md` § 5.1 y en `troubleshooting.md`.
- **D-4**: `InvalidArgumentError` con `code="MIGRATE_TYPE_ENGINE_INVALID"` y `params={"value", "supported"}`. Sale la
  excepción privada de `test_error_codes.py`, y `docs/api/error_codes.md` se regenera con `scripts/gen_error_codes.py`.
- **D-5**: `WARNING` en `util_bbdd.migrate.planner`, una vez por instancia, solo con `v1`. El planificador no tenía
  logger: ahora tiene `self.logger` (regla de logging de SHARED).
- **D-6**: R-5 en la versión siguiente a 9.3.0. Así figura en el CHANGELOG (`### Deprecated`), en la guía y en el texto
  del aviso.
- **D-7**: la prueba de Oracle `EXTENDED` no se ejecutó en R-4. Se ejecutó el 2026-12-21, tras D-6: 1 passed con v2 y con
  v1 (ver `TRACEABILITY.md`).

## Verificaciones

- ruff, ruff format y mypy completo (428 ficheros): limpios.
- `tests/unit/migrate` y `test_error_codes.py`: 2762 passed, 2 skipped.
- Suite completa sin URLs de banco: 9147 passed, 843 skipped (`build/logs/r4_pytest.txt`).
- Banco: IR de `migrate`, tipos extremo a extremo, fidelidad de volcado, vistas y filtro de tablas.
  - Sin variable (v2): 133 passed en 417 s.
  - Con `UTIL_BBDD_TYPE_ENGINE=v1`: 133 passed en 266 s.
  - Los 2 warnings son `SAWarning` de SQLAlchemy al reflejar `INTERVAL YEAR TO MONTH` de Oracle en la fidelidad de
    volcado. Ya existían y no dependen del motor.
- Antes de cambiar el valor por defecto, vistas y filtro de tablas con v2 y con v1: 51 passed cada uno.
- `zensical build --strict` sin incidencias (`build/logs/r4_zensical.txt`); `gen_error_codes.py --check` al día.

## AUDIT_CODE

- **Correcto**:
  - `type_engine()` solo cambia el valor por defecto: `""` y `"v2"` → v2, `"v1"` → v1, y el resto falla;
  - `type_writer` y `_column_for` no cambian;
  - MariaDB ↔ MySQL sigue sin escritor.
- **Contrato**: sin cambios de firma. El error nuevo sigue siendo `ValueError`, y el texto empieza igual
  (`UTIL_BBDD_TYPE_ENGINE='v3' no es válido`), así que un `match` anterior sigue casando.
- **Tests**: valor por defecto, `" V1 "` con espacios y mayúsculas, código y `params` del error, aviso solo con v1 (y
  ninguno sin variable o con v2) y escritor con la variable ausente.
- **Sin hallazgos bloqueantes.** Riesgo residual: un tipo real que no esté ni en los dorados ni en las sondas. Lo
  mitigan el respaldo documentado y el banco con los dos motores.
