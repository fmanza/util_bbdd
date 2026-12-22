# migrate: PLAN + AUDIT_PLAN (util_bbdd 9.7.0, web 3.11.0)

Origen: [INFORME_MIGRATE.md](../2026-12-22-auditoria-modulos/INFORME_MIGRATE.md). Marco común: [00_PLAN_GENERAL.md](00_PLAN_GENERAL.md).

# PLAN

## Objetivo

Que el plan diga todo lo que se pierde, que el DDL no imponga reglas distintas de las del origen y que planificar esquemas grandes sea rápido.

## Fases

### F0. Pruebas en rojo y línea base

- Un caso por hallazgo en `tests/unit/migrate/`, con el emisor y el aviso esperados.
- Aplicación real en los pares del informe, en `tests/integration/test_migrate_types_e2e.py`.
- **M-12**: cargar los valores reales de Oracle, que la auditoría no llegó a ejecutar.
- Línea base de la puerta de tipos existente (`_gate.py`), que debe seguir igual salvo M-12.
- Tiempo con 800 tablas y 400 vistas.

### F1. Metadatos y avisos, sin cambiar el DDL

**Ampliar `metadata/model.py`** con campos opcionales, así que ningún uso actual se rompe:

| Modelo | Campos nuevos |
|---|---|
| `IdentityMeta` | Inicio e incremento |
| `IndexMeta` | Columnas `INCLUDE`, orden descendente y longitud de prefijo |

`CHECK`, predicado, método, columna generada, `ON UPDATE` e intercalación ya están en el modelo.

**Avisos nuevos** (`WARNING`, con código estable):

| ID | Código propuesto |
|---|---|
| M-6 | `CHECK_SKIPPED`, `GENERATED_COLUMN_FLATTENED`, `IDENTITY_SEED_LOST`, `ON_UPDATE_LOST`, `COLLATION_LOST`, `INDEX_METHOD_LOST`, `INDEX_PREFIX_LOST`, `INDEX_INCLUDE_LOST`, `INDEX_ORDER_LOST` |
| M-3 | `INDEX_PREDICATE_LOST` |
| M-4 | `DEFAULT_EXPRESSION_AS_TEXT` |
| M-7 | `DEFAULT_UTC_LOST` |
| M-5 | `TEXT_KEY_UNSUPPORTED` |
| M-10 | `TIME_RANGE_REDUCED` |

Se agrupan por tabla para no llenar el plan. Los códigos actuales no cambian.

### F2. Rendimiento

| ID | Cambio | Puerta |
|---|---|---|
| M-1 | Construir el esquema de sqlglot una vez por plan | DDL idéntico, misma huella; al menos 3 veces más rápido |
| M-1 | Con filtro, reescribir solo las vistas elegidas y conservar los nombres de todas | DDL idéntico con y sin filtro |
| M-2 | Ordenar las vistas una vez y guardar el orden; buscar dependencias por nombre y no por pares | Mismo orden de emisión |

### F3. DDL correcto

| ID | Cambio |
|---|---|
| M-3 | Entre PostgreSQL y SQL Server, traducir predicados sencillos. Si no se puede, **no** crear el índice único: avisar y dejarlo comentado. Un índice no único se crea completo, con aviso |
| M-12 | Escala negativa: precisión = `p + \|s\|` |
| M-8 | Corregir `DEFAULT ''` y `'NULL'` en `metadata/mariadb/catalog.py` |
| M-13 | Prefijo `N` en los textos con caracteres fuera de ASCII en SQL Server |
| M-4 | UUID: función propia del destino. Expresión no reconocida: sin DEFAULT y con aviso, en lugar de un texto falso |
| M-7 | UTC: función equivalente del destino |
| M-5 | Alternativa `VARCHAR(n)` en `type_choices` para claves e índices. Solo se añade; no se quita ni reordena nada |

### F4. Traducción de lo que el destino admite

- Inicio e incremento de IDENTITY.
- Columnas generadas y `CHECK` que solo usen columnas, literales, comparaciones y aritmética.
- `DESC` e `INCLUDE` donde existan.
- `ON UPDATE CURRENT_TIMESTAMP` entre MySQL y MariaDB, que el planificador trata como motores distintos.

Esta fase es recortable: con F1 ya no hay pérdida silenciosa.

### F5. Validación completa contra el destino (M-11)

`plan.check_target(validate_views=True)` ya valida las vistas y crea las tablas que necesitan dentro de una transacción que se deshace. La web solo lo pide si el plan tiene vistas. Se añade una opción que valida siempre tablas, índices y claves:

- PostgreSQL y SQL Server: crear dentro de una transacción y deshacer.
- MySQL, MariaDB y Oracle: el DDL confirma solo, así que no se crea nada. Se comprueban las reglas conocidas (tipos en claves e índices, DEFAULT en tipos largos) y el resultado dice «validación parcial».

El resumen de avisos por tabla también lo da el plan.

### F6. Auditoría y publicación de 9.7.0

### F7. Web 3.11.0

- Mostrar los avisos nuevos con el resumen y los textos de la librería.
- El modo seco pide la validación completa y enseña si fue parcial.
- `migracion.md`; en la librería, tabla de códigos de `ddl_migration_guide.md`.

## Fuera de alcance

- Unificar los DEFAULT de los cuatro emisores en un paso común: es la causa de fondo de M-4, M-7 y M-13, pero es un refactor.
- Traducir índices `FULLTEXT`, `GIN` y funciones propias.

# AUDIT_PLAN

## Riesgos

| Tipo | Riesgo | Mitigación |
|---|---|---|
| Funcional | No crear un índice único parcial quita una regla que hoy se imponía (mal) | Aviso y sentencia comentada (decisión M-D1) |
| Funcional | Planes con muchos avisos nuevos: el usuario deja de leerlos | Agrupar por tabla y tipo; severidad `WARNING`, que no bloquea |
| Funcional | Quitar un DEFAULT no reconocido puede hacer fallar inserciones en columnas `NOT NULL` | El aviso lo dice; hoy se guarda un texto falso, que es peor |
| Técnico | Cambia la huella de los planes con estos elementos | Una vista previa anterior deja de valer y hay que repetirla; ya caduca a los 60 minutos |
| Técnico | Los planes guardados con el formato anterior deben seguir leyéndose | Campos opcionales y prueba con un plan de 9.4.0 |
| Técnico | M-8 cambia lo que leen `comparar`, `doc` y el explorador | Suite completa y puerta de metadatos (`test_metadata_golden.py`) |
| Técnico | Más datos de índices sin más consultas (ADR-003) | Prueba del número de consultas |
| Técnico | sqlglot reutiliza el esquema entre vistas: posible estado compartido | Comparar la huella vista a vista |
| Técnico | Validar dentro de una transacción bloquea objetos del destino mientras dura | `lock_timeout` corto y solo en el modo seco |
| Seguridad | Predicados y expresiones del origen van al DDL | Solo se emite lo que se reconstruye desde el árbol de sqlglot, nunca el texto original |

## Simplificaciones aplicadas

- Primero avisar y después traducir: F1 da casi todo el valor con el menor riesgo.
- Sin traductor general de expresiones: lista cerrada de operaciones.

## Decisiones

| ID | Decisión | Recomendación |
|---|---|---|
| M-D1 | Índice único parcial sin equivalente | **No crearlo**, avisar y dejarlo comentado |
| M-D2 | DEFAULT no reconocido | **Omitirlo con aviso** |
| M-D3 | Severidad de los avisos nuevos | **`WARNING`**; con `ERROR`, `execute()` se negaría a aplicar planes que hoy funcionan |
| M-D4 | Alcance de F4 | **Incluir** IDENTITY y `DESC`/`INCLUDE`; `CHECK` y columnas generadas solo si F3 cierra sin incidencias |

## Veredicto: GO_CONDICIONAL

Condiciones: M-D1 a M-D4 aprobadas, puerta de tipos sin más cambios que M-12, y DDL idéntico en F2.
