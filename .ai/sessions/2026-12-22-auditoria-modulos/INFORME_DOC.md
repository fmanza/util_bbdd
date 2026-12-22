# Informe de auditoría: módulo `doc`

- **Fecha**: 2026-12-22
- **Versiones**: util_bbdd 9.4.0 (`c60a3899`), util_bbdd_web 3.8.1 (`d64695a`)
- **Alcance**: `src/util_bbdd/doc/` (54 ficheros Python, 12 634 líneas, más plantillas), el DDL de `metadata/ddl.py` que muestra, y su uso en la web. Solo lectura: no se ha cambiado código.

**Cómo leer el estado de cada hallazgo**

- **Ejecutado**: reproducido generando los cuatro formatos en contenedores desechables (PostgreSQL 17, MySQL 8.4, SQL Server 2022; MariaDB 11.4 solo para el DDL).
- **Lectura**: deducido del código, sin reproducir.

## 1. Conclusión

Es el módulo más sólido de los cinco en seguridad y arquitectura. Su problema es la **fidelidad**: el documento parece completo, pero no lo es, y no lo dice.

1. **DOC-10 (alta)**: el DDL que muestra es incorrecto en PostgreSQL y SQL Server; en algunos casos ni siquiera se puede ejecutar.
2. **DOC-1 (alta)**: CHECK, triggers, secuencias y otros objetos no aparecen en ningún formato, sin advertencia.

El explorador de la web usa el mismo código, así que muestra el mismo DDL.

## 2. Últimos cambios

El módulo está estable. Los últimos cambios de función son de noviembre: Markdown (5.3 a 5.5), `zensical.toml` (5.6), validación del mapa de trazabilidad (5.7), idiomas (5.10), retirada de `mkdocs.yml` (6.0, `0d54150c`) y códigos de error propios (6.1, `774cabde`). Desde entonces, solo la subida a Python 3.15 (`3a69a6c0`). Las versiones 9.3.0 y 9.4.0 no lo tocan.

Los huecos que la web pidió para este módulo (G38 a G41, G49 a G55, G62 y G64 de `UTIL_BBDD_GAPS.md`) se cerraron entre 4.1.0 y 7.1.0.

## 3. Hallazgos

| ID | Severidad | Estado | Hallazgo |
|---|---|---|---|
| DOC-10 | Alta | Ejecutado | El DDL de tabla es incorrecto o incompleto |
| DOC-1 | Alta | Ejecutado | Hay tipos de objeto que no se documentan, sin advertirlo |
| DOC-2 | Media | Ejecutado | Un índice único parcial aparece como único normal |
| DOC-3 | Media | Ejecutado | Faltan inicio e incremento de IDENTITY y `ON UPDATE` en la tabla de columnas |
| DOC-11 | Media | Ejecutado | Excel no muestra `ON DELETE` ni `ON UPDATE` |
| DOC-6 | Media | Ejecutado | El HTML crea una página única de 16,8 MB con 800 tablas |
| DOC-4 | Media | Ejecutado | Con DDL, una consulta por tabla |
| DOC-7 | Media | Lectura | Una tabla que falla se omite del índice global con solo un aviso en el log |
| DOC-12 | Baja | Ejecutado | El Excel crece más que en proporción al número de tablas |
| DOC-5 | Baja | Ejecutado | El error del motor se copia dos veces en el documento |
| DOC-13 | Baja | Ejecutado | «No hay información de charset» cuando sí la hay |
| DOC-9 | Baja | Lectura | Los nombres de fichero del HTML no se acortan |

### DOC-10. El DDL no es el de la tabla

- **Dónde**: `metadata/ddl.py`. En MySQL y MariaDB lo construye `mysql_table_ddl`; en PostgreSQL y SQL Server, una consulta que lo reconstruye. Se ejecutó cada DDL en su propio motor:

| Motor | Qué está mal | ¿Se puede ejecutar? |
|---|---|---|
| PostgreSQL | Una columna generada sale como `DEFAULT (edad * 2)`. Faltan IDENTITY, PK y CHECK | **No**: «cannot use column reference in DEFAULT expression» |
| SQL Server | Falta la coma entre la PK y la FK. Una columna calculada sale como normal. Faltan los CHECK | **No** si la tabla tiene PK y FK: error 156 |
| MySQL y MariaDB | Una columna generada sale como normal. Faltan CHECK y FK | Sí, pero crea otra tabla |

- **Qué se documenta hoy**: el docstring de `mysql_table_ddl` avisa de que faltan índices y FK. No hay nada sobre columnas generadas ni CHECK, y nada en el documento generado.
- **Web**: `integrations/util_bbdd/metadata.py` (113-131) usa las mismas funciones en el explorador. Su guía (`explorador.md:25`) dice que es el `CREATE TABLE` «que devuelve el motor», y en PostgreSQL y SQL Server es una reconstrucción.
- **Propuesta**:
  1. Corregir la coma de SQL Server (cambio mínimo).
  2. PostgreSQL: distinguir `attgenerated` y `attidentity`, y añadir las restricciones con `pg_get_constraintdef`.
  3. MySQL y MariaDB: usar `SHOW CREATE TABLE`, que es el DDL real.
  4. Una prueba de integración que ejecute el DDL devuelto en una base vacía.

### DOC-1. Objetos que no aparecen

Se crearon estos objetos y se buscaron en los cuatro formatos con **todas** las secciones activadas:

| Objeto | Markdown | HTML | Excel | Word |
|---|---|---|---|---|
| CHECK | No | No | No | No |
| Trigger | No | No | No | No |
| Secuencia | No | No | No | No |
| Tipo enumerado | No | No | No | No |
| Vista materializada | No | No | No | No |
| Política de seguridad por fila | No | No | No | No |
| Evento (MySQL) | No | No | No | No |
| Predicado de índice parcial | No | No | No | No |
| Partición | Como una tabla más | Igual | Igual | Igual |

- `CatalogRows` lee tablas, vistas, rutinas, columnas, claves e índices. Las vistas materializadas se descartan a propósito en `views()`.
- No se ha encontrado ninguna mención en `docs/functional/database_documentation.md`, `docs/api/database_documentation.md` ni en la guía de la web.
- **Impacto**: en una auditoría o un traspaso, el lector concluye que esos objetos no existen. Los triggers y las políticas de seguridad son los más delicados.
- **Propuesta**: primero, una sección «Qué no incluye este documento» en los cuatro formatos y en las guías. Después, CHECK, predicado de índice y vistas materializadas, cuyos modelos (`CheckMeta`, `IndexMeta.predicate`, `ViewMeta.materialized`) ya existen. Por último, triggers y secuencias.

### DOC-2, DOC-3 y DOC-11. Datos incompletos de lo que sí aparece

- **DOC-2**: `ux_parcial` con `WHERE edad > 30` sale como «Único: Sí». El lector entiende una regla más estricta que la real.
- **DOC-3**: `IDENTITY(100,5)` sale como «IDENTITY (BY DEFAULT)». `ON UPDATE CURRENT_TIMESTAMP` solo se ve en el DDL, que está desactivado por defecto.
- **DOC-11**: `docs/api/database_documentation.md` dice que la sección `fk` lleva las reglas `ON DELETE`/`ON UPDATE`. En Word, HTML y Markdown es cierto; en Excel, no.

## 4. Rendimiento

PostgreSQL local, 800 tablas y 400 vistas:

| Formato | Tiempo | Consultas | Salida |
|---|---|---|---|
| HTML | 3,0 s | 8 | 1 218 ficheros, 67,8 MB |
| HTML con diagramas | 7,1 s | 8 | 2 418 ficheros, 89,5 MB |
| HTML con DDL y charset | 6,8 s | 808 | 69,5 MB |
| Markdown con DDL | 5,7 s | 808 | 14,4 MB |
| Excel | 9,4 s | 7 | 1,4 MB |
| Word | 21,7 s | 8 | 16 documentos |

Sin DDL, la lectura del catálogo es excelente: 7 u 8 consultas para todo el schema.

- **DOC-4**: el DDL añade una consulta por tabla. En local cuesta unos segundos; con 20 ms de latencia serían 16 s más (cálculo, no medida). Propuesta: una consulta para todo el schema, como el resto (ADR-003).
- **DOC-6**: `tables_all.html` contiene todas las columnas de todas las tablas: 16,84 MB. `html_items_per_page` no le afecta. Propuesta: paginarla o cargarla por partes.
- **DOC-12**: `for cell in ws[fila]` (`excel_generator.py`, 433, 559, 671, 790 y 1021) recorre todas las celdas de la hoja en cada llamada. Con 200, 400 y 800 tablas: 1,4, 2,6 y 6,1 s. Limitando ese recorrido, 4,9 s con 800 tablas y hojas idénticas (−20 %). Solo compensa en esquemas grandes.
- **Word**: el tiempo se va en la creación de tablas y en la búsqueda de estilos de `python-docx`. No se ha encontrado una mejora sencilla.

## 5. Seguridad

Se probó con nombres y comentarios hostiles (`<img src=x onerror=…>`, `</script><script>…`, `=cmd|calc`, `../../x`), con diagramas activados.

- **Sin inyección en el HTML**: no aparece ninguno sin escapar. El `|safe` de `detail.html.j2:426` recibe un SVG ya escapado.
- **Sin salida de la carpeta**: los nombres se convierten en slugs y `StagedWriter` comprueba cada ruta.
- **Markdown**: el cuerpo va escapado. El texto original solo está en ficheros de datos (`catalog.json`, `manifest.json`, `llms-full.txt`) y en la cabecera JSON.
- **Excel**: `SafeWorkbook` neutraliza las fórmulas.
- **Web**: el sitio HTML se sirve con CSP `sandbox` sin `allow-same-origin`, `connect-src 'none'` y URL firmada que vuelve a comprobar el acceso en cada petición. La vista previa no ejecuta scripts.
- **DOC-5**: con un usuario sin privilegios, el documento incluye el mensaje del motor, repetido («permission denied to examine "data_directory"… | permission denied…»). No aparecieron ni la contraseña ni el host. Aun así, conviene pasar el mensaje por el saneado común de `_core/sanitize`.

## 6. Deuda técnica

- Buena separación por capas (dominio, casos de uso, infraestructura). Solo una función supera la complejidad 10 y no hay `type: ignore`.
- Los tres generadores antiguos son grandes: `html_generator.py` (1 859 líneas), `word_generator.py` (1 332) y `excel_generator.py` (1 244). Cada uno decide por su cuenta qué enseña, y por eso Excel difiere (DOC-11). Un contenido común, como el que ya usa Markdown, evitaría esas diferencias.
- 65 funciones con más de cinco argumentos, la cifra más alta de los cinco módulos.
- **DOC-7**: `infrastructure/renderers/html_generator.py` (1021-1035) captura el error de una tabla y sigue. Debería quedar escrito en el propio documento.
- **DOC-13**: la sección de charset solo lista columnas distintas a la base (así está documentado en `metadata_manager.md:46`), pero el texto dice «No hay información disponible». Propuesta: «Todas las columnas usan el de la base de datos».

## 7. Orden de trabajo propuesto

| Orden | Qué | Por qué |
|---|---|---|
| 1 | DOC-10 | Se publica DDL incorrecto, también en el explorador web |
| 2 | Sección «Qué no incluye» (DOC-1) y textos de DOC-13 | Barato, elimina la falsa sensación de completitud |
| 3 | DOC-2, DOC-3, DOC-11 y CHECK | Los datos ya están leídos o modelados |
| 4 | DOC-4 y DOC-6 | Esquemas grandes o con latencia |
| 5 | Triggers, secuencias y vistas materializadas | Ampliación de alcance |
| 6 | DOC-5, DOC-7, DOC-9, DOC-12 y contenido común de los generadores | Pulido y mantenimiento |

## 8. Pendiente de verificar

- DOC-7 y DOC-9: solo lectura.
- Oracle, SQLite y HSQLDB no se probaron en este módulo. En Oracle y SQLite el DDL es el del propio motor.
- No se probaron plantillas corporativas de Word o Excel.
- `_changes.py`, `_trace.py` y `_site_pages.py` se han leído solo en parte.
- No se ha ejecutado la suite de pruebas del proyecto.
