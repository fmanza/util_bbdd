# Agentes Disponibles

Registro de agentes especializados en `.github/agents/` para orquestación del flujo de trabajo PLAN → AUDIT_PLAN → IMPLEMENT → AUDIT_CODE → VERSION.

## Invocación

**En Claude Code**:
```
/new-feature
/hotfix
/refactor
/security-review
/audit-code
/tech-debt
/maturity-assessment
/performance-audit-bulk
/performance-audit-dump
/performance-audit-constraints
/documentation-architecture-audit
/doc-generator
/config-review
/version-closure
```

**En Copilot Chat**: Usa `runSubagent` o invoca directamente con nombre del agente.

**En Codex**: el `AGENTS.md` de la raíz (entry point) remite a este registro; invoca el flujo por lenguaje natural.

---

## Agentes por flujo

### 1. **Workflow Director** (`workflow-director.agent.md`)
- **Propósito**: Clasificar solicitudes, validar contexto mínimo, elegir fase siguiente
- **Entrada**: Descripción de tarea por usuario
- **Salida**: Clasificación (new_feature | hotfix | refactor | audit_code | security_review | tech_debt | maturity_assessment | performance_audit | documentation | doc_architecture_audit | config_review | version_closure)
- **Herramientas**: read, search
- **Invocable**: Sí (primer paso del flujo recomendado en Copilot Chat; sin slash command)

### 2. **Plan Architect** (`plan-architect.agent.md`)
- **Propósito**: Preparar PLAN y AUDIT_PLAN, contrastar con código real, detectar riesgos
- **Entrada**: Solicitud con contexto (objetivo, módulos, API, restricciones)
- **Salida**: PLAN (rutas, componentes, tipos, riesgos) + AUDIT_PLAN (veredicto)
- **Herramientas**: read, search
- **Invocable**: Sí (fases new_feature, refactor, tech_debt)

### 3. **Feature Implementer** (`feature-implementer.agent.md`)
- **Propósito**: Ejecutar IMPLEMENT con alcance aprobado, aplicar cambios, validar tests
- **Entrada**: AUDIT_PLAN aprobado + descripción de tarea
- **Salida**: IMPLEMENT (cambios por archivo) + auditoría local
- **Herramientas**: read, edit, search, execute
- **Invocable**: Sí (después de AUDIT_PLAN aprobado)

### 4. **Hotfix Responder** (`hotfix-responder.agent.md`)
- **Propósito**: RCA, fix mínimo, verificación; incidencias P1/P2 sin refactorizar
- **Entrada**: Descripción de bug con impacto
- **Salida**: PLAN + FIX + AUDIT_CODE + VERSION
- **Herramientas**: read, edit, search, execute
- **Política**: Solo fix acotado, prohibido refactorizar u optimizar

### 5. **Code Auditor** (`code-auditor.agent.md`)
- **Propósito**: AUDIT_CODE de implementaciones, revisar bugs, edge cases, contratos
- **Entrada**: Rutas modificadas o cambios propuestos
- **Salida**: Scope, Findings, Compatibility, Coverage, Verdict
- **Herramientas**: read, search
- **Invocable**: Sí (fase AUDIT_CODE)

### 6. **Documentation Reviewer** (`documentation-reviewer.agent.md`)
- **Propósito**: Revisar y auditar documentación completa, ejemplos, gaps, coherencia
- **Entrada**: Alcance (README | ejemplos | APIs | guías | todas)
- **Salida**: PLAN → AUDIT_PLAN → AUDIT_CODE → VERSION (contrato: `.github/prompts/documentation_review.prompt.md`)
- **Herramientas**: read, search
- **Invocable**: Sí (auditoría independiente)
- **Criterios**: Nivel 1 (crítico), Nivel 2 (alto), Nivel 3 (recomendado), definidos en el prompt
- **Prompt Copilot Chat**: `.github/prompts/documentation_review.prompt.md`
- **Slash command**: No disponible en `.claude/commands/` — invocar mediante lenguaje natural en Claude Code

### 6b. **Documentation Generator** (`documentation-generator.agent.md`)
- **Propósito**: GENERAR documentación funcional, técnica, guías (`docs/guides/`) y ejemplos con diagramas Mermaid para util_bbdd
- **Entrada**: Módulo Python objetivo, tipo (`functional` | `technical` | `guides` | `examples` | `both`), directorio destino
- **Salida**: Archivos `.md` en `docs/` + entrada sugerida para `zensical.toml`
- **Herramientas**: read, write, search, web (`--verify-tools`), execute (`--verify-build`)
- **Invocable**: Sí (generación activa, escribe archivos)
- **Diferencia con Reviewer**: Reviewer audita, Generator crea contenido nuevo
- **Prompts base**: `.github/prompts/functional_doc.prompt.md` + `.github/prompts/technical_doc.prompt.md` + `.github/prompts/guide_doc.prompt.md` (guías, siempre en `docs/guides/`)
- **Slash command**: `/doc-generator` (`.claude/commands/doc-generator.md`); también por lenguaje natural en Claude Code
- **Sin APIs de IA externas**: el contenido lo genera el agente en sesión (`SHARED_INSTRUCTIONS.md` § «Estándar de generación documental»). El workflow heredado `doc_agents.yml`, que lo hacía con APIs externas, se retiró el 2026-10-10.

### 7. **Config Reviewer** (`config-reviewer.agent.md`)
- **Propósito**: Revisar y consolidar ficheros de configuración IA, eliminando duplicación entre plataformas
- **Entrada**: Ficheros a revisar (copilot-instructions.md, CLAUDE.md, etc.) + estrategia preferida
- **Salida**: ANÁLISIS (categorización shared/copilot-only/claude-only), PLAN, AUDIT_PLAN, IMPLEMENT, AUDIT_CODE, VERSION
- **Herramientas**: read, search
- **Invocable**: Sí (auditoría de configuración)
- **Criterios**: DRY (sin duplicación), funcionalidad autosuficiente, coherencia de flujos
- **Prompt Copilot Chat**: `.github/prompts/config_review.prompt.md`
- **Slash command**: `/config-review` (`.claude/commands/config-review.md`); en Copilot Chat con `@Config Reviewer`
- **Modo bootstrap**: audita la configuración del proyecto destino tras `bootstrap_ai_config.prompt.md`

### 8. **Security Reviewer** (`security-reviewer.agent.md`)
- **Propósito**: Auditoría de seguridad independiente sobre auth, validación, secretos, logging
- **Entrada**: Rutas o áreas de seguridad crítica
- **Salida**: Executive summary, Scope, Findings, Evidence, Remediation, Residual risk, Verdict
- **Herramientas**: read, search
- **Invocable**: Sí (auditoría independiente)

### 9. **Maturity Assessment** (`maturity-assessment.agent.md`)
- **Propósito**: Evaluar madurez del repositorio completo (estructura, contratos, tests, readiness)
- **Entrada**: Área a evaluar o evaluación completa
- **Salida**: Executive summary, Findings by area, Blockers, Recommendations, Maturity verdict
- **Herramientas**: read, search
- **Invocable**: Sí (auditoría estratégica)

### 10. **Performance Auditor** (`performance-auditor.agent.md`)
- **Propósito**: Auditoría de rendimiento de la carga masiva en tres ámbitos: `bulk/` (INSERT/UPDATE/DELETE, batching, paralelización, memoria, SQL generation), `dump/` (volcado) y desactivación de constraints durante la carga
- **Slash commands**: `/performance-audit-bulk`, `/performance-audit-dump`, `/performance-audit-constraints`
- **Entrada**: Ámbito, módulo objetivo y contexto de operación (BBDD, tamaño de datos, restricciones)
- **Salida**: PLAN (flujo actual + cuellos de botella teóricos) + AUDIT_PLAN (validación de viabilidad) + AUDIT_CODE (hallazgos con % mejora estimado) + VERSION (quick wins + fases)
- **Herramientas**: read, search, web (benchmarks y best practices)
- **Invocable**: Sí (auditoría de rendimiento especializada)
- **Criterios**: en `bulk/`, 10 áreas clave (batching, particionamiento, normalización SQL, conexiones, auditoría, memoria, SQL generation, DB-specific, PK sync, validation); en `dump/`, cuellos CB1–CB8
- **Prompts base**: `performance_audit_bulk`, `performance_audit_dump` (+ `performance_audit_dump_agent`) y `performance_audit_constraints` (+ `performance_audit_constraints_agent`)
- **Pre-requisito**: `engine_readiness_integration` — verificación del engine con `EngineReadinessAdvisor` antes de auditar `bulk`/`dump`, y dónde se muestran sus hallazgos (LOG, documentación, Excel de auditoría); guía en `docs/guides/engine_readiness_usage_guide.md`
- **Diferencia con Code Auditor**: Code Auditor revisa bugs y arquitectura; Performance Auditor audita rendimiento con métricas cuantificables

### 11. **Version Closer** (`version-closer.agent.md`)
- **Propósito**: Cierre de versión, resumir cambios, evidence, impacto, validar sincronización y handoff
- **Entrada**: Sesión completada
- **Salida**: Release notes, Commit messages, Changelog, Rollback strategy, Testing suggestions
- **Validación requerida**: checklist de `.github/instructions/sync.instructions.md`
  (CHANGELOG.md, `pyproject.toml`, `zensical build` sin errores, `TRACEABILITY.md` de la sesión)
- **Herramientas**: read, edit, search — solo edita `CHANGELOG.md`, el `TRACEABILITY.md` de la sesión y los campos de versión de `.github/instructions/sync.instructions.md` § 4; el commit lo propone
- **Invocable**: Sí (final de sesión)

### 12. **Explore** (`explore.agent.md`)
- **Propósito**: Exploración rápida del repositorio, Q&A sin modificaciones
- **Entrada**: Pregunta sobre código, estructura, patrón
- **Salida**: Context, Findings, ubicación de archivos
- **Herramientas**: read, search
- **Invocable**: Sí (Q&A)

---

## Matriz de relaciones

| Fase | Agente | Output | Next |
|------|--------|--------|------|
| CLASIFICACIÓN | Workflow Director | Tipo de tarea | PLAN |
| PLAN | Plan Architect | PLAN + AUDIT_PLAN | IMPLEMENT (si GO) o RETORNO |
| IMPLEMENT | Feature Implementer | Cambios por archivo | AUDIT_CODE |
| AUDIT_CODE | Code Auditor | Hallazgos, Severidad | CORRECCIÓN (si issues) o VERSION |
| AUDITORÍA RENDIMIENTO | Performance Auditor | PLAN + AUDIT_PLAN + AUDIT_CODE + VERSION (hallazgos con % impacto) | BACKLOG / NEXT ITERATION |
| VERSION | Version Closer | Release notes, Changelog | FIN |
| HOTFIX DIRECTO | Hotfix Responder | PLAN + FIX + AUDIT + VERSION | FIN |
| AUDITORÍA INDEPENDIENTE | Security/Documentation/Config/Maturity/Performance Reviewer | Executive summary + Findings | BACKLOG / NEXT ITERATION |

---

## Ejemplo: Invocar Documentation Reviewer

### En Claude Code
```
Necesito revisar toda la documentación de util_bbdd para identificar gaps, ejemplos faltantes y mejorar coherencia.

Usa Documentation Reviewer para:
1. Mapear estado actual de docs (README, guías, ejemplos, docstrings)
2. Identificar ejemplos faltantes por módulo
3. Detectar gaps críticos vs recomendados
4. Proporcionar backlog de mejoras con prioridades
```

### En Copilot Chat
```
/runSubagent Documentation Reviewer

Input: Necesito una auditoría completa de documentación de util_bbdd incluyendo ejemplos faltantes, gaps en guías técnicas y coherencia general.
```

### Output esperado

El definido en `.github/prompts/documentation_review.prompt.md` § «Formato de salida completo»: PLAN, AUDIT_PLAN
(veredicto `GO | GO_CONDICIONAL | NO_GO`), AUDIT_CODE con sus subsecciones (README, funcional, técnica, ejemplos,
Zensical, docstrings, prompts IA) y VERSION con hallazgos por nivel y readiness `PRODUCTION_READY | NEAR_READY | BLOCKED`.

---

## Registro de herramientas restricciones

| Agente | read | write | search | exec | web_fetch |
|--------|------|-------|--------|------|-----------|
| Plan Architect | ✅ | ❌ | ✅ | ❌ | ❌ |
| Feature Implementer | ✅ | ✅ | ✅ | ✅ | ❌ |
| Hotfix Responder | ✅ | ✅ | ✅ | ✅ | ❌ |
| Code Auditor | ✅ | ❌ | ✅ | ❌ | ❌ |
| Documentation Reviewer | ✅ | ❌ | ✅ | ❌ | ❌ |
| Documentation Generator | ✅ | ✅ | ✅ | ✅ (`--verify-build`) | ✅ (`--verify-tools`) |
| Config Reviewer | ✅ | ❌ | ✅ | ❌ | ❌ |
| Security Reviewer | ✅ | ❌ | ✅ | ❌ | ❌ |
| Maturity Assessment | ✅ | ❌ | ✅ | ❌ | ❌ |
| Performance Auditor | ✅ | ❌ | ✅ | ❌ | ✅ (benchmarks) |
| Version Closer | ✅ | ✅ (`CHANGELOG.md`, `TRACEABILITY.md`, campos de versión de `sync.instructions.md` § 4) | ✅ | ❌ | ❌ |
| Explore | ✅ | ❌ | ✅ | ❌ | ❌ |
| Workflow Director | ✅ | ❌ | ✅ | ❌ | ❌ |

---

## Bootstrap a otro proyecto (cross-project)

Para **trasladar este sistema de instrucciones IA a otro proyecto** (incluso de otro lenguaje y
arquitectura) usa el prompt `bootstrap_ai_config` y, como auditor del resultado, el agente
**Config Reviewer**.

- **Prompt**: [`.github/prompts/bootstrap_ai_config.prompt.md`](prompts/bootstrap_ai_config.prompt.md)
- **Auditor**: `config-reviewer.agent.md` (DRY + referencias huérfanas)
- **Método y dirección**: modelo **PULL** — se invoca **desde el proyecto destino**, apuntando a
  este repo como plantilla de solo lectura. El lenguaje/arquitectura del destino es un **parámetro**.
- **Capas**: A (copiar verbatim) · B (copiar + reescribir dominio) · C (regenerar) · D (excluir).

Ver el detalle completo de rutas, contexto obligatorio/opcional y mapeo por plataforma
(Claude / Gemini / Copilot / Cursor / Codex) en el propio prompt.

---

## Configuración

Personalizaciones por contexto:
- **Prompts**: `.github/prompts/*.prompt.md` — un contrato de salida por flujo:
  - Gemelos de los slash commands: `new_feature`, `hotfix`, `refactor`, `audit_code`, `security_review`, `tech_debt`, `maturity_assessment`, `performance_audit_bulk`, `performance_audit_dump`, `performance_audit_constraints`, `doc_architecture_audit` (`/documentation-architecture-audit`, con su skill), `config_review`, `version_closure`
  - 2 flujos operativos de agente: `performance_audit_dump_agent`, `performance_audit_constraints_agent`
  - Documentación: arquetipos `functional_doc`, `technical_doc`, `guide_doc`, `example_doc`, `architecture_doc`, `landing_doc`, `onboarding_dev`, `normative_traceability`, `zensical_nav_update` (apoyo de `/doc-generator`) y `documentation_review`
  - Proyectos derivados: `web_project_bootstrap` (crea `util_bbdd_web`, la aplicación web multiusuario que consume esta librería, con su configuración IA y su roadmap por fases)
  - Apoyo: `bootstrap_ai_config`, `engine_readiness_integration` (pre-requisito de las auditorías de rendimiento) y el análisis de reutilización `code_reusability_architecture` (+ `_quick`; guía en `docs/guides/code_reusability_analysis_guide.md`)
  - Diseño acotado (solo PLAN + AUDIT_PLAN): `doc_markdown_feature` (formato Markdown de `DatabaseDocumentation` con Mermaid ER, paginación, trazabilidad para IA, Zensical, descarga y versionado)
  - Diseño acotado (**ejecutado en v0.29.0**, se conserva como referencia): `audit_module` (módulo de auditoría centralizado para `bulk`/`dump`/`migrate`; ADR-002; línea base en `.ai/audit/audit_module_baseline_inventory.md`, con las rutas anteriores al traslado)
  - Sin conteos fijos: el listado real es la carpeta.
- **Instrucciones**: `.github/instructions/*.instructions.md` — reglas por tipo de archivo
- **Skills**: `.github/skills/*/SKILL.md` — flujos largos con fases propias: `documentation-architecture-audit` (usada por su command y su prompt) y `drivers-connections-audit` (cerrada en v0.39.1; registros en `.ai/audit/drivers_connections/`)
- **Hooks**: `.claude/settings.json` — hooks PostToolUse (ruff check, mypy, recogida de pytest)
- **Entry points**: `CLAUDE.md`, `.github/copilot-instructions.md`, `GEMINI.md`, `.cursorrules`, `AGENTS.md` (raíz, Codex)

Modificar un agente: editar su archivo `.agent.md` en `.github/agents/`.

---

## Nota: Asimetría slash commands ↔ agentes

Los **slash commands** de Claude Code (`.claude/commands/`) cubren 14 flujos (new-feature, hotfix, refactor, audit-code, security-review, tech-debt, maturity-assessment, performance-audit-bulk, performance-audit-dump, performance-audit-constraints, documentation-architecture-audit, doc-generator, config-review, version-closure); cada uno es un envoltorio fino sobre su prompt gemelo, salvo `/doc-generator`, que envuelve al agente Documentation Generator: su contrato es la sección «Formato de salida al usuario» del agente.

Los **agentes** (`.github/agents/`) son 13: 10 que respaldan los slash commands (`plan-architect`, `feature-implementer`, `hotfix-responder`, `code-auditor`, `security-reviewer`, `maturity-assessment`, `performance-auditor`, `config-reviewer`, `version-closer`, `documentation-generator`) más `documentation-reviewer`, `explore` y `workflow-director` (clasificador, primer paso del flujo en Copilot Chat). `documentation-reviewer` no tiene slash command: se invoca por lenguaje natural (Claude Code) o mediante su prompt (Copilot Chat).

Gobernanza entre plataformas: [`SHARED_INSTRUCTIONS.md`](SHARED_INSTRUCTIONS.md) § «Gobernanza de plataformas IA».

---

*Actualizado: 2026-12-17*
