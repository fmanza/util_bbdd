# Informe de auditoría: módulo `comparar`

- **Fecha**: 2026-12-22
- **Versiones**: util_bbdd 9.4.0 (`c60a3899`), util_bbdd_web 3.8.1 (`d64695a`)
- **Alcance**: `src/util_bbdd/comparar/` (13 ficheros, 4 694 líneas) y su uso en la web. Solo lectura: no se ha cambiado código.

**Cómo leer el estado de cada hallazgo**

- **Ejecutado**: reproducido en contenedores desechables (PostgreSQL 17, MariaDB 11.4, MySQL 8.4, SQL Server 2022).
- **Lectura**: deducido del código, sin reproducir.

## 1. Conclusión

La comparación básica (tablas, columnas, tipos) funciona, pero hay dos problemas de fondo:

1. **El SQL de sincronización puede dañar el destino.** En MySQL y MariaDB, cambiar un atributo de una columna borra los demás. En SQL Server, los cambios de tipo de columnas de texto dan error de sintaxis.
2. **«Sin diferencias» no siempre es cierto.** Hay siete clases de cambio que el comparador no ve.

La web solo genera el script y nunca lo ejecuta, así que el daño depende de que una persona lo aplique sin revisarlo.

## 2. Últimos cambios

El módulo no cambia de lógica desde noviembre: i18n de los informes (`bee762c3`, 2026-11-25), escape de nombres en Markdown (`98248a46`), Mermaid 12 y sin CDN flotante (`c3a1d554`, `3bbd60ee`), progreso y cancelación (`60e3c5f3`). Las versiones 9.3.0 y 9.4.0 no lo tocan. Los hallazgos de abajo son anteriores a esos cambios.

## 3. Hallazgos

| ID | Severidad | Estado | Hallazgo |
|---|---|---|---|
| C-1 | Alta | Ejecutado | MySQL/MariaDB: `MODIFY COLUMN` pierde el resto de atributos |
| C-16 | Alta | Ejecutado | SQL Server: `COLLATE` entre comillas dobles, error de sintaxis 102 |
| C-17 | Alta | Ejecutado | SQL Server: cambiar el tipo sin repetir `NOT NULL` deja la columna anulable |
| C-3 | Alta | Ejecutado | Siete clases de cambio dan `has_differences=False` |
| C-2 | Alta | Ejecutado | Un índice con expresión se genera sin la expresión |
| C-4 | Media | Ejecutado | La normalización iguala rutinas y vistas que son distintas |
| C-5 | Media | Ejecutado | El SQL generado cambia espacios dentro de literales |
| C-8 | Media | Ejecutado | El `CREATE TABLE` generado pierde AUTO_INCREMENT/IDENTITY y `ON DELETE` |
| C-6 | Media | Ejecutado | Tablas eliminadas: sin quitar antes las FK y en orden alfabético |
| C-7 | Media | Ejecutado | SQL Server: vistas nuevas seguidas sin `GO`, error 156 |
| C-9 | Media | Lectura | Tablas que solo difieren en mayúsculas se pisan sin aviso |
| C-10 | Media | Lectura | Entre motores distintos, los tipos se comparan por su texto |
| C-14 | Media | Lectura | Rutinas en el script sin `DELIMITER` (MySQL) ni `/` (Oracle) |
| C-12 | Media | Lectura | La documentación no advierte de C-3 ni C-4 |
| C-11 | Baja | Lectura | El `Protocol` de `contracts.py` está incompleto |
| C-13 | Baja | Lectura | El patrón de nombres automáticos `_(key\|idx)\d*$` es demasiado amplio |
| C-15 | Baja | Lectura | El origen y el destino se leen uno detrás de otro |

### C-1. `MODIFY COLUMN` borra atributos (MySQL y MariaDB)

- **Dónde**: `reporters/sql_reporter.py`, líneas 834-839 (tipo), 905-907 (nulabilidad), 948-952 (DEFAULT) y 1092-1100 (comentario).
- **Causa**: se emite un `MODIFY COLUMN` por atributo cambiado, sin repetir los demás. En MySQL y MariaDB, `MODIFY` sustituye la definición entera; la documentación oficial de ambos pide repetir todos los atributos.
- **Prueba**: se aplicó el SQL generado en los dos motores.

| SQL generado | Qué se perdió |
|---|---|
| `MODIFY COLUMN id INTEGER COMMENT 'nuevo'` | AUTO_INCREMENT |
| `MODIFY COLUMN a VARCHAR(50)` | NOT NULL, `DEFAULT 'x'` y el comentario |
| `MODIFY COLUMN b INTEGER NOT NULL` | `DEFAULT 5` |
| `MODIFY COLUMN f TIMESTAMP COMMENT 'mod'` | NOT NULL, `DEFAULT CURRENT_TIMESTAMP` y `ON UPDATE` |

- **Propuesta**: agrupar los cambios por columna y emitir un solo `MODIFY` con la definición completa del origen. `metadata/model.py` ya ofrece `generated`, `on_update`, `collation` e `identity`.

### C-16 y C-17. `ALTER COLUMN` en SQL Server

- **C-16**: el tipo se escribe como `VARCHAR(50) COLLATE "SQL_Latin1_General_CP1_CI_AS"`. SQL Server responde con el error 102; sin las comillas, la misma sentencia funciona. Afecta a los cambios de tipo de columnas de texto que llevan intercalación.
- **C-17**: la rama de tipo (líneas 834-839) no añade `NULL`/`NOT NULL`. Al ejecutar `ALTER COLUMN` sin él sobre una columna `NOT NULL`, `sys.columns.is_nullable` pasa a 1. La rama de nulabilidad (915-924) sí lo hace bien. En columnas de texto, C-16 impide llegar a este punto; en las numéricas o de fecha, no.
- **Propuesta**: intercalación sin comillas y nulabilidad del origen en la misma sentencia.

### C-3. Diferencias que no se detectan

Con cada uno de estos cambios por separado, `has_differences` devuelve `False`:

1. Orden de las columnas de la clave primaria.
2. Acción `ON DELETE` de una clave foránea.
3. Condición de un `CHECK`.
4. Índice sobre `lower(x)` frente a `upper(x)`.
5. Predicado de un índice parcial.
6. Expresión de una columna generada.
7. Literal de una vista que solo cambia en mayúsculas (`'A'` y `'a'`).

- **Impacto**: en la web, un usuario puede dar por iguales dos esquemas que no lo son.
- **Propuesta**: comparar también `CheckMeta`, `IndexMeta.predicate`, `ColumnMeta.generated`, las acciones de FK y el orden de la PK; todos están ya en el modelo de `metadata/`. Mientras tanto, documentar la lista y mostrarla en el informe.

### C-2. Índices con expresión

`UNIQUE (a, lower(b))` genera `CREATE UNIQUE INDEX ux ON t (a);`. El índice resultante es **más restrictivo** que el original: puede rechazar datos válidos. `_join_columns` (`comparator.py`, 1057-1062) y `_build_secondary_indexes_lines` (`sql_reporter.py`, 748-766) descartan las columnas sin nombre. Propuesta: si falta alguna columna, no emitir el índice y dejar un comentario para crearlo a mano, como hace `migrate` con `INDEX_EXPRESSION_SKIPPED`.

### C-4 y C-5. Normalización de rutinas y vistas

- `normalize_for_comparison` (`_ddl.py`, 140) da por iguales dos rutinas con `SECURITY DEFINER` e `INVOKER`, con y sin `NOLOCK`, con distinto `LANGUAGE` o `STRICT`, o con literales que cambian en mayúsculas o espacios. El primer caso es un **cambio de seguridad** que pasa inadvertido.
- `normalize_view_ddl` (72) y `normalize_routine_ddl` (93) reducen los espacios también dentro de literales, y ese texto va al SQL generado: el programa resultante puede devolver otro valor.
- **Propuesta**: separar el texto en literales y código antes de normalizar, y mostrar aparte los cambios de opciones.

### C-6, C-7 y C-8. Orden y contenido del script

- **C-6**: los `DROP TABLE` salen en orden alfabético, sin el borrado previo de las FK que el informe anuncia y sin `CASCADE CONSTRAINTS` en Oracle. Con FK entre las tablas, el script se detiene.
- **C-7**: dos `CREATE VIEW` seguidos en el mismo lote dan el error 156. El script solo escribe `GO` en otros puntos (líneas 1224-1226).
- **C-8**: el `CREATE TABLE` de una tabla nueva sale sin AUTO_INCREMENT/IDENTITY y sin `ON DELETE`.

## 4. Rendimiento

- La lectura del catálogo ya va por lotes y no hay consultas por tabla.
- **C-15**: `comparator.py` (256-260) lee el origen, espera y luego lee el destino. Son conexiones distintas: en paralelo, el tiempo de lectura sería el del más lento. **No medido.**

## 5. Seguridad

- Sin hallazgos en los informes: autoescape en HTML, SRI de Mermaid, `SafeWorkbook` en Excel y escape de Markdown.
- C-4 (`SECURITY DEFINER`/`INVOKER`) es el único punto con efecto en seguridad.
- La web nunca ejecuta el script; lo muestra y lo descarga.

## 6. Deuda técnica

- `sql_reporter.py` (1 320 líneas) y `comparator.py` (1 125) concentran más de la mitad del módulo. Hay ramas por dialecto en cada método; un emisor por motor facilitaría C-1, C-7, C-14 y C-16.
- Ninguna función supera la complejidad 10 y `ruff` pasa sin avisos.
- 13 `type: ignore`, la mayor cifra de los cinco módulos.
- `docs/functional/schema_comparison.md` y `docs/guides/comparator.md` están desfasados (C-12).

## 7. Orden de trabajo propuesto

| Orden | Qué | Por qué |
|---|---|---|
| 1 | C-1, C-16, C-17 | El script daña el destino o no se puede aplicar |
| 2 | Documentar C-3 y C-4 en la guía y en el informe | Barato, evita conclusiones falsas |
| 3 | C-2 y C-3 | Los datos ya están en `metadata/` |
| 4 | C-4, C-5, C-6, C-7, C-8 | Corrección del script |
| 5 | C-15 y división por dialecto | Rendimiento y mantenimiento |

## 8. Pendiente de verificar

- C-9, C-10, C-11, C-13 y C-14: solo lectura del código.
- Oracle: no se aplicó ningún script de comparación en ese motor.
- No se ha ejecutado la suite de pruebas del proyecto.

## Fuentes

- [MySQL 8.4: ALTER TABLE](https://dev.mysql.com/doc/refman/8.4/en/alter-table.html)
- [MySQL 8.4: conversión de juego de caracteres](https://dev.mysql.com/doc/refman/8.4/en/charset-conversion.html)
- [MariaDB: ALTER TABLE](https://mariadb.com/docs/server/reference/sql-statements/data-definition/alter/alter-table)
