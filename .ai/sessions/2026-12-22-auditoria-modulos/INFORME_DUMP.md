# Informe de auditoría: módulo `dump`

- **Fecha**: 2026-12-22
- **Versiones**: util_bbdd 9.4.0 (`c60a3899`), util_bbdd_web 3.8.1 (`d64695a`)
- **Alcance**: `src/util_bbdd/dump/` (13 ficheros, 5 279 líneas) y su uso en la web. Solo lectura: no se ha cambiado código.

**Cómo leer el estado de cada hallazgo**

- **Ejecutado**: reproducido en contenedores desechables (PostgreSQL 17, MariaDB 11.4, MySQL 8.4, SQL Server 2022).
- **Lectura**: deducido del código, sin reproducir.

## 1. Conclusión

El volcado tiene buenas protecciones en la web (vista previa, huella, confirmación, diario de constraints), pero **puede terminar en `success` con datos perdidos o cambiados**:

1. **D-1 (crítica)**: con `server_side_copy="auto"` entre dos bases o servidores distintos, el destino se copia sobre sí mismo. Con vaciado previo, queda a cero filas. La opción viene desactivada.
2. **Valores alterados sin aviso**: números en `jsonb`, intervalos con meses y microsegundos hacia SQL Server.
3. **D-20**: con las opciones por defecto, una tabla vacía deja la identidad de SQL Server en 0.

## 2. Últimos cambios

- **9.1.0**: copia en el servidor (`408764ac`), comprobación de tipos y políticas de valores (`e89b60f1`), lotes acotados por bytes (`a380d15b`), huella y recuento estimado (`ebecfc1d`).
- **9.2.0**: validación de FK tras perder la conexión (`c65cdbb7`).
- **9.3.0**: lector con tuplas (`a08afcb6`) y cadenas de bits hacia destino booleano o numérico (`602fc750`).
- **D-1 lo introduce uno de estos cambios**: el plan de la ola 15 pedía «misma instancia comprobada por URL» (`2026-12-18-ola15-rendimiento-tipos/PLAN_AUDIT_PLAN.md:257`) y el código solo comprueba que el motor sea el mismo.

## 3. Hallazgos

| ID | Severidad | Estado | Se nota | Hallazgo |
|---|---|---|---|---|
| D-1 | **Crítica** (opción no predeterminada) | Ejecutado | No | La copia en servidor lee del destino, no del origen |
| D-3 | Alta | Ejecutado | Solo log | Si falla el vaciado, la carga sigue: duplicados |
| D-2 | Alta | Ejecutado | No | `success` aunque el recuento final no cuadre |
| D-15 | Alta | Ejecutado | No | `jsonb`: los números pasan por `float` y pierden dígitos |
| D-16 | Alta | Ejecutado | No | `interval`: los meses se convierten en días |
| D-14 | Alta | Ejecutado | No | Hacia SQL Server se pierden microsegundos según el resto de columnas |
| D-20 | Alta | Ejecutado | No | Tabla vacía: la siguiente fila recibe el id 0 (SQL Server) |
| D-18 | Alta | Ejecutado | Error | Cualquier `TIME` de MySQL falla hacia SQL Server |
| D-6 | Media | Ejecutado | No | `sql_variant` pierde precisión y formato |
| D-4 | Media | Ejecutado | No | MariaDB: vaciar una tabla padre deja filas hijas huérfanas |
| D-5 | Media | Ejecutado | No | PostgreSQL: se activan triggers que ya estaban desactivados |
| D-7 | Media | Ejecutado | No | Tablas que solo difieren en mayúsculas van al mismo destino |
| D-17 | Media | Ejecutado | No | `datetimeoffset` a texto pierde el desplazamiento |
| D-19 | Media | Ejecutado | Error | `inet` hacia SQL Server e infinitos hacia MySQL fallan |
| D-12 | Media | Lectura | No | Sin lectura consistente entre tablas |
| D-8 | Baja | Lectura | — | `COUNT(*)` de tablas que no existen en el destino |
| D-9 | Baja | Lectura | — | La comprobación de tamaño usa longitudes en bytes |
| D-10 | Baja | Lectura | — | El paralelo espera a que acabe cada nivel |
| D-11 | Baja | Lectura | — | `FETCH FIRST` no existe en Oracle 11 |

### D-1. La copia en servidor puede borrar el destino

- **Dónde**: `orchestrator.py`, 1242-1282, y `_server_copy.py`.
- **Causa**: la sonda y el `INSERT … SELECT` se ejecutan en la conexión **destino**. Si origen y destino son servidores (o bases) distintos y existe allí el mismo `esquema.tabla`, la sonda acierta y se copia el destino en sí mismo. `same_dialect` solo compara el nombre del motor.
- **Prueba** en PostgreSQL, MariaDB, MySQL y SQL Server, con dos bases del mismo servidor y las mismas tablas. Entre dos servidores el código sigue el mismo camino, pero ese caso no se ejecutó:

| Opciones | Resultado | Estado informado |
|---|---|---|
| Con vaciado previo | 0 filas en el destino | `success` |
| Sin vaciado, tabla sin PK | Filas del destino duplicadas | `success` |

- **Web**: ofrece la opción si el motor coincide (`domain/runs/operations.py:631`, `integrations/util_bbdd/dump.py:96` y `150`, `jobs/operations/dump.py:54`). Por defecto está en `off`.
- **Propuesta**:
  1. Comprobar que ambas conexiones son la misma instancia: identificador del servidor (`@@server_uuid`, `pg_control_system()`, `@@SERVERNAME`…) y base de datos, no solo la URL.
  2. Rechazar la copia si la tabla origen y la destino son la misma.
  3. Comparar siempre el recuento final con el del origen.
  4. Hasta corregirlo, retirar la opción del formulario web.

### D-2 y D-3. Un volcado incompleto se da por bueno

- **D-3** (`orchestrator.py`, 912-938): si `TRUNCATE` o `DELETE` falla (permisos, FK), solo se escribe un `WARNING` y la carga continúa sobre los datos antiguos. En una tabla sin PK quedan duplicados.
- **D-2**: el resultado incluye `source_rows` y `target_rows_after`, pero nadie los compara. La web tampoco (`jobs/operations/dump.py`, 203-207), aunque sí lo hace en la carga bulk con `bulk.verify`.
- **Propuesta**: si se pidió vaciar y no se pudo, marcar la tabla como `error` sin cargarla. Añadir un estado o aviso de «recuento distinto».

### D-14, D-15, D-16 y D-20. Datos cambiados sin aviso

| ID | Valor en el origen | Valor en el destino | Par |
|---|---|---|---|
| D-15 | `12345678901234567890.123456789` en `jsonb` | `12345678901234567000` | PG → PG |
| D-15 | El mismo | `1.2345678901234567e19` | PG → MySQL |
| D-15 | `0.10` en `jsonb` | `0.1` | PG → PG |
| D-16 | `1 mon` | `30 days` | PG → PG |
| D-16 | `1 year 2 mons` | `425 days` | PG → PG |
| D-14 | `.123456` | `.123000` | PG → SQL Server con otra columna `bytea`; SQL Server → SQL Server |

- **D-15**: psycopg entrega `jsonb` ya convertido a objetos de Python. Propuesta: leer `columna::text` en la proyección, como se hace con `money`.
- **D-16**: Python representa el intervalo como `timedelta`, que no tiene meses. Propuesta: la misma proyección a texto.
- **D-14**: si una columna del lote no admite OPENJSON, todo el lote pasa a `executemany` y pymssql recorta a milisegundos. `docs/guides/drivers.md:307` menciona el recorte, pero el volcado no avisa. Misma causa que B-1 en `bulk`.
- **D-20**: `bulk/_support/pk_sync.py:214-216` ejecuta `DBCC CHECKIDENT (…, RESEED, 0)` si la tabla está vacía. El comentario supone que la siguiente fila tomará el valor inicial; en una tabla nueva o truncada, SQL Server asigna exactamente 0. Resultado de la prueba: id 0 con `sync_pk_sequences=True` (predeterminado en librería y web) e id 1 con `False`. Propuesta: no sincronizar tablas vacías.

### D-18 y D-19. Tipos que hacen fallar la tabla

- `TIME` de MySQL llega como `timedelta` y pymssql responde `Unsupported parameter type: <class 'datetime.timedelta'>`. Hacia PostgreSQL funciona, salvo valores negativos o de más de 24 horas.
- `inet` de PostgreSQL hacia SQL Server: `Unsupported parameter type: IPv4Interface`.
- `Infinity` hacia MySQL o MariaDB: `inf can not be used with MySQL`. `nan_policy` no cubre infinitos.
- `migrate` no avisa con `TIME`, así que el usuario lo descubre al volcar. Con `inet` sí avisa de que pasa a `VARCHAR(45)`, un tipo en el que el volcado luego no puede escribir.

### Resto de hallazgos ejecutados

- **D-6** `sql_variant` se lee con `CAST AS NVARCHAR(4000)`: una fecha `15:04:05.123` queda en `Dec 22 2026  3:04PM`; el `float` `12345678.123456789`, en `1.23457e+007`; el `money` `1234.5678`, en `1234.57`. La proyección está documentada (`docs/api/dump.md:122`); la pérdida, no.
- **D-4** MariaDB: `FOREIGN_KEY_CHECKS=0` permite truncar una tabla padre cuya hija no está en el volcado. PostgreSQL y SQL Server lo impiden.
- **D-5** `ENABLE TRIGGER ALL` activa también los triggers que el usuario tenía desactivados. En SQL Server, una FK que ya estaba en `NOCHECK` aparece como `failed`. El texto sale de `bulk/_support/dialect.py:21`, así que `bulk` comparte el problema.
- **D-17** La política por defecto `timezone_policy="naive"` descarta la zona. Está documentada, pero `migrate` propone `VARCHAR(35)` para conservarla y el volcado no avisa de la contradicción.

## 4. Transformación de datos: prueba completa

Se migró, volcó y comparó valor a valor en siete pares. El DDL se aplicó entero en todos.

| Par | Resultado |
|---|---|
| PG → MariaDB, MySQL, SQL Server | `success` con D-14, D-15 y D-16; `numeric` sin precisión, a 10 decimales (con aviso) |
| SQL Server → PG | Sin diferencias |
| SQL Server → MySQL | Solo D-17 y cambios de representación |
| MySQL → PG | Error con `TIME` negativo o de más de 24 h |
| MySQL → SQL Server | Error con cualquier `TIME` (D-18) |

## 5. Rendimiento (lectura del código, sin medir)

- **Copia en servidor**: una sola sentencia por tabla, sin rangos de PK (previstos en el plan), ni `TABLOCK` en SQL Server ni `APPEND` en Oracle.
- **D-10**: `_load_parallel` (1596-1618) procesa por niveles de FK. Una tabla grande retrasa el nivel siguiente aunque no dependa de ella. Propuesta: lanzar cada tabla cuando acaben sus propias dependencias.
- **D-8**: `_safe_count` (611-622) cuenta tablas que no se van a volcar. En tablas grandes es un recorrido completo para un dato informativo.
- **D-14** también afecta al rendimiento: salir de OPENJSON baja la velocidad unas 5 veces (medido en `bulk`).

## 6. Seguridad y web

- **Bien resuelto**: huella de la estructura, confirmación escribiendo «VACIAR» y el alias, permiso `data.write` más rol propietario, diario de constraints con restauración y mensajes saneados.
- **W-1 (media, lectura)**: `active_write` (`domain/runs/targets.py:44`) busca otra escritura por proyecto y alias. La misma base con otro alias, o desde otro proyecto, no queda protegida. El ADR-008 lo limita al proyecto, pero `volcado.md:53` promete «el mismo destino». Propuesta: comparar host, puerto y base, o corregir la guía.

## 7. Deuda técnica

- `orchestrator.py` tiene 2 179 líneas y mezcla planificación, limpieza, lectura, carga y verificación.
- Dos funciones superan la complejidad 10 (`_models.py:261`, con 18).
- 10 `except Exception`; conviene revisar los que solo registran, por lo visto en D-3.

## 8. Orden de trabajo propuesto

| Orden | Qué | Por qué |
|---|---|---|
| 1 | D-1 (retirar de la web y corregir) | Pérdida total de datos |
| 2 | D-3, D-2 | Fallos que hoy pasan por éxito |
| 3 | D-20, D-15, D-16 | Cambios pequeños que corrigen datos |
| 4 | D-14 junto con B-1 | Causa común en `bulk` |
| 5 | D-18, D-19 y aviso en `migrate` | Fallos previsibles antes de volcar |
| 6 | D-4, D-5, D-7, W-1 | Protección del destino |
| 7 | D-10, D-8 y división del orquestador | Rendimiento y mantenimiento |

## 9. Pendiente de verificar

- D-8 a D-12 y las mejoras de la sección 5: solo lectura.
- Oracle no se probó en el volcado.
- No se ha ejecutado la suite de pruebas del proyecto.

## Fuentes

- [SQL Server: DBCC CHECKIDENT](https://learn.microsoft.com/es-es/sql/t-sql/database-console-commands/dbcc-checkident-transact-sql)
