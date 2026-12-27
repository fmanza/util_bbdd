# Guía del Comparador de Esquemas

## 1. Objetivo

Configurar `SchemaComparator` para detectar diferencias de esquema entre dos bases de datos y generar reportes en múltiples formatos.

## 2. Requisitos Previos

- `util_bbdd` instalado desde el repositorio: `pip install "util_bbdd @ git+https://github.com/fmanza/util_bbdd.git@v9.0.1"` (ver [Instalación](../installation.md))
- Dos conexiones activas a las bases de datos a comparar (origen y destino) con permisos de lectura sobre metadatos del esquema
- Para exportar reportes: dependencias adicionales según formato:
  - Word: `python-docx`
  - Excel: `openpyxl`
  - HTML: `Jinja2`
  - Las tres van en la instalación base de `util_bbdd` (no hay extra `doc`)

## 3. Pasos

### Paso 1 — Crear los inspectores SQLAlchemy

```python
from sqlalchemy import create_engine, inspect

engine_origen = create_engine("postgresql+psycopg://user:pass@host/db_origen")
engine_destino = create_engine("postgresql+psycopg://user:pass@host/db_destino")
# Con un manager ya creado: inspect(manager.get_sqlalchemy_engine())

inspector_origen = inspect(engine_origen)
inspector_destino = inspect(engine_destino)
```

### Paso 2 — Ejecutar la comparación

```python
from util_bbdd import SchemaComparator

comparador = SchemaComparator()
diff = comparador.compare(
    inspector_origen,
    inspector_destino,
    include_views=True,
    include_routines=False,   # activar solo si se necesitan procedures
)
```

### Paso 3 — Revisar el resultado

```python
if not diff.has_differences:
    print("Esquemas idénticos")
else:
    print(f"Diferencias encontradas: {diff.total_differences}")
    for td in diff.table_diffs:
        print(f"  [{td.status.upper()}] {td.table_name}")
```

Comprueba también lo que no se ha podido comparar (9.8.0): `has_differences` no lo incluye.

```python
for nota in diff.not_compared:
    print(nota.code, nota.object_name, nota.detail)
```

| Código | Qué significa |
|---|---|
| `TYPE_NOT_COMPARABLE` | Un tipo no tiene equivalencia conocida en el otro motor |
| `NAME_CASE_COLLISION` | Varias tablas, columnas, índices, claves, vistas o rutinas solo difieren en mayúsculas y no se sabe cuál corresponde a cuál |
| `EXPRESSIONS_OTHER_ENGINE` | Motores distintos: de los `CHECK`, columnas calculadas e índices con expresiones solo se mira si existen |
| `EXPRESSIONS_OTHER_VERSION` | Versiones distintas del mismo motor: la diferencia puede ser solo de escritura; el script no la aplica |
| `DETAILS_UNAVAILABLE` | No se ha podido leer parte del catálogo en algún lado (permisos): se compara lo que da la lectura básica |
| `DEFINITION_UNAVAILABLE` | Está en los dos lados, pero en al menos uno no se puede leer su definición: vista, rutina, columna calculada y, desde 10.4.0, `DEFAULT`, `CHECK` y condición de un índice de SQL Server. Pasa sin permiso `VIEW DEFINITION`: concédelo en los dos lados para comparar todo. Desde 10.5.0, también una clave foránea hacia una tabla que el usuario no ve (SQL Server y Oracle) o cuyas acciones no puede leer (MariaDB con `SELECT` solo de algunas columnas), y una tabla de la que no ve todas las columnas (MySQL y MariaDB), que no se compara |
| `ROUTINES_UNAVAILABLE` | El motor no lista rutinas o no se han podido leer |
| `OBJECTS_NOT_VISIBLE` | El usuario de uno de los lados no tiene permisos para ver todas las tablas (`TABLES`), vistas (`VIEWS`) o rutinas (`ROUTINES`). `object_name` lleva las que solo salen en un lado: no se sabe si faltan o si no las ve. Vacío si no hay ninguna (10.5.0) |

#### Permisos para compararlo todo

Sin permiso sobre un objeto, el catálogo no da error: no lo enseña. Desde 10.5.0, lo que solo está en un lado cuenta como
diferencia únicamente si el usuario del otro lado puede verlo todo. Hasta 10.4.0 salía como eliminado, con su `DROP` en el script.

| Motor | Tablas y vistas | Rutinas |
|---|---|---|
| SQL Server | `GRANT SELECT ON SCHEMA::dbo TO usuario` | `GRANT VIEW DEFINITION ON SCHEMA::dbo TO usuario`: `db_datareader` no basta |
| MySQL, MariaDB | `GRANT SELECT ON base.* TO usuario`. Hasta la 10.7.0, en MariaDB también `REFERENCES`, para leer las acciones de las claves foráneas | `GRANT EXECUTE ON base.* TO usuario`. Para leer también su código: `SHOW_ROUTINE` en MySQL, `SHOW CREATE ROUTINE` en MariaDB 11.3 o posterior |
| Oracle | Ser el dueño del schema o tener `SELECT ANY TABLE`; desde la 23 basta `SELECT ANY TABLE ON SCHEMA …` | Ser el dueño o tener `EXECUTE ANY PROCEDURE`; desde la 23, también `ON SCHEMA …` |
| PostgreSQL, SQLite | Ninguno | Ninguno |

En Oracle, un `SELECT` concedido tabla a tabla no basta, aunque sea sobre todas: no se puede saber si hay más.
En SQL Server, un `DENY` sobre un objeto que el usuario no ve deja la lista incompleta, esté en el schema que esté. Un
`DENY VIEW DEFINITION` en la base o en el servidor lo oculta todo, aunque el usuario pueda leer las tablas. `EXECUTE` no
enseña las funciones que devuelven tablas.

Límite conocido: si el usuario entra en SQL Server por un grupo de Windows, ese `DENY VIEW DEFINITION` no se detecta, y lo que
oculta puede salir como eliminado.

Lo que no se ha podido leer sale en el script como `<expresión>`, en sentencias comentadas que hay que completar a mano. Con
ellas se comentan las que las necesitan (un índice, un `CHECK`, una clave foránea, otra columna calculada, una vista o una rutina): el script no los quita si no
puede volver a crearlos. Lo que solo está en el destino sí se quita, si el usuario del origen puede verlo todo (10.5.0).

### Paso 4 — Generar reportes

```python
from pathlib import Path

from util_bbdd.comparar import SchemaDiffReporter

# Con el inspector del origen, el script incluye el CREATE TABLE completo de las tablas nuevas
reporter = SchemaDiffReporter(sql_dialect="postgresql", sql_source_inspector=inspector_origen)
ficheros = reporter.render_all(
    diff,
    output_dir=Path("reportes"),
    formats=["html", "excel", "sql"],
)
print("Reportes generados:", ficheros)
```

### Paso 5 — Revisar y aplicar el script SQL

El script se ejecuta a mano, con el schema destino como schema por defecto (los nombres van sin schema, salvo los de
la lista) y con el cliente de cada motor: usa `GO` en SQL Server, `DELIMITER` en MySQL y MariaDB, y `/` en Oracle.

- **Lee los avisos `⚠`**: marcan lo que no se aplica y hay que hacer a mano, como el orden de una clave primaria, un
  índice con expresiones de otro motor o pasar una columna normal a calculada.
- **MySQL y MariaDB**: cada columna cambia con un solo `MODIFY COLUMN` que parte de su definición en el destino. Si el
  `SchemaDiff` viene de una versión anterior no la trae, y la sentencia sale comentada.
- **SQL Server** (10.7.0): las vistas y rutinas modificadas usan `CREATE OR ALTER`, que necesita SQL Server 2016 SP1 o posterior.
  Donde la definición lleva el schema origen, el script escribe el del destino (`[ventas].fn_iva(total)`), porque SQL Server lo
  exige para llamar a una función y con `SCHEMABINDING`.
- **Claves foráneas a otro schema** (10.7.0): se escriben con él (`REFERENCES archivo.clientes`). Esa tabla tiene que existir en el
  destino: si no, la clave anterior ya se ha quitado cuando falla la nueva. Pasa, por ejemplo, si cada entorno usa su propio
  schema (`archivo_dev` y `archivo_pro`): cambia el nombre en el script antes de ejecutarlo. Si las dos claves apuntan a una tabla
  del schema destino, no hay diferencia.
- **Tabla o alias con el nombre del schema origen**: en PostgreSQL y SQL Server, revisa las vistas que lo usan. En `ventas.id` no se
  puede saber si `ventas` es la tabla o el schema.
- **Funciones nuevas** (10.7.0): van antes de la tabla o la vista que las usa. Las modificadas van al final. Solo están en el script
  si has comparado con `include_routines=True`; si no, créalas antes en el destino. En Oracle, una llamada sin paréntesis (`SELECT f
  FROM dual`) no se reconoce: mueve esa función a mano.
- **Otras mayúsculas en el destino** (10.8.0): las sentencias usan los nombres del destino (`"Clientes"`, no `clientes`), también en
  los `CHECK`, los índices y las claves foráneas. Dentro de las vistas y las rutinas no se cambian: revísalas si el destino
  distingue mayúsculas.
- **Vistas eliminadas** (10.8.0): se borran antes que las tablas y columnas que usan. Excepción: si la usa una vista
  modificada, se borra después de ella, al final; si además se elimina una tabla que usa, mueve su `DROP VIEW` a mano. Las nuevas van después de las vistas que necesitan.
- **Dependencias**: si una vista, un índice o una columna calculada sin cambios usa una columna que cambia de tipo,
  PostgreSQL y SQL Server rechazan el cambio. Hay que quitarla antes y volver a crearla.
- **Tablas y columnas eliminadas**: el script las borra con sus datos.

## 4. Verificación

```python
from sqlalchemy import create_engine, inspect, text

from util_bbdd import SchemaComparator

# Comparar SQLite consigo mismo (debe devolver 0 diferencias)
engine = create_engine("sqlite:///:memory:")
with engine.begin() as conn:
    conn.execute(text("CREATE TABLE test (id INTEGER PRIMARY KEY)"))
inspector = inspect(engine)

diff = SchemaComparator().compare(inspector, inspector)
assert not diff.has_differences, "Debería devolver 0 diferencias"
print("OK: comparación con sí mismo devuelve 0 diferencias")
```

## 5. Variantes y Solución de Problemas

| Error / Síntoma | Causa probable | Solución |
|---|---|---|
| `SchemaDiffValidationError` | Formato de reporte no soportado | Usar solo: `"html"`, `"excel"`, `"word"`, `"markdown"`, `"sql"` |
| `ImportError` al importar `util_bbdd.comparar` (o `SchemaComparator`) | `python-docx`, `openpyxl` o `Jinja2` ausente o roto (son dependencias base y los reporters se importan con el paquete) | Reinstalar `util_bbdd` o el paquete que falte (`pip install python-docx`) |
| Rutinas no comparadas aunque `include_routines=True` | Motor no soportado (HSQLDB) o permisos insuficientes | Verificar permisos sobre catálogos del sistema (`pg_proc`, `ALL_PROCEDURES`, `sys.procedures`) |
| Índices anónimos no detectados | Los índices sin nombre se ignoran por diseño | Dar nombre explícito a los índices en el esquema |
| Aparecen diferencias que antes no salían | Desde 9.8.0 se comparan `CHECK`, acciones de las claves foráneas, orden de la clave primaria, columnas calculadas y definición completa de los índices, y cuentan en `has_differences` | Revisarlas una vez; ver [Comparador de Esquemas](../functional/schema_comparison.md), apartado «Alcance de la comparación» |
| Diferencias de comentarios faltantes | Solo se comparan columnas comunes a ambos esquemas | *No aplica para este módulo.* Es una limitación del módulo. |
