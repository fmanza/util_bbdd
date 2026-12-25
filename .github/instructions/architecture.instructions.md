---
applyTo: "src/**/*.py"
---
# Arquitectura OO, SOLID y Patrones

> **TL;DR** — 3 capas (Foundation → Core Services → Domain Logic). Separar extracción, normalización, render y persistencia (SRP). Extender por adaptadores/Strategy, nunca editando flujos base estables (OCP). Las implementaciones deben respetar contratos comunes (LSP). Orquestar desde Protocol/ABC, no desde clases concretas (DIP).

## Objetivo
Definir reglas de arquitectura para una librería multibase orientada a introspección, comparativas de esquemas y generación de documentación.

## Principios de diseño
- Claridad antes que abstracción: cada capa y cada clase deben tener un límite explícito.
- Evolución incremental: aplicar patrones solo cuando reducen acoplamiento o duplicación real.
- Compatibilidad: preservar API pública y contratos existentes salvo decisión explícita.

## Checklist SOLID para PR
- `SRP`: la clase/módulo tiene una razón de cambio dominante.
- `OCP`: agregar un motor/formato no requiere editar múltiples módulos estables.
- `LSP`: implementaciones concretas son intercambiables bajo el mismo contrato.
- `ISP`: contratos pequeños y orientados al uso; sin métodos no relevantes.
- `DIP`: capas de orquestación dependen de interfaces (`Protocol`/`ABC`), no de concretos.

## Patrones recomendados y uso
- `Strategy`: variaciones por motor o formato de salida.
- `Factory Method` / `Abstract Factory`: creación de adaptadores, conexiones y servicios por motor.
- `Adapter`: unificar diferencias entre drivers o APIs externas.
- `Template Method`: pipeline común con hooks por implementación.
- `Facade`: API de alto nivel para orquestar introspección, comparativa y render.
- `Builder`: construcción incremental de artefactos documentales.
- `Query Object` (Fowler): representar consultas de metadatos y aislar SQL.
- `Repository` (Fowler): acceso de lectura/escritura desacoplado de la capa de dominio.
- `Data Mapper` (Fowler): mapear filas/tablas a modelos de metadatos.
- `Identity Map` (Fowler): evitar cargas duplicadas dentro de una unidad de trabajo.

### Logging como responsabilidad transversal

Logging no es un patrón sino una responsabilidad **transversal** presente en todas las capas:

#### Principio SOLID aplicado
- **SRP**: Cada clase es responsable de su propio logging (rastreo de su estado y transiciones)
- **OCP**: Nueva clase → nuevo logger, sin modificar logging central
- **DIP**: Código de negocio NO depende de implementación de logging (delegar al `logging` module estándar)

#### Patrón en capas

**Level 1 (Foundation):** Clases contractuales, logging mínimo (protocolos/ABC)
```python
# _core/contracts.py
import logging

class ConnectionProvider(Protocol):
    """Contrato para proveedores de conexión."""
    def get_connection(self) -> Any: ...
```

**Level 2 (Services):** Clases que implementan servicios, logging obligatorio
```python
# connection/factory.py
import logging

logger: logging.Logger = logging.getLogger(__name__)

class ConnectionFactory:
    def create_connection(self, db_type: str) -> Connection:
        logger.info(f"Creating connection for {db_type}")
        try:
            conn = self._build_connection(db_type)
            logger.info(f"✅ Connection created: {conn}")
            return conn
        except Exception as e:
            logger.error(f"❌ Failed to create connection: {e}", exc_info=True)
            raise
```

**Level 3 (Specialization):** Clases que orquestan servicios, logging enriquecido con contexto
```python
# comparar/comparator.py
import logging

logger: logging.Logger = logging.getLogger(__name__)

class SchemaComparator:
    def __init__(self, ...):
        self.logger: logging.Logger = logging.getLogger(__name__)

    def compare_schemas(self, schema1: str, schema2: str) -> SchemaDiff:
        self.logger.info(f"Comparing {schema1} vs {schema2}")
        ...
```

#### Checklist arquitectónico con logging
- [ ] Cada clase con estado tiene `self.logger: logging.Logger` o módulo tiene `logger: logging.Logger`
- [ ] Logger inicializado en `__init__()`, `__post_init__()` (dataclass) o a nivel de módulo
- [ ] Métodos que mutan estado loguean transiciones (`self.logger.info()`)
- [ ] Métodos que fallan loguean con `self.logger.error(..., exc_info=True)`
- [ ] Métodos críticos loguean entrada/salida con `self.logger.debug()`
- [ ] Sin variables globales mutables (usar inyección o factory pattern)

## Anti-patrones
- `God class`.
- Condicionales por motor repartidos por toda la base de código.
- Mezclar lógica de negocio con detalles de render o transporte.
- Patrones aplicados por inercia sin necesidad demostrable.

## Reglas de acceso a metadatos (metadata access)

> Aplican a cualquier módulo de `src/util_bbdd/` que necesite metadatos de esquema.

### REGLA #1 — PUNTO ÚNICO DE ACCESO A METADATOS (ADR-003)
`metadata/` es el único módulo con SQL de catálogo (`information_schema`, `ALL_*`, `pg_catalog`, `sys.*`,
`sqlite_master`, `PRAGMA` de esquema, `SHOW CREATE`…) y con reflexión de SQLAlchemy (`inspect()`, `Inspector`).

- SQL de catálogo por tipo de objeto → `metadata/<motor>/catalog.py` (`CatalogDialect`, registrado en
  `metadata/catalog_registry.py`), siempre con bind parameters `:nombre`.
- Consultas puntuales → `metadata/facts.py`; DDL → `metadata/ddl.py`; inventario de almacenamiento →
  `metadata/storage.py`; qué ve el usuario → `metadata/visibility.py`; tipos y objetos de SQLAlchemy por lotes → `metadata/reflection.py`.
- Excepciones registradas (ADR-003 § Excepciones): configuración de servidor o sesión y SQL **emitido** (el que ejecuta
  el destino, p. ej. el script de nivelación de `comparar`).
- Guarda: `tests/unit/test_architecture_metadata_rules.py` (falla con SQL de catálogo o `Inspector` fuera de
  `metadata/`).

### REGLA #2 — LEER POR LOTES, NO TABLA A TABLA, Y SIN RAMIFICAR POR MOTOR
Cuando un módulo necesite metadatos:
1. Neutros (tablas, columnas, claves, índices, routines…) → `get_schema_metadata(kinds=…)` del manager o
   `MetadataSource.snapshot()` (`CatalogSource.from_engine(engine)` si solo hay un `Engine`), y recorrer el
   `SchemaSnapshot`. Los `get_*` por tabla de los managers son una fachada sobre el mismo snapshot.
2. Tipos u objetos de SQLAlchemy → `metadata.reflection` (`prefetch_table_metadata`, `reflect_table`…).
3. NUNCA importar `metadata.<motor>` desde fuera de `metadata/`: el motor lo resuelve `catalog_registry`. Guarda:
   `test_consumers_do_not_import_engine_packages`.
4. Las consultas de catálogo de un flujo no crecen con el número de tablas: `tests/unit/metadata/test_query_counts.py`.

### REGLA #3 — PROHIBIDO DUPLICAR SQL DE INTROSPECCIÓN
Antes de escribir una consulta que obtenga tablas, columnas, índices, FKs o PKs:
1. Comprueba si el dato ya está en `SchemaSnapshot` (`Kind` y modelos de `metadata/model.py`) o en `metadata.facts`.
2. Si falta un dato de un tipo existente → añádelo al modelo y a los `CatalogDialect` de todos los motores.
3. Si es un tipo de objeto nuevo → nuevo `Kind`, su modelo y su consulta en cada `catalog.py`.
4. En auditoría (AUDIT_CODE): falla la revisión si aparece SQL de catálogo o `Inspector` fuera de `metadata/`.

### REGLA #4 — CONTRATOS ANTES QUE IMPLEMENTACIONES
Si un módulo nuevo necesita metadatos de BD:
- Define el Port/Protocol en `application/ports.py` o `contracts.py` del módulo.
- Implementa el adaptador en `infrastructure/adapters/`.
- Inyecta la dependencia por constructor.
- NUNCA importa directamente `SyncDatabaseManager` en la lógica de dominio.

### REGLA #5 — VALIDAR ANTES DE CREAR
Ante cualquier nueva clase, función o módulo que maneje metadatos de BD:
- Ejecuta `grep_search` en `src/util_bbdd/metadata/` buscando funcionalidad similar.
- Si existe → reutiliza. Si hay gap menor → extiende en `metadata/`. Si la lógica
  es nueva → crea en `metadata/` y expón en `metadata/__init__.py` (los paquetes de motor no re-exportan).

### REGLA #6 — JERARQUÍA DE DEPENDENCIAS (capas estrictas)
La base de código se organiza en 3 niveles (Foundation, Core Services, Domain Logic), cada uno
dividido en capas numeradas. Un paquete importa **solo de paquetes de capas de número menor**;
los paquetes de una misma capa son independientes entre sí.

La tabla de capas es `LAYER` en `scripts/gen_arquitectura_capas.py` y se documenta en
`.ai/architecture.md` § Capas; las dos deben coincidir. Las capas se asignan por función, no por
la profundidad que tenga hoy el grafo de imports. `models.py` y `async_utils.py` son módulos raíz
de Foundation: no importan nada de la librería.

**Reglas explícitas:**
- Un import es válido solo si va a una capa de número menor. Ir a una capa superior o a la misma
  capa es una violación, aunque no cierre un ciclo (p. ej. `factory/` → `connection/` es válido;
  `results/` → `validators/`, ambos de la misma capa, no).
- Cada nivel agrupa capas consecutivas. En consecuencia: Level 2 **NUNCA** importa de Level 3 y
  Level 1 **NUNCA** importa de Level 2 ni Level 3.
- Los imports perezosos (dentro de una función) cuentan igual que los de módulo: aplazar un import
  no rompe un ciclo. Los imports bajo `TYPE_CHECKING` no crean ciclo en ejecución, pero tampoco
  pueden ir a una capa igual o superior.
- `__init__.py` de cada módulo solo re-exporta; no contiene lógica que genere ciclos.
- Un paquete nuevo necesita capa: añádelo a `LAYER` y a la tabla de `.ai/architecture.md`.

**Guarda automática:** `tests/unit/test_architecture_import_rules.py` falla ante un ciclo entre
paquetes, un import que no vaya a una capa inferior (también bajo `TYPE_CHECKING`), una tabla de
capas incoherente o un paquete sin capa. No hay excepciones vigentes.

**En auditoría (AUDIT_CODE):** rechaza cualquier import que no vaya a una capa de número menor
(p.ej. `query/` importando de `managers/`, `results/` importando de `validators/` —misma capa— o
`connection/` importando de `factory/`).

## Evidencia mínima en cambios arquitectónicos
- Justificación del patrón elegido y alternativa descartada.
- Contrato tipado (`Protocol`/`ABC`) y al menos una implementación.
- Tests de contrato (incluye sustitución de implementaciones).
- Riesgos de compatibilidad y estrategia de rollback documentados.

## Referencias
- `G:\Mi unidad\Trabajo\Manuales\Desarrollo\Patrones de Diseño\design-patterns-es.pdf`
- https://martinfowler.com/eaaCatalog/
