# PLAN

Base: `develop` en `d5be3efb` (10.1.0). Los números de línea son de esa versión.

## 1. Reproducción

Cada caso crea dos esquemas, los compara, aplica el script al destino y vuelve a comparar. Casos en [scripts/](scripts/).
Motores: SQL Server 2022, Oracle 23, PostgreSQL 17.11, MySQL 8.4.11, MariaDB 11.4 y SQLite.

| Id | Motor | Qué pasa hoy |
|---|---|---|
| CMP-01 | Todos | `DEFAULT 'dbo.example.com'` frente a `'example.com'` da «sin diferencias». En una tabla nueva, el script escribe `'example.com'`, y al comparar de nuevo dice que todo es igual |
| CMP-01 | MySQL, MariaDB | Si solo cambia el comentario de la columna, el script cambia también el valor del DEFAULT |
| CMP-01 | SQL Server | `otra_base.dbo.pedidos` se escribe `otra_base.pedidos`: error 208, y la vista ya se ha borrado |
| CMP-02 | SQL Server | Vista con un comentario antes del `CREATE` o en la cabecera, o `WITH SCHEMABINDING` con comentario: error 156, y la vista ya se ha borrado |
| CMP-02 | SQLite | Lo mismo con un comentario en la cabecera. La auditoría solo hablaba de SQL Server |
| CMP-03 | SQL Server | Vista o función que llama a una función (`dbo.f` pasa a `f`): error 195. Con `SCHEMABINDING`: error 4512. En los dos casos se pierde el objeto |
| CMP-03 | SQL Server | Tabla con una columna calculada, un DEFAULT o un CHECK que usa una función: si es nueva, no se crea; si ya existía, **pierde la columna calculada y el CHECK** |
| CMP-04 | Oracle frente a otro motor | `NUMBER(10,2)` y `NUMBER` son «iguales» a `INTEGER`; en cambio `NUMBER(10,2)` es «distinto» de `NUMERIC(10,2)`. Entre dos Oracle funciona bien |
| CMP-05 | Todos menos SQLite, que no tiene schemas | Una FK a `archivo.clientes` es «igual» a otra a `clientes` o a `ventas.clientes`. En una tabla nueva, la FK queda hacia la tabla local, sin aviso |

### Qué cambia respecto a la auditoría

- **CMP-02** ocurre también en SQLite.
- **CMP-05** está comprobado en cinco motores. En PostgreSQL, si la otra tabla está en el `search_path`, SQLAlchemy puede no
  decir de qué schema es. El catálogo de `metadata/` sí lo da siempre: el arreglo lo toma de ahí.
- **META-6** (MySQL 8) resulta ser más grave. La auditoría lo dejó en media, con filas simuladas. En un MySQL real, cualquier
  CHECK, columna calculada, DEFAULT con expresión o índice funcional **que contenga un texto** da un script con error 1064.
  Como antes se ha quitado el CHECK o el índice, la tabla se queda sin él. Con este fallo, CMP-01 no se puede dar por cerrado
  en MySQL.

### Ramas de la 10.2.0 y la 10.3.0

Comprobado con `claude/seguridad-conexiones-c33046` en `c8c1fcfd`, aplicando los mismos casos en los cinco motores con
servidor: ninguno de los cinco hallazgos está corregido. Entre ese commit y el último, `6b821946`, no cambia nada en
`comparar`, `metadata` ni `migrate`, y los parches del prototipo se aplican sobre él sin conflictos.

- **Ya corregidos por la 10.2.0**: CMP-10 y CMP-13.
- **La 10.3.0** (`feat/huecos-web-g106-g108`) no toca `comparar`.

### Solape con el bloque 3 (10.4.0)

Sus commits 6 y 7 tocan `comparar`. No corrigen nada de este plan, pero comparten funciones:

| Zona | Bloque 3 | Este bloque |
|---|---|---|
| `comparator.py:~625-655` | No compara un DEFAULT o una calculada que no se pudo leer | Lee esos textos sin tocar los literales |
| `comparator.py:~944` y `~1036` | Vistas y rutinas sin definición en un lado | Al lado: `_definitions_differ` (962) |
| `_constraints.py`, `_indexes.py` | CHECK e índices filtrados que no se pudieron leer | Las llamadas a `unqualify` |
| `reporters/_sql_columns.py`, `_sql_tables.py` | Comenta la sentencia que lleve `<expresión>` | El CHECK (99) y la tabla referenciada (141, 302) |
| `metadata/reflection.py:393-410` | Lectura de SQL Server | No lo toca. META-6 cambia la de MySQL, en otro fichero |

Las funciones sobrecargadas del bloque 3 (DC-2) están en `doc/`, no en `comparar`: ahí no hay solape.
Orden: este bloque se implementa sobre la 10.4.0 y la 10.5.0 ya fusionadas. La 10.5.0 (objetos no visibles) cambia también
`comparator.py`, `_sides.py`, `models.py` y los reporters: al empezar hay que revisar el solape y volver a tomar las líneas. La marca `<expresión>` no lleva schema ni comillas, así que los
cambios de aquí no la alteran.

### Bloque 5 (`migrate`), en la misma versión

Los dos bloques salen en la 10.7.0, cada uno con su PR. Según su plan no hay ficheros de código comunes: el bloque 5 toca las
vistas, `transformers/_fk_types.py`, `ir/models.py` y `emitters/mariadb.py`; este, `migrate/_predicates.py`. Comparten
`CHANGELOG.md`. Las vistas de MySQL no pasan por el cambio de META-6. Se comprueba otra vez, con su código real, antes de
fusionar: su rama aún no tiene cambios.

## 2. Solución

### Commit 1. `fix(comparar): no tocar los textos al quitar el schema`

| Id | Cambio | Dónde |
|---|---|---|
| CMP-01 | `unqualify` aparta literales y comentarios antes de sustituir, con `DdlNormalizer.map_code`, que ya existe | `_columns.py:42-52` y todos sus usos: `_columns.py:71,79,103`, `_constraints.py:42`, `_indexes.py:95,180,193,198`, `comparator.py:635-636,1088`, `_sql_tables.py:99`, `_sql_source.py:262` |
| CMP-01 | No se toca un nombre precedido de un punto (`otra_base.dbo.t`) | `_columns.py:42-52` |
| CMP-01 | PostgreSQL: en `nextval('s.seq'::regclass)` el nombre sí va dentro de un literal; se sigue quitando el schema | `_columns.py:42-52` |
| CMP-06 | `ON UPDATE` se separa del DEFAULT solo en MySQL y MariaDB, y fuera de los literales | `_columns.py:28,83-89` |
| CMP-11 | La barra invertida solo escapa en MySQL, MariaDB y `E'…'` de PostgreSQL | `_ddl.py:90-110` |

### Commit 2. `fix(metadata): leer sin escapar las expresiones de MySQL`

| Id | Cambio | Dónde |
|---|---|---|
| META-6 | Deshacer el escapado (`\'` a `'`, `\\` a `\`) en CHECK, calculadas, DEFAULT con expresión e índices funcionales, solo en MySQL | `metadata/mariadb/catalog.py:541-557` y `metadata/mariadb/_show_create.py:83-137` |
| META-6 | `migrate` reconoce los literales ya sin escapar, incluidos los que llevan un apóstrofo | `migrate/_predicates.py:39,359` |

Las dos filas van en el mismo commit: con solo la primera, `migrate` dejaría de traducir los CHECK con textos.

### Commit 3. `fix(comparar): conservar las vistas con comentarios en la cabecera`

| Id | Cambio | Dónde |
|---|---|---|
| CMP-02 | `split_view` busca la cabecera con los comentarios y literales en blanco, sin mover posiciones | `_ddl.py:232-249` |

### Commit 4. `fix(comparar): escribir el schema destino en el script de SQL Server`

| Id | Cambio | Dónde |
|---|---|---|
| CMP-03 | En SQL Server, el schema propio se sustituye por el del destino (`[dbo].f`) en vez de quitarse. Un `]` en el nombre va como `]]` | `_columns.py:42-52`, `_sides.py`, `comparator.py:243`, `_sql_source.py:85-120,259-262` |
| CMP-03 | `SchemaDiff.target_schema`, campo opcional nuevo. Un diff guardado sin él se comporta como hoy | `models.py` (`SchemaDiff`) |
| CMP-02, CMP-03 | Las vistas y rutinas modificadas usan `CREATE OR ALTER`: si la sentencia falla, el objeto sigue ahí | `_sql_definitions.py:30-51,59-80,92-115` |
| CMP-03 | Si una función cambia de clase (escalar, de tabla en línea o de varias sentencias), `DROP` + `CREATE` como hoy: `ALTER` no lo admite (error 2010) | `_sql_definitions.py:92-115` |

### Commit 5. `fix(comparar): comparar NUMBER de Oracle con su escala`

| Id | Cambio | Dónde |
|---|---|---|
| CMP-04 | `Numeric` se mira antes que `Integer`: el `NUMBER` de SQLAlchemy es de los dos tipos | `_columns.py:216-249` |
| CMP-04 | `NUMBER(p,0)` equivale a un entero y a un decimal sin decimales, y `NUMBER(1)`, a un booleano | `_columns.py:252-266` |

### Commit 6. `fix(comparar): tener en cuenta el schema de la tabla referenciada`

| Id | Cambio | Dónde |
|---|---|---|
| CMP-05 | El schema de la FK se lee del catálogo (`Kind.FOREIGN_KEYS`, `ref_schema`) y entra en la comparación si no es el propio | `_sides.py`, `_matching.py:103-120`, `comparator.py:357,405,758,770-850` |
| CMP-05 | `ForeignKeyDiff.source_referred_schema` y `target_referred_schema`, opcionales. `source_reference` y `target_reference` lo muestran | `models.py:101-140` |
| CMP-05 | El script escribe `REFERENCES archivo.clientes` | `_sql_tables.py:117-143,283-303` |
| CMP-05 | Una FK a otro schema no cuenta para ordenar ni borrar las tablas locales | `sql_reporter.py:224-261,296-329` |

El SQL de catálogo sigue solo en `metadata/`. Los informes HTML, Word, Excel y Markdown no cambian: usan esas dos propiedades.

### Commit 7. `docs: script y comparación corregidos en la 10.7.0`

`CHANGELOG.md` y las páginas del apartado 4. La versión se sube aparte con `/version-closure`, junto con el bloque 5.

## 3. Pruebas

Cada prueba nueva debe fallar antes del commit y pasar después.

| Commit | Prueba nueva |
|---|---|
| 1 | Unitaria de `unqualify` por motor: literal, comentario, `"…"` de MySQL, `E'…'`, `C:\`, nombre de tres partes y `regclass`. Un DEFAULT con « on update » dentro |
| 2 | Unitaria con filas de MySQL: CHECK, calculada, DEFAULT e índice, con apóstrofo y barra. `translate_expression` da lo mismo con el texto escapado y sin escapar |
| 3 | Unitaria de `split_view` con comentario antes, dentro de la cabecera y con « as » en el comentario |
| 4 | Unitaria: vista, función, calculada, DEFAULT y CHECK con una función; `CREATE OR ALTER`; cambio de clase; `SchemaDiff` antiguo sin `target_schema` |
| 5 | Unitaria: la tabla de equivalencias de `NUMBER`, con `(10,2)`, `(10,0)`, `(1)`, sin precisión y escala negativa |
| 6 | Unitaria: FK local frente a externa, dos externas distintas, la misma en los dos lados, `to_dict`/`from_dict`, y el orden de creación y borrado |
| Todos | Integración en `test_comparar_roundtrip.py`, por motor: aplicar el script y no encontrar diferencias |

### Pruebas actuales que dan por bueno el fallo

| Prueba | Qué exige hoy | Qué se hace |
|---|---|---|
| `test_diff_reporters.py::test_modified_view_sqlserver_uses_drop_go_create` | `DROP VIEW` y `CREATE VIEW` en SQL Server | Cambiar a `CREATE OR ALTER VIEW` |
| `test_schema_details.py::test_types_of_different_engines` | `NUMBER(10,0)` igual a un entero: correcto, pero no prueba los decimales | Ampliar |

`test_comparar_roundtrip.py` solo usa números en los CHECK y en las calculadas. Por eso no detectaba META-6.

## 4. Documentación

| Fichero | Cambio |
|---|---|
| `CHANGELOG.md` | Cambios de comportamiento y correcciones |
| `docs/functional/schema_comparison.md` (83) | La FK compara también el schema de la tabla referenciada |
| `docs/api/schema_comparator.md` (95-106) | Campos nuevos, `NUMBER` y el schema en SQL Server |
| `docs/guides/comparator.md` (93-101) | En qué casos el script sí lleva schema; `CREATE OR ALTER` y versión mínima; tabla llamada como su schema |
| `data/i18n/{es,en}/comparar.json:164` | La nota del script dice «los nombres van sin schema»: añadir la excepción |

## 5. `util_bbdd_web`

Solo lectura: no hace falta cambiar su código. Guarda `to_dict()` y muestra `source_reference` y `target_reference`, así que el
schema de la FK aparecerá solo. Los campos nuevos no le afectan, porque ignora los que no conoce. Al comparar una ejecución
nueva con una anterior a la subida, aparecerán diferencias de FK, DEFAULT y CHECK que antes no se veían.
