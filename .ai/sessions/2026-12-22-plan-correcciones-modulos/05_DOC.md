# doc: PLAN + AUDIT_PLAN (util_bbdd 9.9.0, web 3.13.0)

Origen: [INFORME_DOC.md](../2026-12-22-auditoria-modulos/INFORME_DOC.md). Marco común: [00_PLAN_GENERAL.md](00_PLAN_GENERAL.md).

# PLAN

## Objetivo

Que el DDL mostrado sea el de la tabla y que el documento diga qué contiene y qué no.

**Requisito**: migrate 9.7.0, por el inicio e incremento de IDENTITY y los datos nuevos de índices.

## Fases

### F0. Pruebas en rojo

- **DDL de ida y vuelta** (`tests/integration/metadata/`): obtener el DDL, ejecutarlo en una base vacía y comparar los metadatos con los de la original. Con columna generada, IDENTITY, PK, FK, UNIQUE, CHECK e índices.
- Los ficheros de referencia de `test_metadata_golden.py` se regeneran a propósito y se revisan uno a uno.
- Presencia de cada tipo de objeto en los cuatro formatos.
- Línea base de tiempos y tamaños del informe.

### F1. DDL fiel (DOC-10, DOC-4)

| Motor | Cambio | Consultas |
|---|---|---|
| SQL Server | Coma entre PK y FK, columnas calculadas, UNIQUE y CHECK | Una por schema |
| PostgreSQL | Columnas generadas, IDENTITY y restricciones con `pg_get_constraintdef` | Una por schema |
| MySQL y MariaDB | `SHOW CREATE TABLE`, el DDL del propio motor | Una por tabla |
| Oracle, SQLite, HSQLDB | Sin cambios | Como hoy |

- El informe proponía a la vez `SHOW CREATE TABLE` y leer todo en una consulta. **No es posible en MySQL y MariaDB**: esa sentencia va tabla a tabla. Se prefiere la fidelidad.
- **Un solo punto de entrada** en `metadata`: `table_ddl(…)` para una tabla y su versión para todo el schema. Elige el método según el motor e indica el origen del texto: motor o reconstrucción. Hoy esa elección está repetida en `managers/_catalog_facade.py` y en la web.
- `mysql_table_ddl` se conserva: es pública y la usa la web. Queda como respaldo si `SHOW CREATE TABLE` no está permitido, con una nota visible.
- El SQL sigue solo en `metadata/` (ADR-003).

### F2. El documento dice lo que contiene

| ID | Cambio |
|---|---|
| DOC-1 | Apartado «Qué no incluye este documento» en los cuatro formatos, con el recuento de lo que exista y no se detalle |
| DOC-7 | Lista de tablas o secciones que no se pudieron leer, dentro del documento |
| DOC-13 | «Todas las columnas usan el de la base de datos» en lugar de «No hay información» |
| DOC-5 | Mensajes del motor por el saneado común y sin repetir |

### F3. Contenido que falta y ya se puede leer

| ID | Cambio |
|---|---|
| DOC-1 | CHECK y vistas materializadas |
| DOC-2 | Predicado, `INCLUDE`, orden y prefijo de los índices |
| DOC-3 | Inicio e incremento de IDENTITY; `ON UPDATE` en la tabla de columnas |
| DOC-11 | `ON DELETE` y `ON UPDATE` en Excel |

El catálogo `catalog.json` (ADR-006) recibe campos nuevos sin cambiar los actuales. En la primera generación tras actualizar, el apartado de cambios no debe marcar como modificadas todas las tablas.

### F4. Triggers y secuencias

Necesitan lectores nuevos en `metadata/` para los motores que los tienen. Se documenta nombre, tabla, momento y evento del trigger; y nombre, inicio e incremento de la secuencia. **Sin el cuerpo del trigger por defecto.**

Fase recortable: si se deja fuera, F2 ya informa de que existen.

### F5. Rendimiento y tamaño

| ID | Cambio | Puerta |
|---|---|---|
| DOC-6 | Dividir `tables_all.html` en páginas a partir de un umbral | Ninguna página de más de 2 MB con 800 tablas; el buscador sigue encontrando todo |
| DOC-12 | Excel: recorrer solo las columnas usadas | Hojas idénticas; 15 % menos con 800 tablas |
| DOC-9 | Acortar los nombres de fichero del HTML como en Markdown | Sin colisiones; enlaces válidos |

### F6. Auditoría y publicación de 9.9.0

### F7. Web 3.13.0

- El explorador llama a `table_ddl(…)` y deja de elegir por motor (`integrations/util_bbdd/metadata.py`, 108-131). Muestra si el DDL es del motor o reconstruido.
- Opciones para las secciones nuevas, con sus textos.
- `explorador.md` y `documentacion.md`: qué incluye el documento y de dónde sale el DDL en cada motor.

## Fuera de alcance

- Tipos enumerados, políticas por fila, eventos y agrupación de particiones: F2 los cuenta y avisa; no se detallan.
- Contenido común para los tres generadores antiguos: refactor posterior.
- Rendimiento de Word: sin mejora sencilla identificada.

# AUDIT_PLAN

## Riesgos

| Tipo | Riesgo | Mitigación |
|---|---|---|
| Funcional | El DDL cambia de aspecto en documentos existentes | Es la corrección; nota en el CHANGELOG |
| Funcional | `SHOW CREATE TABLE` incluye el valor actual de `AUTO_INCREMENT`: el documento cambiaría en cada carga | Quitarlo del texto (decisión DOC-D1) |
| Funcional | La numeración de secciones de las plantillas de Word puede moverse | Apartados nuevos al final; prueba con plantilla corporativa |
| Técnico | Una consulta por tabla en MySQL y MariaDB, que hoy no la tienen | Solo con el DDL activado, que viene desactivado; medir con latencia |
| Técnico | El SQL reconstruido de SQL Server ya es largo y frágil | La prueba de ida y vuelta es la puerta de F1 |
| Técnico | El usuario puede no tener permiso para contar algunos objetos | «No se pudo comprobar», nunca «no hay» |
| Técnico | `mysql_table_ddl` es pública | Se conserva su firma |
| Seguridad | CHECK, triggers y DDL pueden contener datos sensibles en literales | Cuerpo de triggers desactivado por defecto; la guía lo advierte |
| Seguridad | Contenido nuevo del catálogo en HTML, Markdown y Excel | Mismo escape que el resto; ampliar las pruebas con nombres hostiles a los campos nuevos |
| Seguridad | Dividir el HTML en páginas dentro del marco aislado de la web | Sin peticiones de red (`connect-src 'none'`): páginas estáticas, no carga dinámica |

## Simplificaciones aplicadas

- Avisar primero (F2) y ampliar después (F3 y F4).
- Páginas estáticas en lugar de carga por partes, que la política de seguridad de la web impide.

## Decisiones

| ID | Decisión | Recomendación |
|---|---|---|
| DOC-D1 | Valor de `AUTO_INCREMENT` en el DDL | **Quitarlo**: es un dato, no estructura |
| DOC-D2 | Incluir F4 (triggers y secuencias) | **Sí**, sin el cuerpo de los triggers |
| DOC-D3 | Secciones nuevas activadas por defecto | CHECK e índices, **sí** (dentro de cada tabla); triggers y secuencias, **no** |

## Veredicto: GO_CONDICIONAL

Condiciones: migrate 9.7.0 publicada, DOC-D1 a DOC-D3 aprobadas y DDL ejecutable en PostgreSQL, SQL Server, MySQL y MariaDB.

# Decisiones y medidas (2026-12-23)

| Decisión | Respuesta |
|---|---|
| DOC-D1 | Quitar el valor de `AUTO_INCREMENT` del DDL |
| DOC-D2 | Triggers y secuencias, con el cuerpo del trigger como opción apagada |
| DOC-D3 | **Todo activado por defecto**, triggers y secuencias incluidos |
| DDL de PostgreSQL y SQL Server | Una consulta por schema |
| DDL de MySQL y MariaDB | `SHOW CREATE TABLE`, una por tabla |
| `tables_all.html` | Filas como datos en una sola página, no dividirla: la búsqueda, el orden y la exportación trabajan sobre todas las filas |
| Excel | Limitar el recorrido a las celdas de la fila |

| Medida | Antes | Después |
|---|---|---|
| DDL PostgreSQL, 800 tablas (0 / 20 ms) | 0,64 / 17,5 s | 0,10 / 0,12 s |
| DDL SQL Server, 400 tablas | 2,59 / 11,9 s | 1,74 / 1,77 s |
| `SHOW CREATE TABLE` en MariaDB, 400 tablas | sin consultas | 0,24 / 8,6 s |
| Página de columnas, 800 tablas (prototipo) | 16 MB, 2,5 s | 2,2 MB, 0,07 s |
| Excel, 800 tablas y 400 vistas (prototipo) | 9,5 s | 6,8 s |

**Comprobado con el código final**: página de columnas 2,1 MB con 800 tablas (19.200 filas; búsqueda, orden, paginación y
exportación probadas en el navegador integrado); Excel 7,0 s con cinco hojas más, y las 400.125 celdas iguales en valor y
formato a las del recorrido anterior.
