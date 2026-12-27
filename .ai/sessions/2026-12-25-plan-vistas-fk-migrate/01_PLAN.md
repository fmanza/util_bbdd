# Vistas y claves foráneas de `migrate`: PLAN

Riesgos y decisiones: [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md). Rutas bajo `src/util_bbdd/migrate/`. Base: 10.1.0 (`d5be3efb`).

**Objetivo**: que una vista migrada devuelva los mismos datos que en el origen o quede sin reescribir con un aviso, y que
una tabla con una clave foránea hacia una clave `UNIQUE` se cree en el destino.

## 1. Qué ha cambiado respecto a la auditoría

He creado el mismo corpus de vistas y tablas (36 vistas en MySQL y MariaDB, 35 en PostgreSQL, 49 en SQL Server y 52 en
Oracle) en MySQL 8.4, MariaDB 11.4, PostgreSQL 17, SQL Server 2022 y Oracle 23. Lo he migrado a los otros cuatro motores y
he comparado las **filas** de cada vista. Después he repetido la prueba con un prototipo del arreglo en memoria.

| 832 vistas migradas | Hoy | Con el prototipo |
|---|---|---|
| Mismos datos que en el origen | 453 | 655 |
| Se crean y devuelven **otros datos**, entregadas como «reescritas» | 196 | 0 |
| Entregadas como «reescritas», fallan al crearse o al leerlas | 156 | 3 |
| Sin reescribir, con aviso | 27 | 174 |
| Sentencias de tablas o índices rechazadas | 140 | 8 (D-3) |

El corpus busca los fallos: esas proporciones no son las de un esquema real.

**Los ocho hallazgos se reproducen en motor real:**

| Id | Origen → destino | En el origen | En el destino, hoy |
|---|---|---|---|
| MB-1 | MySQL, MariaDB y SQL Server → Oracle | `+ 2 horas`: `2024-01-02 01:00` | `2024-01-03 23:00` |
| MB-2 | Oracle → los cuatro | `COUNT(*)` con `ROWNUM <= 1`: 1 | 5, toda la tabla |
| MB-3 | SQL Server → MySQL y MariaDB | `DATEDIFF(hour)`: 2 | 1 (días) |
| MB-3 | SQL Server → PostgreSQL | `DATEDIFF(day)` de 23:00 a 01:00: 1 | 0 |
| MB-4 | SQL Server → Oracle | `TOP 40 PERCENT`: 2 filas | 5. `WITH TIES` pierde los empates |
| MB-5 | PostgreSQL → MySQL y SQL Server | `to_char(…, 'YYYY-MM')`: `2024-01` | `YYYY-MM` y `YYYY-01` |
| MB-6 | PostgreSQL y Oracle → MySQL, MariaDB y SQL Server | `sal::numeric`: 12,34 | 12 |
| MB-7 | Oracle → PostgreSQL, MySQL, MariaDB y SQL Server | `(fin - ini) * 24`: 2 | 0 en PostgreSQL, 24 en los demás |
| MA-1 | Los 20 pares | Tabla con FK a una clave `UNIQUE` | La tabla no se crea |

**Nuevo, con la misma causa:**

- `ADD_MONTHS` hacia Oracle: 29 de febrero + 1 mes da 31 de marzo en lugar de 29.
- `CAST(x AS DATE)` y `DATE(x)` hacia Oracle conservan la hora.
- `CAST(1.55 AS INT)`: SQL Server da 1 y los demás, 2.
- `CAST(x AS DECIMAL)` de SQL Server redondea a entero; en Oracle y PostgreSQL, no.
- `id / 2` de Oracle, con `id` entero, da 0 en PostgreSQL y SQL Server en lugar de 0,5.
- Una FK compuesta que nombra las columnas en otro orden que la clave, admitida en PostgreSQL y Oracle: MySQL, MariaDB y
  SQL Server rechazan la tabla, también si apunta a la clave primaria.
- Una FK hacia un índice **no único**, que MariaDB admite: ningún otro destino crea la tabla, tampoco MySQL 8.4.

MA-4 y MA-2 también se reproducen: tras un plan con `pg_schema="hr"`, la conexión del pool sigue en `hr`; y MySQL y MariaDB
rechazan la tabla con `AUTO_INCREMENT` (error 1075).

## 2. Solución por hallazgo

La causa común de MB-1 a MB-9 y MB-12 es que hoy se entrega como «reescrita» toda vista que sqlglot genera sin error. El
arreglo tiene dos partes: traducir bien lo habitual y una comprobación propia que deja sin reescribir
(`VIEW_NOT_REWRITTEN`, que ya existe) lo que no tenga un equivalente comprobado para esa pareja de motores.

Entre MySQL y MariaDB no cambia nada salvo `CHAR(n)`.

### Commit 1. `fix(migrate): traducir la aritmética de fechas de las vistas con su unidad` — MB-1, MB-3, MB-7, MB-8

Módulo nuevo `views/_dates.py` (unas 250 líneas); sustituye a `typed_date_arithmetic`, `interval_arithmetic`,
`_day_offset`, `oracle_target_date_functions` y `postgres_target_date_add` de `views/_rewrites.py:121-245`.

| Id | Cambio |
|---|---|
| MB-1 | Cada unidad se traduce como tal. Hacia Oracle: `NUMTODSINTERVAL` hasta semanas; meses, trimestres y años con `ADD_MONTHS` corregido, porque `ADD_MONTHS` pasa al último día del mes (29 de febrero + 1 mes da 31 de marzo) y los demás motores no |
| MB-3 | `DATEDIFF` de SQL Server se traduce como cambios de unidad (segundo a año) y el de MySQL, como diferencia de días sin hora. `WEEK` queda sin reescribir |
| MB-7 | El `DATE` de Oracle se trata como fecha con hora. Las cantidades no enteras (`1/24`, `0.5`) se suman en segundos. `fecha - fecha` da días con decimales |
| MB-7 | Quedan sin reescribir la resta de dos `TIMESTAMP` (da un intervalo) y `TIMESTAMP ± número` (Oracle quita las fracciones) |
| MB-8 | El resultado de cada operación lleva su tipo, así que `fecha - 1 + 1` se traduce entera |
| Tipos | Los enteros de Oracle se anotan como enteros (`id / 2`), `SYSDATE` como fecha con hora sin fracciones, y las columnas de una vista se conocen al traducir las que la leen (en orden de dependencia) |
| MB-9 | Restar hacia SQL Server usa `DATEADD` con signo negativo; hoy sale `DATE_SUB`, que no existe |

### Commit 2. `fix(migrate): no cambiar el número de filas ni los decimales de las vistas` — MB-2, MB-4, MB-6, MB-12

| Id | Cambio | Dónde |
|---|---|---|
| MB-2 | `ROWNUM` con agregados, `GROUP BY`, `HAVING`, `DISTINCT` o ventanas en la misma consulta: sin reescribir. El top-N con subconsulta ordenada sigue igual | `views/_rewrites.py:282` |
| MB-4 | `TOP 100 PERCENT` se quita. Otros porcentajes y `WITH TIES`: sin reescribir, salvo `WITH TIES` entre PostgreSQL y Oracle, que lo tienen los dos | `views/_fidelity.py` (nuevo) |
| MB-6 | `CAST` a decimal sin precisión: `DECIMAL(18,0)` si viene de SQL Server; desde PostgreSQL u Oracle hacia los que la exigen, `DECIMAL(38,10)` (D-2). Si la columna ya tiene precisión, se quita el `CAST` | `views/_fidelity.py` |
| Nuevo | `CAST` de decimal a entero: SQL Server trunca y los demás redondean; se añade `TRUNC` o `ROUND` | `views/_fidelity.py` |
| Nuevo | `CAST(x AS DATE)` y `DATE(x)` hacia Oracle llevan `TRUNC`: allí `DATE` conserva la hora | `views/_fidelity.py` |
| MB-12 | `CAST(x AS CHAR(3) CHARSET …)` conserva la longitud. `RIGHT(a,2) + LEFT(b,1)` se trata como texto | `views/_rewrites.py:71,157` |

### Commit 3. `fix(migrate): dejar sin reescribir las vistas sin equivalente comprobado` — MB-5, MB-9

| Id | Cambio | Dónde |
|---|---|---|
| MB-5 | El `::text` de los literales de PostgreSQL se quita antes de interpretar las máscaras de `to_char` | `views/_rewrites.py:104`, `views/transpiler.py` |
| MB-5 | Solo se traducen máscaras con año, mes, día, hora, minuto y segundo numéricos. Las demás y el `to_char` de un número: sin reescribir (entre PostgreSQL y Oracle siguen igual) | `views/_fidelity.py` |
| MB-9 | Comprobación final sobre el árbol: funciones de fecha sin equivalente comprobado (`ADD_MONTHS`, `MONTHS_BETWEEN`, `TRUNC(fecha)`, `TIMESTAMPDIFF`, `EXTRACT(EPOCH…)`, semanas) y `CONVERT` con estilo | `views/_fidelity.py`, `views/transpiler.py:_unsupported_reason` |
| — | `LAST_DAY`, `TRUNC(fecha, 'MM')` y el día de la semana de MySQL y PostgreSQL salen bien hoy y se siguen traduciendo; ese día de la semana hacia SQL Server deja de depender de `DATEFIRST` | `views/_dates.py` |

El aviso es el actual, «contiene {…}, sin traducción automática fiable». Los motivos nuevos van en
`data/i18n/{es,en}/migrate_warnings.json` como `fragment.*`, igual que `fragment.rownum`. No hay códigos nuevos.

### Commit 4. `fix(migrate): crear las claves UNIQUE dentro de su tabla si una FK las usa` — MA-1, MA-2

| Id | Cambio | Dónde |
|---|---|---|
| MA-1 | La clave única a la que apunta una FK del plan va como `CONSTRAINT … UNIQUE (…)` dentro del `CREATE TABLE` de su tabla y no se repite como índice. Vale también para la FK de una tabla sobre sí misma y para claves compuestas | `emitters/{mariadb,oracle,postgresql,sqlserver}.py`, función común nueva en `emitters/_index_sql.py` |
| MA-1 | Quedan fuera los índices parciales (`predicate`) y los `skipped`. Con columnas `INCLUDE` en SQL Server, que no las admite en una restricción, se añade el índice normal con otro nombre. El orden `DESC` de un índice tampoco cabe en la restricción; no afecta a los datos | `emitters/_index_sql.py` |
| MA-1 | Los pares de columnas de una FK compuesta se escriben en el orden de la clave a la que apunta, `UNIQUE` o primaria | `emitters/_index_sql.py` |
| MA-1 | FK de MySQL o MariaDB hacia un índice **no único**: aviso `FK_TARGET_NOT_UNIQUE` (D-3) | `transformers/_fk_types.py`, `ir/models.py` |
| MA-2 | En MySQL y MariaDB, si ninguna clave en línea empieza por la columna `AUTO_INCREMENT`, el índice que sí empieza por ella va dentro del `CREATE TABLE`; si no hay ninguno, se añade `KEY` (D-4) | `emitters/mariadb.py:288` |

- El orden de las sentencias no cambia, así que no hacen falta `ALTER TABLE` nuevos ni cambia la reanudación de un plan.
- La auditoría proponía mover esas FK al final y, solo en Oracle, crear la clave como restricción (con el índice da
  ORA-02270). Ponerla dentro de la tabla resuelve los cinco motores con una sola regla.
- En PostgreSQL, Oracle y SQL Server el nombre de la restricción es único por schema: se reserva con `claim_index_name`.
- Se calcula al emitir; no cambia el formato del plan guardado, pero sí `statements_sha256` de los planes con estas FK.

### Commit 5. `fix(migrate): devolver la conexión al pool con su search_path` — MA-4 (D-5)

`_execution.py:_run_dbapi`: con un `Engine` recibido y `SET search_path` en el plan, se guarda el valor anterior y se
restaura al terminar, también si falla o se cancela. Si no se puede restaurar, la conexión se invalida. Con
`SyncDatabaseManager` no hace falta: su `Engine` se libera.

### Commit 6. `docs(migrate)`

Incluye las entradas del CHANGELOG. El commit `release: v10.7.0` lo hace la sesión del bloque 4.

## 3. Pruebas

Todas fallan hoy y pasan después. Unitarias, sin motor:

| Fichero | Casos |
|---|---|
| `tests/unit/migrate/test_view_dates.py` (nuevo) | Unidades × destinos, signo negativo, fin de mes, cantidades con decimales, `DATEDIFF` por unidad, resta de `DATE` de Oracle, cadena `-1 + 1` |
| `tests/unit/migrate/test_view_fidelity.py` (nuevo) | `ROWNUM` con agregados, `PERCENT`, `WITH TIES`, decimales sin precisión, entero, máscaras, funciones sin equivalente; cada motivo tiene su texto en español e inglés |
| `tests/unit/migrate/test_view_transpiler.py` | `CHAR(3)`, `RIGHT + LEFT`, vista que lee otra vista, `NVL(fin, SYSDATE) - ini`; los casos que hoy salen bien no pasan a «sin reescribir» |
| `test_emitter*.py` (4) | FK a `UNIQUE`: simple, compuesta, con las columnas en otro orden, sobre la propia tabla, en un ciclo y con índice parcial; el índice no se repite; `AUTO_INCREMENT` |
| `test_plan_serialization.py` | Un plan guardado con una versión anterior se carga y emite la clave dentro de la tabla |
| `test_plan_progress.py` | `search_path` restaurado tras acabar, fallar y cancelar |

Integración: `tests/integration/test_migrate_views_e2e.py` incorpora el corpus de esta sesión
(`scripts/corpus.py`) y compara **filas** de origen y destino. Hoy solo suma días.

**Pruebas actuales que dan por bueno el fallo.** Con el prototipo, de las 3.154 de `tests/unit/migrate` pasan 3.143, se
omiten 2 y fallan 9, todas de `test_gate_ir.py`. Sus referencias
(`tests/fixtures/metadata_golden/{postgresql,sqlserver}_migrate_ir.json` y `migrate_gate/ir_plans.json`) fijan
`FOREIGN KEY (b, a) REFERENCES zz_mt_child (b, a)` con la clave primaria en `(a, b)`, que MySQL, MariaDB y SQL Server
rechazan. Hay que corregir esa línea y regenerar `ir_plans.json` con `UTIL_BBDD_UPDATE_GATE=1`, revisando el diff. Las de
vistas pasan todas: ninguna fija como correcto un resultado erróneo.

## 4. Documentación

- `docs/functional/migrate_views.md`: reglas de fechas, límites, decimales y máscaras; criterios de aceptación nuevos.
- `docs/api/migrate_views.md`: `_dates.py`, `_fidelity.py` y los motivos de `VIEW_NOT_REWRITTEN`.
- `docs/guides/ddl_migration_guide.md`: tabla de avisos y orden de emisión de claves únicas.
- `docs/functional/migrate_*_source.md`: dónde se crean las claves `UNIQUE`.
- Docstrings de `emit_statements` y del módulo `emitters/postgresql.py`.
- `CHANGELOG.md`: apartado «Cambios de comportamiento» con la sección 5.

## 5. Cambios de comportamiento

1. **Vistas que hoy se crean quedarán sin reescribir**, con `VIEW_NOT_REWRITTEN`. Hoy devuelven otros datos o fallan al
   crearse. Al ejecutar el plan, la sentencia de esa vista falla y, con `stop_on_error` (por defecto), el plan se detiene
   ahí: las tablas ya están creadas, pero no las vistas siguientes ni las rutinas.
2. Las vistas con fechas, decimales o textos traducidos de otra forma devolverán valores distintos a los de una migración
   hecha con una versión anterior. Quien ya las migró debe volver a crearlas.
3. Las claves `UNIQUE` a las que apunta una FK se crean como restricción dentro de la tabla, no como índice aparte.
4. `statements_sha256` cambia en los planes con esas FK o esas vistas. Un plan guardado y aprobado hay que revisarlo otra vez.
5. Un plan con una FK hacia un índice no único avisará antes de ejecutar (D-3).
6. `util_bbdd_web` (fija `10.1.0`): sin cambios de código. Al subir de versión, los planes guardados afectados darán
   `PlanChangedError` y habrá que regenerarlos. Muestra los avisos por su texto, así que los motivos nuevos salen solos.

## 6. Otros hallazgos de la auditoría

| Id | Dentro o fuera | Motivo |
|---|---|---|
| MB-8, MB-9, MB-12 | Dentro | Mismas funciones que MB-1, MB-3 y MB-6; no se pueden arreglar por separado |
| MA-2 | Dentro (D-4) | Misma causa que MA-1: la clave necesaria sale después del `CREATE TABLE` |
| MA-4 | Dentro (D-5) | Otra causa; lo dejó pendiente el bloque 2 |
| Los demás | Fuera | Otras causas; van aparte |

También fuera, vistos ahora: traducir `ADD_MONTHS`, `TRUNC(fecha)` y `CONVERT` con estilo (D-1), `FILTER` de PostgreSQL
hacia MySQL y MariaDB, y `DISTINCT ON` hacia Oracle; estos dos últimos son los 3 fallos que quedan en la tabla de la
sección 1. Al final quedaron sin reescribir, con su aviso.

## 7. Orden y versión

Orden nuevo, comunicado el 2026-12-25 por la sesión «Auditoría de código por módulos» como aprobado por el usuario:

- El bloque 5 sale en la **10.7.0** junto con el bloque 4 y ya no espera a que este se publique.
- Empieza cuando esa sesión avise, desde `develop` en ese momento (hoy, la 10.4.0), repitiendo antes el banco.
- No se tocan `_predicates.py` ni `comparar/`: son del bloque 4. Este plan no los necesita.
- PR propia a `develop`, solo cuando exista el tag `v10.6.0`. Antes, la rama se pone otra vez sobre `develop` y se repiten
  las pruebas.
- El cierre de la 10.7.0 lo hace la sesión del bloque 4, con las dos PR fusionadas. Antes de subir nada, el usuario lo
  confirma en esta sesión.

Orden interno: commits 1 a 6. El 4 y el 5 no dependen de los de vistas.
