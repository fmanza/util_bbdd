# Instrucciones para Gemini Code Assist — util_bbdd

Este fichero proporciona especialización para Gemini Code Assist al trabajar con el repositorio `util_bbdd`.

---

## ⚠️ Contexto previo obligatorio

- **`.github/SHARED_INSTRUCTIONS.md`** — Fuente canónica: arquitectura de util_bbdd, SOLID, calidad,
  comandos, documentación, flujo de trabajo, Conventional Commits. **Esta es la base** y se importa:

@./.github/SHARED_INSTRUCTIONS.md

- **Este fichero** — Especialización para Gemini Code Assist únicamente.

---

## Flujo de Trabajo Recomendado

Para cambios no triviales: `PLAN → AUDIT_PLAN → IMPLEMENT → AUDIT_CODE → VERSION` (`SHARED_INSTRUCTIONS.md`
§ «Flujo de trabajo»).

Los prompts de cada flujo están en `.github/prompts/` (`new_feature`, `hotfix`, `refactor`,
`audit_code`, `version_closure`…) y los roles en `.github/AGENTS.md`.

---

## Reglas específicas para Gemini

- **Tipado**: type hints en las funciones y métodos públicos nuevos; el código debe pasar `mypy` con la
  configuración de `pyproject.toml` (no uses `--strict`: no es el perfil del proyecto).
- **Estilo, logging, f-strings y excepciones**: aplica `SHARED_INSTRUCTIONS.md` § «Principios de diseño»
  y la jerarquía de `util_bbdd._core.exceptions`.
- **Comandos**: usa exactamente los de `SHARED_INSTRUCTIONS.md` § «Comandos de desarrollo».
- Verificación contra el código real: `SHARED_INSTRUCTIONS.md` § «Verificación contra el código real».

---

## Sincronización y bootstrap

- Cambios en reglas comunes: sigue `SHARED_INSTRUCTIONS.md` § «Gobernanza de plataformas IA».
- Trasladar esta configuración a otro proyecto: [`bootstrap_ai_config.prompt.md`](.github/prompts/bootstrap_ai_config.prompt.md)
  (modelo PULL, se invoca desde el proyecto destino).

---

*Actualizado: 2026-12-17*
