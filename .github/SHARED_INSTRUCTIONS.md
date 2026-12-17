# Instrucciones Compartidas: Copilot Chat + Claude Code + Gemini + Codex + Cursor

Configuración unificada para trabajar en `util_bbdd` con asistentes de código.
Las reglas de cada plataforma solo deben añadir especialización; esta página es la
fuente común para arquitectura, calidad, pruebas y documentación.

---

## Rol esperado

Actúa como senior de ingeniería Python especializado en:
- Operaciones de bases de datos: conexiones pooled, CRUD en lote, introspección y documentación de esquemas.
- Diseño de librerías multimotor (MariaDB, MySQL, Oracle, PostgreSQL, SQLite, SQL Server, HSQLDB).
- Programación asíncrona con `asyncio` y drivers async (`asyncpg`, `aiosqlite`, `aiomysql`).
- Procesamiento de datos con `pandas` y SQLAlchemy.
- Testing determinista con `pytest` sin servicios externos (SQLite en memoria).
- Documentación de librerías Python con Zensical (`zensical.toml`).

---

## Proyecto: util_bbdd

`util_bbdd` es una librería Python para operaciones con múltiples motores de base de datos:
conexiones pooled (sync/async), CRUD masivo, auditoría, introspección de esquemas, comparación
entre esquemas, migración DDL entre motores, generación de documentación y visualización de relaciones.

**Versión canónica**: consultar `pyproject.toml` antes de cerrar releases.
**Python**: `>=3.15` según `pyproject.toml`.

### Capacidades principales

- **Managers sync/async**: `SyncDatabaseManager` y `AsyncDatabaseManager` con pool de conexiones.
- **Bulk CRUD**: inserciones, actualizaciones y borrados masivos desde `pandas.DataFrame`.
- **Metadatos e introspección**: listar tablas, columnas, índices, DDL por motor; soporta
  MariaDB, MySQL, Oracle, PostgreSQL, SQLite, SQL Server, HSQLDB.
- **Migración DDL**: `MigrationPlanner` traduce esquemas completos entre motores (Oracle, MariaDB,
  SQL Server, PostgreSQL como origen o destino).
- **Comparación de esquemas**: `SchemaComparator` + reporters (SQL, HTML, Word, Excel, Markdown).
- **Documentación de BD**: genera documentación en Word, Excel, HTML o Markdown (con diagramas Mermaid, trazabilidad y
  cambios entre generaciones) a partir de metadatos reales.
- **Análisis de relaciones**: grafos con Graphviz (`GraphvizRelationshipGraphExt`).
- **Validadores y query registry**: `QueryRegistry`, `QueryResolver`, validadores de parámetros.

---

## Arquitectura real

```text
src/util_bbdd/
  managers/             # SyncDatabaseManager, AsyncDatabaseManager
  bulk/                 # bulk_crud, AuditManager
  dump/                 # Volcado de datos entre esquemas/motores (orden FK, constraints, informe Excel)
  migrate/              # MigrationPlanner: migración DDL entre motores (extractors, IR, emitters)
  metadata/             # CatalogSource/SchemaSnapshot (lectura por lotes), CatalogDialect por motor, reflection
  comparar/             # SchemaComparator, SchemaDiff, reporters (SQL/HTML/Word/Excel/MD)
  doc/                  # Generación de documentación (Word, Excel, HTML con Jinja2, Markdown)
  connection/           # build_conn_params, params builder, configs por motor
  factory/              # ConnectionFactory, PoolFactory
  query/                # QueryRegistry, QueryResolver, query execution
  validators/           # Validadores de parámetros de queries
  audit/                # Auditoría común de bulk/dump/migrate: AuditEvent, AuditSink, CSV heredado (ADR-002)
  progress/             # Progreso y cancelación cooperativa de las operaciones largas (ProgressEvent, CancellationToken)
  analysis/             # GraphvizRelationshipGraphExt, grafos de relaciones
  executors/            # Ejecutores de queries (sync/async)
  results/              # Row, Rows, RowOrNone, QueryResult
  core/                 # capabilities.py (capacidades por motor)
  _core/                # exceptions.py (jerarquía centralizada de excepciones)
  _drivers/             # get_supported_db_types, detección de drivers
  data/                 # database_types.json, sql_queries.json (datos empaquetados)
  models.py             # Modelos de datos compartidos
  async_utils.py        # maybe_await
  __init__.py           # API pública
```

### Responsabilidades por módulo

| Módulo | Responsabilidad |
|---|---|
| `managers/` | Ciclo de vida de conexión: init, pool, cierre; operaciones de BD |
| `bulk/` | CRUD masivo desde DataFrame con auditoría y generación de SQL |
| `dump/` | Volcado de datos entre esquemas/motores con orden por dependencias FK |
| `migrate/` | Migración DDL entre motores (`MigrationPlanner`) |
| `metadata/` | Introspección de esquemas por lotes (`CatalogSource` → `SchemaSnapshot`, una consulta por tipo de objeto y schema), DDL e inventario; único punto con SQL de catálogo e `Inspector` (ADR-003; `.github/instructions/architecture.instructions.md` § Reglas de acceso a metadatos) |
| `comparar/` | Comparación de dos esquemas; diff estructurado; reporters por formato |
| `doc/` | Documentación de BD en Word, Excel, HTML (Jinja2) y Markdown (Mermaid, `catalog.json`, trazabilidad, cambios) |
| `connection/` | Construcción de parámetros y configuración de conexión por motor |
| `factory/` | Factory de conexiones y pools; abstracción de engine SQLAlchemy |
| `query/` | Registry de queries nombradas, resolver, parámetros |
| `validators/` | Validación de parámetros de queries antes de ejecución |
| `progress/` | Contrato común de progreso (`on_progress`) y cancelación cooperativa (`cancel_token`) de las operaciones largas (capa 2; solo importa `_core`) |
| `audit/` | Punto canónico de la auditoría de `bulk`, `dump` y `migrate` (capa 3; no importa a sus consumidores: cada uno tiene su adaptador a `AuditEvent`) |
| `analysis/` | Grafos de relaciones entre tablas (Graphviz) |
| `results/` | Tipos de retorno: `Row`, `Rows`, `RowOrNone`, `QueryResult` |
| `_core/` | Jerarquía de excepciones canónica |

### API pública recomendada

La raíz exporta solo los 13 puntos de entrada y sus resultados (API 3.x); el resto se importa desde su submódulo
público (`exceptions`, `audit`, `progress`, `metadata`, `connection`, `factory`, `async_utils`, `analysis`). Desde 1.0.0 la API
pública sigue SemVer: un cambio incompatible en la raíz o en esos submódulos exige versión MAJOR. Tabla de rutas:
`docs/guides/api_1_0_migration.md`.

```python
from util_bbdd import (
    SyncDatabaseManager,
    AsyncDatabaseManager,
    BulkCrud,
    DumpOrchestrator,
    MigrationPlanner,
    SchemaComparator,
    DatabaseException,
)
from util_bbdd.connection import build_conn_params
from util_bbdd.exceptions import QueryNotFoundError

# Ejemplo: conexión y listado de tablas
manager = SyncDatabaseManager(
    db_type="postgresql",
    conn_params={"host": "localhost", "port": 5432, "user": "usr", "password": "pwd", "database": "mydb"},
)
tables = manager.get_tables()
manager.close()
```

---

## Principios de diseño

### Operaciones de bases de datos
- Usa `sqlalchemy` como capa de abstracción; no construyas SQL raw en la capa de managers.
- Valida `db_type` al inicio; lanza `InvalidDatabaseType` antes de intentar conexión.
- Parámetros de conexión via `conn_params: dict`; usa `build_conn_params()` para normalizar.
- Cierres explícitos: llama siempre a `manager.close()` o usa el manager como context manager.
- Pool habilitado por defecto en ambos managers (`use_pool=True`); desactivable con `use_pool=False`.

### Procesamiento de datos
- Usa `pandas.DataFrame` para operaciones masivas (bulk insert, bulk update, bulk delete).
- Retorna `Rows` (lista de tuplas), `Row` (tupla) o `RowOrNone` según la cardinalidad esperada (`results/types.py`).
- Para metadatos, lee por lotes con `get_schema_metadata()` / `MetadataSource` (ADR-003); no hagas SQL de introspección fuera de `metadata/`.

### SOLID operativo
- **SRP**: cada servicio tiene una razón de cambio principal.
- **OCP**: nuevas familias de archivos o instrucciones IA deben añadirse con
  generadores o listas de soporte acotadas, sin reescribir el workflow completo.
- **LSP**: cualquier componente inyectado debe respetar el contrato esperado por
  managers y CLIs.
- **ISP**: evita servicios "todo en uno"; prefiere métodos pequeños.
- **DIP**: la orquestación debe depender de servicios claros, no de detalles de IO
  duplicados en varias capas.

### OOP y estado
- Mantén el estilo basado en clases para servicios y CLIs.
- Funciones a nivel de módulo solo para utilidades compartidas pequeñas, como
  `get_logger`.
- Evita estado global mutable.
- Usa `ClassVar` para constantes de clase.

### Logging
- Las clases con lógica deben tener `self.logger: logging.Logger`.
- En servicios (`managers/`, `bulk/`, `metadata/`), pasa logger como parámetro si es necesario.
- En handlers de error inesperado, usa `exc_info=True`.
- Evita `print()` en la librería; solo permitido en scripts de ejemplo/CLI externos.

### Formato de cadenas
- Usa f-strings para strings con parámetros.
- Evita `.format()`, `%` formatting y concatenación para interpolación.
- Strings estáticos, docstrings y ejemplos sin parámetros están permitidos.

---

## Calidad y pruebas

### Comandos de desarrollo

Entorno de referencia (el del CI): `pip install -e ".[dev-full]"` (dev, docs, todos los drivers y `test-drivers`)
más Graphviz del sistema (`dot` en el PATH) y, en Linux, `libmariadb-dev`. Con menos, unos 95 tests fallan por drivers
que faltan, otros módulos se saltan enteros y los recuentos de `pytest` y los errores de `mypy` no son comparables
entre equipos; `tests/conftest.py` avisa en la cabecera y junto a los recuentos si faltan dependencias de `dev`.

```bash
python -m ruff check src tests
python -m ruff format src tests
python -m mypy src tests/unit/test_protocol_conformance.py   # el segundo verifica Protocols de la Regla #6 (docs/architecture.md)
python -m pytest
python -m build
zensical build --strict   # único generador (CI); lee zensical.toml
python scripts/build_docs_zip.py   # build + ZIP offline en dist/util_bbdd-docs-{version}.zip
python scripts/gen_arquitectura_capas.py   # regenera el diagrama de capas e imports (falla si no coincide con el código)
# Onboarding: generar/actualizar guía de incorporación para nuevos desarrolladores
# → aplicar .github/prompts/onboarding_dev.prompt.md → docs/guides/onboarding_dev.md
```

**Archivos de salida de pruebas y validación**: Todos los archivos `.txt` generados por tests de validación 
(p.ej. `mariadb_test_results.txt`), benchmarks o logs deben guardarse en `build/logs/` en lugar de la raíz.

### Estrategia de tests
- Managers y bulk: tests unitarios con SQLite en memoria (`":memory:"`); sin BD externas en CI.
- Metadata, comparar, doc: tests con fixtures de esquemas mock o SQLite.
- No depender de PostgreSQL, Oracle, SQL Server, MariaDB ni HSQLDB reales en tests unitarios.
- Fixtures en `tests/conftest.py` para datos de prueba (DataFrames, esquemas mock).
- Tests de integración opcionales en `tests/integration/` marcados con `pytest.mark.integration`.

### Documentación obligatoria

#### Cuándo es CRÍTICA (bloquea PRs)

- ✅ Nueva clase pública → docstring Google-style + ejemplo
- ✅ Cambio de API pública → actualizar guías en `docs/`
- ✅ Refactor con breaking changes → guía de migración en CHANGELOG.md
- ✅ Antes de cerrar versión → `zensical build` sin errores ni links rotos
- ✅ Cambios en instrucciones IA → sincronizar todos los ficheros afectados
- ✅ Nuevo archivo generado o copiado → actualizar README y/o docs de uso
- ✅ Cambio de CLI → actualizar ejemplos en README, `docs/` y `.ai/runtime.md`
- ✅ **Nueva versión (VERSION)** → revisar `.github/instructions/sync.instructions.md`
  para validar que CHANGELOG.md y `pyproject.toml` están sincronizados

#### Configuración de documentación — cuándo actualizar

> **Fuente única**: `zensical.toml` (formato nativo de Zensical, ámbito `[project]`). **Zensical** es el único
> generador (`zensical serve` / `zensical build --strict`, también en el CI); no hay `mkdocs.yml` ni plugins de
> MkDocs (el ZIP offline lo genera `scripts/build_docs_zip.py`). Ver `ZENSICAL.md`.

- ✅ Módulo o clase pública nueva → entrada en el `nav` de `zensical.toml`
- ✅ Página nueva, movida o eliminada en `docs/` → actualizar `zensical.toml`
- ✅ Reorganización funcional/técnica/ejemplos → validar que `nav:` mantiene apartados separados
- ✅ Ejecutar `zensical serve` localmente antes de publicar
- ✅ Verificar que `zensical build --strict` pase sin incidencias

#### Convención de nombres en `docs/`

- **Todos los ficheros `.md` y `.py`** de `docs/` usan nombre **en minúsculas con guiones bajos** (`installation.md`,
  `async_guide.md`, `bulk_operations.md`). Excepciones: `docs/adr/` (convención `ADR-NNN-nombre.md`) y
  `docs/v0.8.0/` (histórico). Al renombrar, actualiza todas las referencias en el mismo cambio; en Windows,
  un cambio solo de mayúsculas se hace en dos pasos (`git mv A.md tmp && git mv tmp a.md`).
- **Guías** → siempre en `docs/guides/`, nunca en la raíz de `docs/`.
- **Conjunto mínimo obligatorio en `guides/`**: `onboarding_dev.md` + `troubleshooting.md`.
- Sección `Guías:` en `zensical.toml`: `onboarding_dev.md` siempre primero; `troubleshooting.md` siempre en subsección "Errores y Diagnóstico".

#### 📦 Distribución de documentación offline

ZIP offline con SHA256 (`scripts/build_docs_zip.py`, tras `zensical build`; no hay plugin),
página `docs/downloads.md` y publicación en GitHub Releases (`.github/workflows/docs-zip-release.yml`).
Uso y comandos: `docs/guides/docs_offline_zip_guide.md`; mantenimiento: `.github/docs-zip-setup-guide.md`.
Traslado a otros proyectos: `bootstrap_ai_config.prompt.md` § «Sección Especial: Descarga de Documentación Offline (Capa B)».

#### Estándar de generación documental

- Usa Zensical como única salida estática (`zensical.toml`).
- Usa Mermaid.js para diagramas de flujo, secuencia o clases cuando aporte claridad.
- Unifica creación y actualización: busca primero documentación existente y actualízala si es el punto de entrada correcto.
- Para documentación de proyecto completo, revisa README, `docs/`, `docs/examples/`, docstrings públicos, prompts/agentes IA y `zensical.toml`.
- Separa claramente documentación funcional, técnica y ejemplos.
- No inventes capacidades, módulos, APIs, salidas, reglas ni dependencias. Si falta información, márcala como pendiente de verificación.
- No uses ejemplos heredados de otros repositorios: valida nombres de proyecto, rutas, clases y tests contra el árbol real antes de documentarlos.
- No uses un único prompt masivo; divide en mapeo funcional, técnica, ejemplos, Mermaid y revisión final.
- Excluye por el momento generación de documentación mediante APIs externas.

#### Diagrama de capas e imports

La figura «Capas e imports reales» de `docs/architecture.md` se genera desde el código; no se edita a mano.

```bash
python scripts/gen_arquitectura_capas.py          # mide imports con ast, verifica el dibujo y reescribe SVG + CSS
python scripts/gen_arquitectura_capas.py --edges  # tabla de imports medida (diagnóstico, no escribe nada)
```

- Ejecútalo si un cambio añade, mueve o elimina un paquete de primer nivel de `src/util_bbdd/` o un import entre ellos.
- Si falla, no escribe nada: el dibujo (`LEVEL`, `DRAWN` y `render_svg()` en el script) ya no coincide con el código. Decide si el import es correcto (actualiza el dibujo) o un error (corrige el código); no fuerces la salida.
- Si pasa, revisa el pie de figura de `docs/architecture.md` (versión, fecha y número de ficheros medidos).
- Guía completa: `docs/guides/architecture_diagram_guide.md`.

#### Estándar: Docstrings Google-style

```python
class SyncDatabaseManager:
    """Manager sincrónico para operaciones de base de datos.

    Gestiona conexión (directa o pooled), introspección de esquemas y
    ejecución de queries para los motores soportados.

    Attributes:
        db_type (str): Tipo de motor declarado en la instancia.
        conn_params (dict): Parámetros de conexión normalizados.

    Example:
        >>> manager = SyncDatabaseManager(
        ...     db_type="postgresql",
        ...     conn_params={"host": "localhost", "database": "mydb", ...}
        ... )
        >>> tables = manager.get_tables()
        >>> manager.close()
    """
```

#### Estándar: Validación de Markdown en documentación

Reglas y errores conocidos (líneas en blanco antes de listas y tablas, viñetas reales, fences
anidados, enlaces a artefactos generados): `.github/instructions/docs.instructions.md` § «Reglas
Markdown (CRÍTICAS)». Validación: `zensical build --strict`.

### Formato de commits

Usa [Conventional Commits](https://www.conventionalcommits.org/):

```
feat:     nueva funcionalidad (dentro de scope, no refactor)
fix:      corrección de bug fuera del flujo /hotfix
hotfix:   corrección urgente P1/P2 del flujo /hotfix (RCA → fix mínimo)
security: remediación de un hallazgo de /security-review
perf:     mejora de rendimiento sin cambio funcional (flujos /performance-audit-*)
refactor: cambio sin impacto funcional
test:     solo tests, sin cambios de funcionalidad
docs:     solo documentación (README, docstrings, guías, configuración IA)
chore:    mantenimiento (deps, config, herramientas)
release:  cierre de versión → «release: vX.Y.Z - <resumen>» (/version-closure)
```

Scope opcional entre paréntesis con el módulo afectado: `fix(dump): …`, `perf(bulk): …`.

**Ejemplo**:
```
feat: añadir soporte para exportación Parquet en bulk/

- Añade bulk_export_to_parquet() en bulk/crud.py
- Tests en tests/unit/bulk/test_export_parquet.py
- Actualiza docstring y ejemplos en docs/api/bulk.md
```

---

## Flujo de trabajo

Para cambios no triviales:

```text
PLAN → AUDIT_PLAN → IMPLEMENT → AUDIT_CODE → VERSION
```

Para auditorías o PR reviews, prioriza hallazgos verificables:
- bug o regresión;
- contrato público roto;
- prueba faltante en comportamiento modificado;
- documentación obsoleta que pueda inducir uso incorrecto.

No mezcles feature, hotfix y refactor salvo que el usuario lo pida explícitamente.
Si detectas instrucciones heredadas de otro proyecto, corrígelas o márcalas como
deuda técnica con ruta exacta.

### Verificación contra el código real

- Antes de proponer un módulo, clase, ruta o comando, comprueba que existe en `src/util_bbdd/` o en el repositorio.
- Si una instrucción IA contradice `pyproject.toml` o el código real, prioriza el código y explicita el supuesto
  en la respuesta.

### Directrices para Futuras IAs — sección obligatoria en VERSION

Cuando cierres una sesión (fase VERSION o `/version-closure`), puebla la sección
`## Directrices para Futuras IAs` del `TRACEABILITY.md` de la sesión con los hechos
descubiertos que una IA futura necesitaría para no repetir análisis:

- Puntos canónicos (módulo/archivo) que centralizan una responsabilidad.
- Decisiones de diseño tomadas y su justificación breve.
- Patrones con nombre (alias P-A, re-exportadores, etc.) establecidos en la sesión.
- Lecciones aprendidas de herramientas o técnicas (p.ej. cobertura de `oldString`).

Usar formato: `**[área]**: <hecho verificable>`. El template está en
`.ai/sessions/TEMPLATE/TRACEABILITY.md`.

---

## Gobernanza de plataformas IA

| Archivo | Plataforma | Propósito |
|---|---|---|
| `.github/SHARED_INSTRUCTIONS.md` | Copilot, Claude, Gemini, Codex, Cursor | Fuente canónica: arquitectura, calidad, comandos, documentación |
| `CLAUDE.md` | Claude Code | Especialización: slash commands, hooks, settings.json (importa SHARED con `@`) |
| `.github/copilot-instructions.md` | GitHub Copilot Chat | Especialización: agentes VS Code, reglas Copilot |
| `GEMINI.md` | Gemini Code Assist | Especialización: flujo y comandos rápidos |
| `.cursorrules` | Cursor | Especialización: estándar de ejemplos de código (snippets) |
| `AGENTS.md` (raíz) | Codex | Especialización: entry point fino; guía en `docs/guides/codex_guide.md` |
| `.github/AGENTS.md` | Todas | Registro de agentes, prompts y slash commands |
| `.github/DOCUMENTATION_STANDARD.md` | Todas | Canónico documental: arquetipos y flujo de agentes de documentación |
| `.github/instructions/*.instructions.md` | Copilot (por ruta); resto por referencia | Reglas por tipo de archivo |
| `.github/prompts/bootstrap_ai_config.prompt.md` | Todas | Trasladar esta configuración IA a otro proyecto (modelo PULL) |
| `.ai/*.md` | Todas | Contexto persistente: producto, arquitectura |
| `.ai/sessions/TEMPLATE/` | Todas | Plantilla canónica de artefactos de sesión |
| `.github/skills/*/SKILL.md` | Todas (Claude Code vía su command) | Flujos largos con fases propias, invocados desde su command y su prompt |

**Regla de oro**: Edita SHARED_INSTRUCTIONS.md primero. Luego sincroniza solo las
especializaciones afectadas (`CLAUDE.md`, `.github/copilot-instructions.md`, `GEMINI.md`,
`.cursorrules`, `AGENTS.md`) y, si cambian agentes, prompts o slash commands, `.github/AGENTS.md`.

**Checklist de sincronización** (único; los entry points remiten aquí):

- [ ] Ninguna regla común está copiada en un entry point: solo referencias de una línea a este fichero
- [ ] Rutas relativas y existentes (enlaces resueltos desde la carpeta del fichero que los contiene)
- [ ] Sin términos, módulos ni rutas de otros proyectos
- [ ] Tabla de gobernanza actualizada y fechas «Actualizado» al día en los ficheros tocados
- [ ] Revisión con Config Reviewer (`/config-review` en Claude Code)

---

*Actualizado: 2026-12-17*
