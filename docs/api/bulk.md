# Bulk Operations

Operaciones masivas de inserción, actualización y eliminación desde DataFrames de pandas,
con registro de auditoría automático en CSV y soporte de carga paralela por particiones.

---

## BulkCrud

Clase principal para operaciones CRUD en lote (`from util_bbdd import BulkCrud`). Guía completa:
[BulkCrud](bulk_crud.md).

::: util_bbdd.bulk.crud.BulkCrud
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## ParallelBulkLoader

Carga masiva paralela distribuyendo los datos en particiones disjuntas, cada una procesada
por un worker independiente con su propia conexión.

::: util_bbdd.bulk._execution.parallel_loader.ParallelBulkLoader
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## AuditManager

Fachada de auditoría que registra cada operación bulk en un CSV persistente y expone
métodos de análisis y exportación del historial.

::: util_bbdd.bulk.audit.AuditManager
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

---

## Vista previa, reglas del planificador y mantenimiento

Tipos auxiliares de `util_bbdd.bulk`. `ParallelMode` es el `Literal` `"off" | "manual" | "auto"` de `ParallelOptions.mode`.

::: util_bbdd.bulk.preview.BulkPreviewIssue
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.bulk._execution.parallel_planner.ParallelRule
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"

::: util_bbdd.bulk._models.MaintenanceScopeConstraintResult
    options:
      show_source: false
      heading_level: 3
      members_order: source
      filters:
        - "!^_"
