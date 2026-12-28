# Comparador y Reporters de Esquemas

`SchemaComparator` compara dos esquemas usando SQLAlchemy Inspector y produce un `SchemaDiff` inmutable. `SchemaDiffReporter` genera reportes en cinco formatos a partir del resultado.

## 1. Arquitectura y Diseño

```mermaid
flowchart TD
    A[SchemaComparator.compare] --> B[Leer origen y destino, a la vez si cada uno tiene su conexión]
    B --> C{Tablas}
    C -->|added| D[TableDiff status=added]
    C -->|removed| E[TableDiff status=removed]
    C -->|common| F[Comparar columnas, PK, CHECK, índices, FKs]
    C --> G{include_views}
    G -->|Sí| H[Definiciones por lotes de metadata/ + DdlNormalizer]
    C --> I{include_routines}
    I -->|Sí| J[Routines por lotes de metadata/]
    D & E & F & H & J --> K[SchemaDiff frozen]
    K --> L[SchemaDiffReporter.render_all]
    L --> M[HTML / Excel / Word / Markdown / SQL]
```

## 2. Modelo de Datos / Contratos

### API pública

#### Clase `SchemaComparator`

| Método | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `compare` | `(source, target, *, source_schema?, target_schema?, include_tables?, include_views?, include_indices?, include_foreign_keys?, include_comments?, include_routines?, source_label?, target_label?, on_progress?, cancel_token?)` | Comparación completa configurable | `SchemaDiff` |

#### Clase `SchemaDiffReporter`

| Método | Firma simplificada | Descripción | Retorna |
|---|---|---|---|
| `SchemaDiffReporter` | `(word_template_path=None, sql_dialect="generic", sql_source_inspector=None, sql_source_schema=None, *, mermaid_src=MERMAID_CDN_URL, mermaid_integrity=None, locale="es")` | Crea fachada de reportes (se importa de `util_bbdd.comparar`); `locale` (`"es"`/`"en"`) fija el idioma de los informes ([Idioma de salida](../guides/output_language.md)) | `SchemaDiffReporter` |
| `render` | `(diff, output_dir, format, filename=None)` | Genera reporte en un formato | `Path` |
| `render_all` | `(diff, output_dir, formats=None, raise_on_error=False)` | Genera reportes en múltiples formatos | `list[Path]` |

#### Modelos de datos (todos `frozen=True`)

| Modelo | Campos principales |
|---|---|
| `SchemaDiff` | `source_label`, `target_label`, `table_diffs`, `view_diffs`, `routine_diffs`, `summary`, `source_engine`, `target_engine`, `not_compared` (9.8.0), `target_schema` (10.7.0), `target_names` (10.8.0); propiedades `has_differences`, `total_differences`, `total_leaf_differences`; `to_dict()` / `from_dict(data)` (4.2.0) |
| `TableDiff` | `table_name`, `status`, `column_diffs`, `index_diffs`, `fk_diffs`, `comment_diffs`, `constraint_diffs`, `target_columns` (9.8.0) |
| `ColumnDiff` | `column_name`, `attribute`, `source_value`, `target_value` |
| `IndexDiff` | `index_name`, `table_name`, `status`, `source_columns`, `target_columns`, `source_unique`, `target_unique`; desde 9.8.0, `*_descending`, `*_definition`, `*_engine_specific` y las propiedades `source_text` / `target_text` |
| `ViewDiff` | `view_name`, `status`, `source_definition`, `target_definition` |
| `RoutineDiff` | `routine_name`, `routine_type`, `status`, `source_definition`, `target_definition`, `overload_arguments` (11.0.2); propiedad `base_name` |
| `ForeignKeyDiff` / `CommentDiff` | Diferencias de FK (con `*_on_delete` y `*_on_update` desde 9.8.0, y `*_referred_schema` desde 10.7.0) y de comentarios dentro de `TableDiff` |
| `ConstraintDiff` (9.8.0) | `constraint_name`, `constraint_type` (`"CHECK"` o `"PRIMARY KEY"`), `status`, `source_definition`, `target_definition`, `column_name` |
| `ColumnDefinition` (9.8.0) | Definición completa de una columna en el destino; `TableDiff.target_columns` lleva las de las columnas con diferencias |
| `NotCompared` (9.8.0) | `code`, `object_name`, `detail`: ver los códigos en la [guía](../guides/comparator.md) |
| `TargetName` (10.8.0) | `kind`, `name`, `target_name`, `table_name`: un objeto que en el destino solo cambia en mayúsculas |

### Contrato de entrada

| Parámetro | Tipo | Descripción | Restricciones |
|---|---|---|---|
| `source` / `target` | `Inspector` | Inspectors SQLAlchemy de las dos BDs | Ambos activos y con permisos de lectura. Si un usuario no puede verlo todo, `not_compared` lo dice ([permisos](../guides/comparator.md#permisos-para-compararlo-todo)) |
| `source_schema` / `target_schema` | `str \| None` | Schema a comparar | `None` usa el schema por defecto; Oracle requiere valor explícito para rutinas |
| `source_label` / `target_label` | `str \| None` | Etiqueta de cada lado en el `SchemaDiff`, el log, los informes y el nombre de sus ficheros (4.2.0) | `None` usa `motor [schema]` (`oracle [ESQ_ORIGEN]`, `postgresql [public]`), sin host, puerto, usuario, ruta ni parámetros de la URL |
| `on_progress` | `ProgressCallback \| None` | Recibe los `ProgressEvent` de la comparación ([Progreso y cancelación](progress_autodoc.md)) (4.2.0) | Operación `"compare"`: `"metadata"` (0, 1 y 2 de 2 lados), `"tables"` (`0` de N y uno por tabla común, con su nombre), `"views"` y `"routines"` (`0` y `1` de 1); solo las fases incluidas |
| `cancel_token` | `CancellationToken \| None` | Parada cooperativa (4.2.0) | Se comprueba al empezar cada fase, cuando acaba de leerse el primer lado y entre tablas: `OperationCancelledError`, sin `SchemaDiff` parcial |
| `include_routines` | `bool` | Comparar procedures y funciones | Default `False`; MariaDB, MySQL, Oracle (sueltas, sin packages), PostgreSQL (sin agregados ni funciones ventana) y SQL Server; motores sin catálogo en `metadata/` (HSQLDB): se omite salvo un fetcher registrado en `SchemaComparator._ROUTINE_FETCHERS` |
| `format` en `render` | `str` | Formato de salida | `"html"`, `"excel"`, `"word"`, `"markdown"`, `"sql"` |
| `sql_dialect` en `SqlDiffReporter` | `str` | Dialecto para script SQL | `"generic"`, `"mariadb"`, `"mysql"`, `"postgresql"`, `"sqlserver"`, `"oracle"`, `"sqlite"` |

### Contrato de salida

- **`compare()`** — `SchemaDiff` inmutable con todos los diffs. `has_differences=False` si los esquemas son idénticos.
- **`SchemaDiff.to_dict()`** — `dict` con tipos JSON, `format="util_bbdd.schema_diff"` y `format_version=1`;
  `SchemaDiff.from_dict(diff.to_dict()) == diff`. `from_dict` lanza `SchemaDiffValidationError` con un `format` o
  `format_version` desconocidos, un campo obligatorio ausente o un valor de otro tipo (indica la ruta, p. ej.
  `table_diffs[2].status`), e ignora las claves que no son campos.
- **`render()`** / **`render_all()`** — `Path` o `list[Path]` de ficheros generados en `output_dir`.
- **Informe HTML y Mermaid** (4.2.0) — por defecto carga `mermaid@12.2.0` de jsDelivr con `integrity` (SRI;
  constantes `MERMAID_VERSION`, `MERMAID_CDN_URL` y `MERMAID_SRI` de `util_bbdd.comparar.reporters.html_reporter`;
  hasta 5.1.0, `mermaid@10.9.8`).
  `mermaid_src` lo cambia: URL `http(s)` o relativa (un asset propio con la CSP de la aplicación; `mermaid_integrity`
  opcional), `Path` a un `mermaid.min.js` local que se incrusta en el HTML (informe sin red, unos 3 MB más) o `None`
  (sin Mermaid). Otro esquema de URL o un fichero ilegible lanzan `SchemaDiffValidationError`. Si Mermaid no carga,
  pestañas, filtros y búsqueda siguen funcionando y los diagramas se ven como texto.
- `TableDiff.status` / `ViewDiff.status` — `"added"`, `"removed"` o `"modified"`.
- `ColumnDiff.attribute` — `"type"`, `"nullable"`, `"primary_key"`, `"default"`, `"generated"`, `"on_update"` (9.8.0) o
  `"existence"`.
- `TableDiff.fk_diffs` de una tabla `removed` (9.8.0) — sus claves foráneas, para quitarlas antes que la tabla. No cuentan en
  `total_leaf_differences`.
- **Lectura en paralelo** (9.8.0) — origen y destino se leen a la vez, con un hilo y una conexión por lado. En serie si los
  dos `Inspector` son el mismo, si alguno sale de una `Connection` abierta, si comparten un `Engine` cuyo pool no da varias
  conexiones y en SQLite. `on_progress` se llama siempre desde el hilo que llama a `compare()`.
- Los nombres de tablas, columnas, índices, FKs, vistas y routines (y las columnas de índices y FKs) se comparan sin
  distinguir mayúsculas, para poder comparar motores con convenciones distintas (Oracle `EMP` frente a PostgreSQL
  `emp`). Desde 10.8.0, primero se empareja el nombre exacto: con `Ventas` y `ventas` en los dos lados, cada una con la suya.
  Si no se sabe cuál corresponde a cuál, sale la nota `NAME_CASE_COLLISION` y no se comparan.
- `SchemaDiff.target_names` (10.8.0) — nombres del destino que solo cambian en mayúsculas. Los diffs llevan el del origen, y el
  script SQL usa el del destino. No cuentan como diferencia.
- Las FKs cuyo nombre genera el motor (Oracle `SYS_C…`, SQL Server `FK__…__XXXXXXXX`, PostgreSQL `…_fkey`, MySQL/MariaDB
  `…_ibfk_N`, o sin nombre) se emparejan por estructura (columnas, tabla y columnas referenciadas) si no casan por
  nombre: la misma FK no sale como eliminada + añadida. Si alguno de los dos nombres lo puso el usuario, un nombre
  distinto sí es una diferencia. Igual con los índices (columnas y unicidad) de un `UNIQUE` sin nombre: Oracle
  `SYS_C…`, SQL Server `UQ__…__XXXXXXXXXXXXXXXX`, PostgreSQL `<tabla>_<columnas>_key`/`_idx`
  (desde 9.8.0 tienen que coincidir la tabla y las columnas, también en `_fkey` y `_ibfk_N`). MySQL/MariaDB nombran el índice como su
  columna, así que no se reconoce como generado.
- Las sobrecargas de PostgreSQL se emparejan por firma (tipos de los argumentos); `routine_name` lleva la firma solo
  si hay sobrecargas en ese lado. En ese caso `overload_arguments` lleva los argumentos y `base_name` el nombre solo
  (11.0.2); si es `None`, `routine_name` es el nombre entero, aunque tenga paréntesis.
- Definiciones de vistas y routines: las del catálogo, leídas con una consulta por lado y tipo de objeto
  (`metadata.reflection.view_definitions` / `schema_routines`, ADR-003). En MySQL/MariaDB son el `SELECT` de la vista
  (`VIEW_DEFINITION`) y el `CREATE` reconstruido de la routine, sin `DEFINER`; en SQL Server y SQLite, la sentencia
  `CREATE VIEW` completa. Al comparar se ignora el prefijo del propio schema (`app.v`, `[app].[v]`): la misma vista o
  routine en dos schemas no es una diferencia. Los textos y los comentarios no se tocan (10.7.0): `'app.example.com'` y
  `'example.com'` son distintos.
- `ForeignKeyDiff.source_referred_schema` / `target_referred_schema` (10.7.0) — schema de la tabla referenciada; vacío si es el
  comparado en ese lado o, en el origen, el del destino. `source_reference` y `target_reference` lo incluyen
  (`archivo.clientes ON DELETE CASCADE`). Si las columnas referenciadas no son las mismas en los dos lados, también las
  llevan: `clientes (codigo)` (11.2.0).
- Listas de columnas (`source_columns`, `source_referred_columns`…): nombres separados por comas. Uno que lleve una coma, empiece por
  comillas o tenga espacios en los extremos va entre comillas dobles: `"a,b",c` son dos columnas (11.2.0).
- Script SQL, claves foráneas de tablas nuevas (11.2.0): van con `ALTER TABLE` al final, después de los cambios en las demás tablas,
  porque pueden apuntar a una columna o a un índice que crea el mismo script. En SQLite siguen dentro del `CREATE TABLE`.
- `IndexDiff.source_constraint` (11.2.0): el índice del origen lo mantiene una restricción `UNIQUE`. El script de Oracle la crea como
  restricción, porque una clave foránea no puede apuntar a un índice único.
- `SchemaDiff.target_schema` (10.7.0) — schema del destino. El script de SQL Server lo escribe donde la definición lleva el schema
  origen; si falta, porque el diff se guardó con una versión anterior, el nombre va sin schema.
- `NUMBER` de Oracle frente a otro motor (10.7.0) — `NUMBER(p,0)` equivale a un entero y a un decimal sin decimales de la misma
  precisión; `NUMBER(1)`, también a un booleano. Con decimales se comparan precisión y escala. `NUMBER` a secas equivale a cualquier
  decimal, pero no a un entero.

### Errores y casos especiales

| Error | Cuándo ocurre |
|---|---|
| `SchemaDiffValidationError` | `render()` con `format` no soportado; `sql_dialect` no soportado; ruta de Word que no es un `.docx` |
| Excepción del reporter | En `render()`, se propaga tal cual. En `render_all()`, se registra (ERROR) y se sigue con el siguiente formato; con `raise_on_error=True` se relanza la primera |
| Nota `OBJECTS_NOT_VISIBLE` en `not_compared` (10.5.0) | El usuario de un lado no tiene permisos para ver todas las tablas, vistas o rutinas: lo que solo está en el otro lado no sale como diferencia ni en el script |
| `FileNotFoundError` | `WordDiffReporter` con `template_path` inexistente |
| Warning `Se omite la comparación de routines` | Con `include_routines=True`, un lado no permite listar sus routines (conexión, permisos u Oracle sin `schema`): `routine_diffs` queda vacío en lugar de dar falsos «añadida/eliminada» |

### Un comparador o un reporter propio

`SchemaComparatorProtocol` y `DiffReporterProtocol` (`util_bbdd.comparar.contracts`) son el contrato para sustituir el
comparador o añadir un formato. Piden un solo método (`compare` y `render`), no cambian en 9.8.0 y no hace falta heredar de
ellos. Un reporter propio sigue funcionando sin cambios, pero debería mostrar también `TableDiff.constraint_diffs` y
`SchemaDiff.not_compared`.

## 3. Componentes y Clases

| Clase | Responsabilidad |
|---|---|
| `SchemaComparator` | Comparación y producción del `SchemaDiff` |
| `SchemaDiffReporter` | Fachada para generar reportes en múltiples formatos |
| `HtmlDiffReporter` / `ExcelDiffReporter` / `WordDiffReporter` / `MarkdownDiffReporter` / `SqlDiffReporter` | Reporters individuales por formato |
| `DdlNormalizer` | Normalización semántica de DDL de vistas y rutinas antes de comparar |

## 4. Dependencias y Requisitos

| Dependencia | Propósito | Requerida | Comportamiento sin ella |
|---|---|---|---|
| `sqlalchemy` | Inspector para leer metadatos de esquema | Sí | Módulo no funciona |
| `Jinja2` | Generación de reportes HTML | Sí (instalación base) | `ImportError` al importar `util_bbdd.comparar`: los reporters se importan con el paquete |
| `openpyxl` | Generación de reportes Excel | Sí (instalación base) | `ImportError` al importar `util_bbdd.comparar`: los reporters se importan con el paquete |
| `python-docx` | Generación de reportes Word | Sí (instalación base) | `ImportError` al importar `util_bbdd.comparar`: los reporters se importan con el paquete |

## 5. Ejemplos Relacionados

- [Ejemplo: Comparación de Esquemas](../examples/schema_comparison.md) — Comparación completa con `SchemaComparator` y exportación a múltiples formatos
- [Ejemplo: Diff Reporters](../examples/diff_reporters.md) — Todos los formatos de reporte de diferencias
