# Auditoría del 2026-12-24: hallazgos corregidos

Auditoría de todo `src/util_bbdd/` sobre la 10.0.2. Este documento recoge los 111 hallazgos corregidos por completo entre la 10.1.0 y la 11.0.0, y tres más que
salieron al repasarla y se corrigieron en la 11.0.2. **No es la lista completa**: los hallazgos abiertos o corregidos solo en parte se llevan fuera del repositorio.

La corrección se comprobó el 2026-12-27 leyendo el código de la 11.0.1 y, en parte, ejecutándolo con SQLite. No se repitieron las pruebas en los demás motores.

El efecto de cada cambio en quien usa la librería está en el [CHANGELOG](../../../CHANGELOG.md).

| Versión | Corregidos | Tema principal |
|---|---|---|
| 10.1.0 | 9 | Pérdida de datos en `bulk`, `dump` y el pool de MariaDB |
| 10.2.0 | 27 | Conexiones, TLS, solo lectura y salidas generadas |
| 10.4.0 | 7 | Resultados falsos sin aviso |
| 10.6.0 | 12 | Datos perdidos en `bulk` y `dump`; managers |
| 10.7.0 | 20 | Vistas y claves de `migrate`; script de `comparar` |
| 10.8.0 | 35 | Catálogo, cargas y volcados que fallan, `analysis` y `doc` |
| 11.0.0 | 1 | Claves foráneas en el Engine de SQLite |
| 11.0.2 | 3 | Hallados al repasar la auditoría |

## bulk

| Id | Corregido en | Qué se corrigió |
|---|---|---|
| BK-01, BK-04 | 10.1.0 | UPDATE y DELETE con una clave que no cabe o es de otro tipo que la PK |
| BK-02 | 10.1.0 | UPDATE y DELETE con la clave primaria incompleta |
| BK-03 | 10.1.0 | Fallo al buscar huérfanas que se daba por correcto |
| BK-05 | 10.6.0 | DELETE con claves binarias |
| BK-06 | 10.6.0 | Huérfanas sin buscar en la carga paralela de PostgreSQL |
| BK-09 | 10.6.0 | `bulk_session()` anidada que confirmaba la exterior |
| BK-11 | 10.6.0 | Columnas que solo difieren en mayúsculas |
| BK-07, BK-08 | 10.8.0 | Resultado y recuento de filas cuando la carga paralela falla |
| BK-10 | 10.8.0 | Desactivar triggers sin ser superusuario en PostgreSQL |
| BK-12 | 10.8.0 | Diario de constraints que bloqueaba la carga siguiente |
| Repaso | 11.0.2 | INSERT repetido si la conexión se pierde durante el COMMIT |

## dump

| Id | Corregido en | Qué se corrigió |
|---|---|---|
| DP-1 | 10.1.0 | Vaciado que borraba en cascada tablas fuera del volcado |
| DP-2 | 10.1.0 | Destino vaciado cuando la tabla no existe en el origen |
| DP-3 | 10.1.0 | Origen y destino iguales sin detectar entre `mysql+` y `mariadb+` |
| DP-5 | 10.1.0 | Tabla repetida en la petición |
| DP-4 | 10.6.0 | Columnas que solo difieren en mayúsculas |
| DP-8 | 10.6.0 | Huella comparada con el catálogo en caché |
| DP-10 | 10.6.0 | Conversión de los `DOMAIN` de PostgreSQL |
| DP-6 | 10.8.0 | Un error de datos en una tabla detenía todo el volcado |
| DP-7 | 10.8.0 | Fallo al reconstruir índices que no constaba en el resultado |
| DP-9 | 10.8.0 | Tope de hilos con el mismo Engine en los dos lados |

## migrate

| Id | Corregido en | Qué se corrigió |
|---|---|---|
| MA-1 | 10.7.0 | Tablas con una clave foránea hacia una columna `UNIQUE` |
| MA-4 | 10.7.0 | `search_path` que quedaba cambiado en el pool |
| MB-1 a MB-9, MB-12 | 10.7.0 | Vistas migradas que devolvían otros datos: fechas, límites de filas, formatos y conversiones (MB-9, también en la 10.8.0) |
| MA-3 | 10.8.0 | Cancelar `undo` podía dejar una tabla sin su clave foránea |
| MA-5 | 10.8.0 | Tiempo de `emit_statements()` con muchos avisos |
| MA-6, MA-7 | 10.8.0 | Nombres de clave repetidos y `DATE` con valor por defecto hacia Oracle |
| MB-10, MB-11 | 10.8.0 | Nombres de columna y alias de las vistas |
| MB-13, MB-14 | 10.8.0 | `DECIMAL` fuera de rango y `BIT VARYING` sin longitud |

## metadata

| Id | Corregido en | Qué se corrigió |
|---|---|---|
| META-1, META-10 | 10.4.0 | SQL Server: definiciones que el usuario no puede ver y tipos espaciales |
| META-6 | 10.7.0 | MySQL 8: textos de los `CHECK` |
| META-2, META-5 | 10.8.0 | PostgreSQL: claves hacia tablas particionadas y columnas `VIRTUAL` |
| META-3, META-7 | 10.8.0 | Oracle: versión leída con error y columnas `INVISIBLE` |
| META-4 | 10.8.0 | SQL Server: índices particionados |
| META-9 | 10.8.0 | Tablas que solo difieren en mayúsculas |

## connection y factory

| Id | Corregido en | Qué se corrigió |
|---|---|---|
| CON-6 | 10.1.0 | `autocommit=False` en el pool de MariaDB |
| CON-1 | 10.2.0 | Pool de SQL Server sin validar ni limpiar conexiones |
| CON-2, CON-3, CON-15 | 10.2.0 | TLS que no se aplicaba como se pedía en Oracle, MariaDB y PostgreSQL |
| CON-4 | 10.2.0 (aviso) y 11.0.0 (error) | Ficheros TLS que no se usarían |
| CON-5 | 10.2.0 | Contraseña de `jdbc_url` visible en HSQLDB |
| CON-7, CON-8, CON-16 | 10.2.0 | Cierre de pools con consultas en curso o con un modo no válido |
| CON-9, CON-11 a CON-14 | 10.2.0 | `host` de PostgreSQL, modo thick de Oracle, espacios en la contraseña, `connect_timeout` y consejos del asesor |
| FAC-1 | 11.0.0 | Claves foráneas en el Engine de SQLite |

## managers, executors, query y validators

| Id | Corregido en | Qué se corrigió |
|---|---|---|
| COR-03 | 10.2.0 | Conexión sin devolver al cancelar |
| COR-04, COR-08 | 10.2.0 | Consultas que escribían pese a pedir solo lectura. Límites en `docs/api/query_execution.md` y `docs/api/validators_system.md` |
| COR-12 | 10.2.0 | Números negativos en las consultas con nombre |
| COR-15 | 10.2.0 | Valores de filas en los mensajes de error |
| COR-01, COR-06 | 10.4.0 | LOB sin leer que llegaban como un valor falso |
| COR-02 | 10.4.0 | `%` en las consultas con nombre de MariaDB |
| COR-05, COR-09 | 10.6.0 | Uso simultáneo del manager y de la conexión de catálogo |
| COR-07 | 10.6.0 | `read_only=True` con cambios pendientes |
| COR-16, COR-17 | 10.6.0 | `connection_status` con pool y cierre incompleto |
| COR-10, COR-11 | 10.8.0 | Parámetros con nombre |

## comparar

| Id | Corregido en | Qué se corrigió |
|---|---|---|
| CMP-10, CMP-13 | 10.2.0 | Nombres y definiciones que se salían de su sitio en el script y en Markdown |
| CMP-01 a CMP-03, CMP-05 | 10.7.0 | Textos, vistas, funciones y claves con el nombre del schema en el script |
| CMP-04, CMP-06, CMP-11 | 10.7.0 | Comparación de `NUMBER` y de valores por defecto |
| CMP-07, CMP-08 | 10.8.0 | Nombres que solo difieren en mayúsculas |
| Repaso | 11.0.2 | Nombre de las funciones de PostgreSQL en el script |
| Repaso | 11.0.2 | Llaves de los comentarios en el informe Markdown |

## analysis y doc

| Id | Corregido en | Qué se corrigió |
|---|---|---|
| ANA-06 | 10.2.0 | Nombres sin escapar en los grafos |
| ANA-01 a ANA-04 | 10.8.0 | Grafos con claves a otro schema, nombres parecidos y claves dobles |
| ANA-05 | 10.8.0 | Tiempo de generar todos los grafos |
| DC-3, DC-4, DC-16 | 10.2.0 | Nombres, comentarios y celdas que llegaban como código o fórmula |
| DC-13, DC-15 | 10.2.0 | Errores sin sanear y ruta local en los títulos |
| DC-1 | 10.4.0 | Nombre de salida cortado por un punto |
| DC-2 | 10.4.0 | Cambios en funciones sobrecargadas |
| DC-5 | 10.8.0 | DDL cortado en Excel sin aviso |
| DC-6 a DC-9 | 10.8.0 | Claves a otro schema, vistas con nombres parecidos, columnas en dos claves y hash de las vistas |
