# Guía de uso de Codex (OpenAI)

## 1. Objetivo

Configurar y usar la extensión Codex de OpenAI para generar documentación y código en `util_bbdd` con prompts explícitos.

## 2. Requisitos Previos

- VS Code instalado (versión 1.85+)
- Cuenta de OpenAI con acceso a la API de Codex
- Extensión "Codex" de OpenAI instalada en VS Code
- Repositorio `util_bbdd` clonado localmente
- API Key de OpenAI disponible

## 3. Pasos

### Paso 1 — Instalar la extensión

Instalar la extensión oficial de Codex desde el Marketplace de VS Code y autenticarse según la documentación de
OpenAI. *Pendiente de verificación: el identificador de la extensión y sus ajustes (antes figuraban
`openai.codex`, `codex.apiKey` y `codex.model`, no comprobados contra la extensión actual).*

### Paso 2 — Entender qué archivos lee Codex automáticamente

Codex carga automáticamente el `AGENTS.md` de la **raíz** del repositorio, que remite al resto:

| Archivo | Propósito |
|---|---|
| `AGENTS.md` (raíz) | Entry point de Codex: contexto obligatorio, flujo y reglas específicas |
| `.github/SHARED_INSTRUCTIONS.md` | Arquitectura, SOLID y políticas comunes |
| `.github/AGENTS.md` | Registro de agentes y flujos especializados |
| `pyproject.toml` | Versión, Python soportado, herramientas reales |
| `.github/instructions/` | Reglas por ruta o tipo de archivo |

### Paso 3 — Flujo de trabajo recomendado

La misma secuencia que el resto de plataformas (`AGENTS.md` de la raíz):

```
PLAN → AUDIT_PLAN → IMPLEMENT → AUDIT_CODE → VERSION
```

Codex no tiene slash commands ni agentes con nombre: el flujo se aplica por lenguaje natural con su prompt de
`.github/prompts/` (p. ej. `Lee y aplica .github/prompts/new_feature.prompt.md …`).

Nunca pedir código sin haber dado el contexto del módulo real.

### Paso 4 — Generar documentación funcional

```text
Lee src/util_bbdd/managers/sync_mgr.py y genera documentación funcional
siguiendo las instrucciones del archivo .github/prompts/functional_doc.prompt.md.
Guarda el resultado en docs/functional/managers_sync.md.
```

### Paso 5 — Generar documentación técnica con Mermaid

```text
Usando el prompt en .github/prompts/technical_doc.prompt.md, genera documentación
técnica para src/util_bbdd/bulk/crud.py. Tipo de diagrama: flowchart TD.
Guarda en docs/api/bulk_crud.md y añade la entrada en zensical.toml.
```

### Paso 6 — Diferencias con Claude Code y Copilot Chat

| Aspecto | Codex | Claude Code | Copilot Chat |
|---|---|---|---|
| Contexto inicial | `AGENTS.md` (raíz) automático | `CLAUDE.md` automático | `copilot-instructions.md` automático |
| Slash commands | No | Sí (`/new-feature`, etc.) | Agentes de `.github/agents/` (se eligen por nombre) |
| Ejecución de tests | Manual | Manual (los hooks solo recogen los tests) | Manual |
| Mejor para | Módulo concreto con prompt explícito | Flujos completos | Auditorías y revisiones |

## 4. Verificación

```bash
# Validar build de documentación — Zensical es el único generador (lee zensical.toml)
zensical build --strict
```

Si el build pasa sin errores, la documentación generada es válida. Revisar visualmente con:

```bash
# Servidor local (Zensical)
zensical serve
```

Navegar a `http://127.0.0.1:8000` y comprobar la nueva página.

## 5. Variantes y Solución de Problemas

| Error / Síntoma | Causa probable | Solución |
|---|---|---|
| Error de autenticación | API Key incorrecta o expirada | Regenerar la API Key en `platform.openai.com` y actualizar la configuración de VS Code |
| Codex inventa módulos o APIs | Prompt sin contexto del código real | Incluir el contenido del archivo fuente en el prompt o pegar el código directamente |
| `zensical build` falla | Documentación con rutas incorrectas o links rotos | Revisar las rutas relativas del `.md` generado; corregir referencias a archivos fuera de `docs/` |
| Diagrama Mermaid no válido | Sintaxis incorrecta generada por el modelo | Validar en [mermaid.live](https://mermaid.live); pedir regeneración con restricciones más explícitas |
