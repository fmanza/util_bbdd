# 🎯 Estándares y control de calidad - util_bbdd

## Estilo de código

- **Formateador:** `ruff format` (longitud de línea: 120; comillas dobles, `quote-style = "double"`)
- **Linter:** `ruff check` (`extend-select`: E, W, F, I, B, C4, UP; `ignore`: E501)
- **Comprobación de tipos:** `mypy` (`check_untyped_defs = true`; `no_implicit_optional = true`)
- **Orden de imports:** regla isort de `ruff` (`known-first-party`: util_bbdd; `combine-as-imports`: true)
- **Python:** `requires-python` de `pyproject.toml` (hoy `>=3.15`, única versión soportada y probada en el CI)

## Tipado

- **Toda la API pública** lleva anotaciones de tipo completas
- **Alias de tipo** en `_core/types.py` (RowOrNone, Rows, QueryParams, etc.)
- **Protocols** en `_core/contracts.py` para definir interfaces
- **Ningún `Any` sin justificar** (documenta el motivo, como en un `# type: ignore`)
- **Marcador `py.typed`** presente → librería tipada conforme a PEP 561

## Estándares de pruebas

- **Framework:** pytest ≥9.0
- **Pruebas asíncronas:** pytest-asyncio
- **Cobertura:** ≥90 % en la API pública (actual: ~94 %)
- **Sin servicios externos:** todos los tests deben estar aislados (SQLite en memoria, fixtures, mocks)
- **Fixtures:** en `tests/conftest.py` (estado compartido)
- **Nombres:** `test_<módulo>_<escenario>.py`
- **Número de tests:** ver `.ai/CURRENT_STATE.md` (se actualiza en cada cierre de versión)

## Documentación

- **Docstrings:** estilo Google (módulo, clase, función)
- **Zensical:** único generador (`zensical.toml`; `zensical build --strict` / `zensical serve`, también en el CI)
- **CHANGELOG.md:** SemVer ([major.minor.patch]) con Conventional Commits
- **Arquitectura:** `.ai/architecture.md` actualizado con cambios estructurales
- **Build limpio:** `zensical build --strict` sin errores ni warnings antes de publicar

## Commits y versionado

- **Commits:** `<tipo>(<ámbito>): <mensaje>` (Conventional Commits)
- **Tipos:** los de `.github/SHARED_INSTRUCTIONS.md` § «Formato de commits» (`feat`, `fix`, `hotfix`, `security`, `perf`, `refactor`, `test`, `docs`, `chore`, `release`)
- **Ámbitos (scope):** `managers`, `query`, `metadata`, `connection`, `async`, `bulk`, `audit`, `migrate`, `dump`, `comparar`, `analysis`, `doc`
- **Etiquetas:** `vX.Y.Z` (SemVer)
- **Nada directo a `main`:** se integra por PR (develop → main)

## Estabilidad de la API

- **Cambios incompatibles:** solo en versión MAJOR (SemVer desde 1.0.0: `.github/SHARED_INSTRUCTIONS.md` § «API pública recomendada»), con PLAN + AUDIT + GO explícito y guía de migración en el CHANGELOG
- **Obsolescencia (deprecation):** emitir un aviso y esperar al menos una versión MINOR antes de retirar
- **Envoltorios heredados (legacy):** mantener solo los puntos de entrada cuyo coste de soporte siga siendo razonable

## Seguridad

- **Inyección SQL:** usar siempre consultas parametrizadas (SQLAlchemy Core)
- **Credenciales:** nunca registrar contraseñas en el log; usar pools de conexión; `masked_pass` nunca se envía al servidor
- **Rastro de auditoría:** toda modificación queda registrada con usuario y fecha/hora
- **Seguridad entre hilos:** `AuditManager` usa un lock por ruta en modo paralelo

## Control de calidad

- Comandos: `.github/SHARED_INSTRUCTIONS.md` § «Comandos de desarrollo» (todos en verde antes de cerrar IMPLEMENT).
- Estado medido (tests, versión): `.ai/CURRENT_STATE.md`.
- Complejidad cognitiva: reporters ≤4; emitters ≤15.
