# comparar: PLAN + AUDIT_PLAN (util_bbdd 9.8.0, web 3.12.0)

Origen: [INFORME_COMPARAR.md](../2026-12-22-auditoria-modulos/INFORME_COMPARAR.md). Marco común: [00_PLAN_GENERAL.md](00_PLAN_GENERAL.md).

# PLAN

## Objetivo

Que el script de sincronización se pueda aplicar sin perder nada y que «sin diferencias» sea cierto o diga qué no se ha comparado.

**Requisito**: migrate 9.7.0, por el inicio e incremento de IDENTITY y los datos nuevos de índices.

## Fases

### F0. Pruebas en rojo

- **Ida y vuelta** (`tests/integration/test_comparar_roundtrip.py`, nuevo): crear origen y destino, comparar, aplicar el script y volver a comparar. Debe dar cero diferencias y conservar los atributos que no cambiaban. En los cinco motores; la auditoría no probó Oracle.
- Un caso por cada una de las siete diferencias que hoy no se detectan (C-3).
- Se cambian a propósito las pruebas que fijan el `MODIFY COLUMN` parcial en `tests/comparar/test_diff_reporters.py` (1196-1213, 1449-1475 y 1535-1552).

### F1. Script que no daña el destino

| ID | Cambio | Ficheros |
|---|---|---|
| C-1 | MySQL y MariaDB: un solo `MODIFY COLUMN` por columna, con la definición completa | `reporters/sql_reporter.py` |
| C-16 | SQL Server: intercalación sin comillas | `sql_reporter.py` |
| C-17 | SQL Server: `NULL`/`NOT NULL` junto al cambio de tipo | `sql_reporter.py` |
| C-2 | Índice con expresión: emitirlo completo o dejarlo comentado; nunca recortado | `comparator.py`, `sql_reporter.py` |
| C-8 | Tablas nuevas con identidad y acciones de FK | `sql_reporter.py` |

**Definición completa para C-1**: se parte de la columna del **destino** y se cambian solo los atributos con diferencia. Así el script no aplica cambios que el informe no enseña. Si falta la definición (comparación sin conexión), la sentencia sale comentada.

### F2. Orden y forma del script

| ID | Cambio |
|---|---|
| C-6 | Quitar primero las FK de las tablas que se eliminan y ordenar los `DROP` por dependencias |
| C-7 | `GO` entre vistas en SQL Server |
| C-14 | `DELIMITER` en MySQL y MariaDB, `/` en Oracle |
| C-5 | Las definiciones del script son las originales; la normalización solo se usa para comparar |

### F3. Diferencias que hoy no se ven

| ID | Cambio |
|---|---|
| C-3 | Comparar orden de la PK, `ON DELETE`/`ON UPDATE`, CHECK, predicado y expresiones de índice, columnas generadas |
| C-4 | Normalizar solo el código, no los literales. `SECURITY`, `LANGUAGE`, `STRICT` y similares se comparan |
| C-9 | Tablas que solo difieren en mayúsculas: aviso en lugar de pisarse |
| C-10 | Entre motores distintos, comparar por familia, longitud y precisión con los campos de `ColumnMeta`; si no se reconoce, indicar «no comparable» |
| C-13 | Nombres automáticos: exigir también que coincidan tabla y columnas |

**Entre motores distintos**, CHECK, predicados y columnas generadas se comparan solo como «existe o no», porque cada motor reescribe la expresión.

Los resultados se añaden al modelo con campos y tipos de diferencia nuevos, todos con valor por defecto.

### F4. Lectura en paralelo y documentación

- **C-15**: leer origen y destino a la vez. Puerta: al menos 25 % menos con dos conexiones con latencia; si no, se descarta.
- `SchemaDiff.not_compared`: lista de lo que no se pudo comparar y por qué; también en los informes y en la cabecera del script.
- **C-12**: guías al día, con una tabla de lo que se compara y lo que no.
- **C-11**: documentar el `Protocol`. No se amplía: añadir métodos rompería a quien lo implementa.

### F5. Auditoría y publicación de 9.8.0

### F6. Web 3.12.0

- Mostrar los tipos de diferencia nuevos y el apartado «No comparado», que llegan en el resultado de la librería.
- La advertencia de revisar el script la escribe la librería en su cabecera; la web no la duplica.
- Contrato OpenAPI, textos y guía.

## Fuera de alcance

- Separar un emisor por motor: refactor posterior.
- Que la web ejecute el script: seguirá siendo solo descarga.

# AUDIT_PLAN

## Riesgos

| Tipo | Riesgo | Mitigación |
|---|---|---|
| Funcional | Esquemas que hoy salen iguales mostrarán diferencias; un CI que use `has_differences` puede empezar a fallar | Nota destacada en el CHANGELOG y decisión C-D1 |
| Funcional | Falsos positivos: el motor reescribe las expresiones al guardarlas | Entre iguales se compara lo que devuelve cada catálogo; prueba con dos bases creadas con el mismo DDL: cero diferencias |
| Funcional | Entre versiones distintas del mismo motor la reescritura puede variar | Se marca como «revisar», no se generan cambios automáticos |
| Técnico | Componer la definición completa puede olvidar un atributo | La prueba de ida y vuelta es la puerta de F1 |
| Técnico | Leer CHECK añade una consulta por schema | Por lotes, según ADR-003 |
| Técnico | Reutilizar el motor de tipos de `migrate` sería más preciso, pero está en la misma capa que `comparar` y las reglas de arquitectura prohíben ese import | Se usa solo `metadata`, que ya es dependencia |
| Técnico | C-15 usa dos conexiones a la vez | Si el usuario pasa la misma conexión en ambos lados, en serie |
| Seguridad | Las definiciones originales van al script | Ya ocurre hoy; el escape de los informes HTML y Markdown no cambia y sus pruebas siguen |

## Simplificaciones aplicadas

- Sin equivalencia de expresiones entre motores: es costosa y poco fiable.
- C-1 se resuelve en un solo punto común a las cuatro ramas actuales.

## Decisiones

| ID | Decisión | Recomendación |
|---|---|---|
| C-D1 | ¿Las diferencias nuevas cuentan en `has_differences`? | **Sí**: son diferencias reales. La nota de versión lo avisa |
| C-D2 | Base de la definición completa en C-1 | **El destino**, con los cambios encima |
| C-D3 | Índice con expresión sin traducción | **Comentado** en el script |

## Veredicto: GO_CONDICIONAL

Condiciones: migrate 9.7.0 publicada, C-D1 a C-D3 aprobadas y prueba de ida y vuelta en verde en los cinco motores.
