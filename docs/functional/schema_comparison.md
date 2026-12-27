# Comparador de Esquemas

## 1. Descripción General

Permite detectar automáticamente las diferencias estructurales entre dos bases de datos — tablas, columnas, índices, claves foráneas, vistas, rutinas y comentarios — sin escribir SQL específico para cada motor. El resultado se puede exportar en cinco formatos (HTML interactivo, Excel, Word, Markdown y script SQL de nivelación) para facilitar revisiones de arquitectura, auditorías de migración y sincronización de entornos.

Es el componente que responde a la pregunta "¿qué ha cambiado entre producción y desarrollo?" de forma objetiva y reproducible.

**Precondiciones:**

- Dos conexiones activas a las bases de datos a comparar (origen y destino), accesibles vía SQLAlchemy Inspector
- Permisos de lectura sobre los metadatos del esquema en ambas bases de datos
- Para comparar rutinas: permisos adicionales sobre catálogos del sistema
- Para exportar a Word: `python-docx` instalado; a Excel: `openpyxl`; a HTML: `Jinja2`
- Para generar script SQL: conocer el dialecto destino (MariaDB, MySQL, PostgreSQL, SQL Server, Oracle, SQLite o genérico)
- Oracle: parámetro `schema` obligatorio para comparar rutinas

## 2. Reglas de Negocio

| Regla | Descripción | Impacto si se viola |
|---|---|---|
| Comparación estructural, no de datos | Solo se comparan definiciones del esquema, no filas ni contenidos de tablas | El resultado no refleja diferencias en datos de negocio |
| Resultado inmutable | El objeto de diferencias es inmutable una vez generado | Imposible modificar el resultado tras la comparación; crear una nueva comparación si se necesita actualizar |
| Normalización DDL para vistas | Las definiciones se comparan sin espacios sobrantes ni mayúsculas del código; los literales y los comentarios, tal cual (9.8.0) | `'A'` y `'a'` son diferentes; `SELECT` y `select`, no. En el mismo motor también cuentan `SQL SECURITY`, `LANGUAGE`, `STRICT` y similares |
| Lo que no se compara, se dice | `SchemaDiff.not_compared` lista lo que no se ha podido comparar; sale en los informes y en la cabecera del script (9.8.0) | «Sin diferencias» no incluye lo que aparezca ahí |
| Lo que un usuario no puede ver no se da por eliminado | Si le faltan permisos en un lado, lo que solo está en el otro se lista como no comparado (10.5.0) | Para detectar todas las diferencias, los dos usuarios tienen que poder verlo todo |
| Entre motores distintos | Los tipos se comparan por familia, longitud y precisión; de los `CHECK`, las columnas calculadas y los índices con expresiones solo se mira si existen (9.8.0) | Cada motor reescribe la expresión: compararla daría diferencias falsas |
| Rutinas deshabilitadas por defecto | La comparación de rutinas no se activa por defecto (`include_routines=False`); al activarla se leen con una consulta por lado | Activarla cuando se necesite comparar procedures/funciones; en Oracle exige `schema` |
| HSQLDB sin rutinas | HSQLDB no expone DDL portable de rutinas; la comparación retorna lista vacía sin error | No indica ausencia de rutinas; indica que no se pueden comparar con este motor |
| Índices sin nombre ignorados | Índices anónimos (sin nombre en el catálogo) no se incluyen en la comparación; los de nombre generado por el motor (`SYS_C…`, `UQ__…`) se emparejan por columnas y unicidad | Puede haber diferencias de índices en BD que no se detecten si no tienen nombre |

## 3. Casos de Uso

### Flujo principal

```mermaid
sequenceDiagram
    actor Dev as Desarrollador / DevOps
    participant Comp as Comparador de Esquemas
    participant SA as Inspector SQLAlchemy
    participant Rep as Generador de Reportes

    Dev->>Comp: Comparar (inspector origen, inspector destino)
    Comp->>SA: Obtener tablas, columnas, índices, FKs
    SA-->>Comp: Metadatos de origen y destino

    Comp->>Comp: Detectar tablas añadidas / eliminadas / modificadas
    Comp->>Comp: Comparar columnas, índices, FKs, comentarios
    Comp->>Comp: Comparar vistas y rutinas (si están habilitadas)
    Comp-->>Dev: Objeto de diferencias (inmutable)

    alt Sin diferencias
        Dev->>Dev: Entornos sincronizados
    else Con diferencias
        Dev->>Rep: Generar reportes en formatos solicitados
        Rep-->>Dev: Ficheros HTML / Excel / Word / Markdown / SQL
    end
```

### Flujos alternativos

**Sin diferencias:** Si ambos esquemas son idénticos, el objeto resultado lo indica y no es necesario generar reportes.

**Exportación selectiva:** Se puede generar solo el script SQL de nivelación (sin HTML ni Excel) cuando el objetivo es únicamente obtener el DDL para sincronizar entornos.

**Límites y exclusiones:**

- No modifica ninguna base de datos: solo lectura del esquema
- No aplica el script SQL de nivelación generado: el desarrollador debe revisar y ejecutar manualmente
- El script nunca escribe a medias: lo que no se puede traducir entero al motor destino queda comentado, con un aviso
- No detecta diferencias en datos de las tablas (solo estructura)
- No compara permisos de usuario ni roles
- La comparación de comentarios solo cubre columnas comunes a ambos esquemas

### Alcance de la comparación

| Objeto | Se compara | No se compara |
|---|---|---|
| Tablas | Existencia, comentario | Particiones, tablespace, motor de almacenamiento, `WITH`, intercalación por defecto |
| Columnas | Tipo nativo con intercalación, nulabilidad, `DEFAULT`, expresión calculada, `ON UPDATE` (MySQL, MariaDB), comentario | Identidad o `AUTO_INCREMENT` y su inicio, orden de las columnas, `INVISIBLE` |
| Clave primaria | Columnas y su orden | Nombre |
| `CHECK` | Condición | Si está activo o validado, salvo `NOT VALID` en PostgreSQL |
| Índices | Columnas, unicidad, `DESC`, expresiones, condición, `INCLUDE`, prefijos y método | `NULLS FIRST/LAST` y opciones fuera de PostgreSQL, visibilidad, tablespace |
| Claves foráneas | Columnas, tabla referenciada y su schema si es otro (10.7.0), `ON DELETE`, `ON UPDATE` | `DEFERRABLE`, si está activa, `MATCH` |
| Vistas | Definición y, en Oracle y MySQL, nombres de columna | Opciones de PostgreSQL (`security_barrier`…), vistas materializadas |
| Rutinas | Definición | Permisos; paquetes de Oracle |
| Otros | — | Triggers, secuencias, tipos propios, sinónimos, permisos |

Entre motores distintos, el `DEFAULT` se compara tal como lo escribe cada motor: `'z'` y `'z'::character varying` salen como
diferencia aunque sean el mismo valor. Para crear un esquema en otro motor usa la
[migración DDL](../guides/ddl_migration_guide.md), que sí traduce tipos y valores.

La identidad no se compara, pero el script la conserva en las columnas que modifica y la crea en las tablas nuevas.

## 4. Criterios de Aceptación

Derivados de los tests del comparador de esquemas.

| ID | Dado | Cuando | Entonces |
|---|---|---|---|
| AC-01 | Dos esquemas idénticos | Se comparan | No hay diferencias y el resumen dice «Sin diferencias» |
| AC-02 | Una vista con la misma definición salvo la columna seleccionada | Se comparan | La vista aparece como modificada |
| AC-03 | `include_views=False` y una vista solo en origen | Se comparan | No se informan diferencias de vistas |
| AC-04 | Origen Oracle en mayúsculas y destino MariaDB en minúsculas con las mismas tablas y columnas | Se comparan | No se informan tablas ni columnas que falten o sobren por la capitalización |
| AC-05 | Comentarios distintos y `include_tables=False` | Se comparan | Los comentarios no se comparan aunque `include_comments=True` |
| AC-06 | Una URL de conexión con usuario, contraseña y host | Se genera la etiqueta del esquema en el informe | La etiqueta es `motor [schema]`: sin usuario, contraseña, host, puerto ni ruta; `source_label`/`target_label` la sustituyen |
| AC-07 | La lectura de columnas falla en uno de los esquemas | Se comparan | El error llega al llamante con su mensaje; no se oculta |
| AC-08 | Informe HTML abierto sin Internet o con una CSP que bloquea jsDelivr | Se abre el informe | Pestañas, filtros y búsqueda funcionan; los diagramas se ven como texto. Con `mermaid_src` local se dibujan sin red |
| AC-09 | Dos esquemas creados con el mismo DDL, en cualquiera de los cinco motores | Se comparan | No hay diferencias ni elementos sin comparar |
| AC-10 | Origen y destino con diferencias de todos los tipos en el mismo motor | Se aplica el script al destino y se vuelve a comparar | No queda ninguna diferencia y se conservan la identidad, los `DEFAULT` y los comentarios que no cambiaban |
| AC-11 | Claves primarias `(a, b)` y `(b, a)`; `ON DELETE` distinto; `CHECK (a > 1)` y `(a > 2)`; índices `lower(x)` y `upper(x)` | Se comparan | Cada caso es una diferencia |

## 5. Glosario y Términos

| Término | Definición |
|---|---|
| Script de nivelación | Fichero SQL generado que contiene las sentencias DDL necesarias para hacer que el esquema destino sea igual al origen |
| Inspector | Componente de SQLAlchemy que interroga la base de datos sobre su estructura sin ejecutar queries de datos |
| Diferencia estructural | Discrepancia en la definición de tablas, columnas, índices, claves foráneas, vistas o rutinas entre dos esquemas |
