# Ejemplo: Planes en Excel (volcado y migración)

## 1. Contexto del Ejemplo

Guarda en Excel lo que haría un volcado o una migración, para repasarlo entre varias personas antes de escribir en el
destino. Desde 9.12.0.

## 2. Implementación de Referencia

```python
--8<-- "examples/excel_plans.py"
```

## 3. Explicación del Código

- **`write_dump_plan_excel`**: recibe el `DumpPlan` de `DumpOrchestrator.plan()`. El plan no cuenta filas; las de
  `source_rows` y `target_rows` son opcionales y las pone quien llama.
- **`write_plan_excel`**: recibe el `MigrationPlan`. Llama antes a `emit_ddl()`: algunos avisos solo se descubren al
  emitir el DDL.
- **`locale`**: `"es"` (por defecto) o `"en"`. Traduce hojas, cabeceras y textos fijos. También los avisos.
- **`write_target_excel`**: no está en el ejemplo porque necesita un destino real. Guarda lo que devuelven
  `check_target()`, `execute()` y `undo()` (ver la guía).
- **Seguridad**: ningún texto se guarda como fórmula y el libro no lleva SQL ni datos de las tablas.

## 4. Ejecución y Pruebas

```bash
python docs/examples/excel_plans.py
```

Salida sin `UTIL_BBDD_EXAMPLE_URL` (la librería escribe además un aviso sobre el origen SQLite):

```text
Vista previa del volcado: vista_previa.xlsx (2 tablas, 4 avisos)
Plan de migración omitido: define UTIL_BBDD_EXAMPLE_URL con la URL del MySQL de origen
```

## 5. Referencias Relacionadas

- **Referencia técnica**: [Orquestador](../api/dump.md) y [Generador de Reportes](../api/dump_reporter.md)
- **Guía**: [Migración DDL entre Motores](../guides/ddl_migration_guide.md)
- **Ejemplos relacionados**: [Volcado de Datos entre Motores](dump_data_export.md) y [Diff Reporters](diff_reporters.md)
