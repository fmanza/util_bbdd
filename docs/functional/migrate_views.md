# Migración de vistas entre motores

## 1. Descripción General

Al migrar un schema con `MigrationPlanner`, el SQL de cada vista se reescribe al dialecto del motor destino: nombres
de tablas y columnas del plan, funciones equivalentes, sintaxis de límites de filas, aritmética de fechas y
construcciones propias del origen (outer join `(+)` de Oracle, `ROWNUM`, `ILIKE`, agregados de texto). Antes de
ejecutar el plan, las vistas se pueden validar contra el destino sin dejar cambios.

Cubre los 20 pares entre Oracle, MariaDB, MySQL, SQL Server y PostgreSQL. La reescritura usa
[sqlglot](https://github.com/tobymao/sqlglot), una dependencia opcional (`pip install "util_bbdd[migrate]"`); sin ella,
las vistas se copian sin reescribir, como hasta la versión 0.19.0.

**Precondiciones:**

- Las mismas que la migración DDL del motor origen (ver las páginas de cada origen en «Migración de Esquemas»)
- Para reescribir: sqlglot instalado (extra `util_bbdd[migrate]`)
- Para validar con destino PostgreSQL o SQL Server: conexión al servidor destino con permiso para crear tablas y
  vistas (se deshacen al terminar)

## 2. Reglas de Negocio

| Regla | Descripción | Impacto si se viola |
|---|---|---|
| Estrategia por defecto `"auto"` | Reescribe si sqlglot está instalado; si no, copia el SQL sin reescribir | Sin sqlglot, las vistas suelen fallar al crearse en otro motor |
| Nombres del plan | La vista usa los nombres de tablas, vistas y columnas del destino (mayúsculas en Oracle, truncados si hace falta) y pierde el prefijo del schema origen | Una vista que apunte al schema origen no existe en el destino |
| Aviso por vista reescrita | Cada vista reescrita lleva un aviso `INFO` «VIEW (reescrita)» para revisarla | — |
| Semántica de Oracle | Si el origen o el destino es Oracle, aviso `WARNING`: en Oracle la cadena vacía es `NULL`. Una concatenación con `NULL` se reescribe para dar lo mismo que en el origen (10.8.0) | La vista se crea, pero puede devolver otros datos donde el origen distingue la cadena vacía de `NULL` |
| Jerarquías de Oracle | `START WITH` + `CONNECT BY PRIOR a = b` sobre una sola tabla (con `AND LEVEL <= n` opcional en la condición, `LEVEL`, `SYS_CONNECT_BY_PATH` sobre texto variable o enteros, `CONNECT_BY_ROOT` y `CONNECT_BY_ISLEAF`) se convierte en una CTE recursiva; el `WHERE` se aplica **después** de recorrer la jerarquía, como en Oracle, y no convierte en hoja a un nodo cuyos hijos filtra. El generador `FROM dual CONNECT BY LEVEL <= n` también | Un filtro aplicado dentro de la jerarquía podaría las ramas bajo un nodo filtrado |
| `NOCYCLE` | La CTE guarda los valores de la columna de `PRIOR` del camino: en PostgreSQL, un array de texto; en MySQL, MariaDB y SQL Server, un texto separado por `CHAR(31)` que se busca en binario (claves numéricas o de texto; una clave con `CHAR(31)` podría dar un falso ciclo). No baja a una fila que ya está en él y `CONNECT_BY_ISLEAF` no cuenta ese hijo, como Oracle. `CONNECT_BY_ISCYCLE` vale 1 si la fila tiene un hijo que ya está en el camino (ella misma incluida) y que la condición visitaría (con `AND LEVEL <= n`, un hijo más allá del nivel máximo no cuenta). Una fila con `NULL` en esa columna se conserva. Supone que esa columna identifica la fila (una clave). Con claves de texto que solo difieren en mayúsculas o acentos, el destino debe usar una collation binaria o que las distinga (con la de por defecto de MySQL, MariaDB y SQL Server, `'A' = 'a'` también en la condición `CONNECT BY`). El camino de MySQL/MariaDB admite unos 10 000 caracteres (más da error 1406) | Sin `NOCYCLE`, un ciclo en los datos no termina o supera el límite de recursión |
| `ORDER SIBLINGS BY` | Una CTE previa numera los hermanos (`ROW_NUMBER()` por padre) con las mismas claves y el mismo orden de `NULL` que Oracle; la CTE recursiva encadena esos números y la vista ordena por esa ruta: orden en profundidad con los hermanos ordenados. Claves: columnas de la tabla. SQL Server no admite `ORDER BY` en una vista: se convierte sin el orden y el aviso lo dice | Sin él, el orden de las filas de la vista no es el de Oracle |
| `SELECT *` en una jerarquía | Se expande con las columnas de la tabla, en su orden, antes de convertir; en el generador `FROM dual` la vista se copia sin reescribir | La CTE solo lleva las columnas que usa la consulta |
| Límite de recursión y ciclos | Aviso `WARNING` «VIEW (jerarquía)»: SQL Server corta a 100 niveles y MySQL a 1000 (una vista no puede ampliarlo); en PostgreSQL y MariaDB un ciclo en los datos hace que la consulta no termine (salvo con `NOCYCLE`). El generador con más filas que ese límite se copia sin reescribir | Jerarquías profundas o datos con ciclos fallan al consultar la vista |
| Fechas con su unidad | Las sumas, restas y diferencias de fechas dan el resultado del motor origen: horas y fracciones de día (`fecha + 1/24` de Oracle), `DATEDIFF` como cambios de unidad (SQL Server) o como días (MySQL), y meses sin saltar al fin de mes hacia Oracle (10.7.0) | Una suma de horas aplicada como días cambia los datos sin dar error |
| Funciones con el mismo nombre y otro resultado | `AVG` de un entero y `ROUND(x, n, 1)` (SQL Server), `GREATEST` y `LEAST` con `NULL`, `LENGTH` y `LEN`, `SUBSTR`, `LEFT` y `RIGHT` con posiciones o longitudes 0 o negativas, `INSTR`, `LOCATE` y `CHARINDEX` se reescriben con el resultado del origen (10.8.0) | La vista se crearía, pero con otros datos |
| `BIT` y booleanos | `flag = 1`, `ISNULL(flag, 0)` o `flag * n` de SQL Server se adaptan al `BOOLEAN` de PostgreSQL, y al revés: `WHERE flag`, `IS TRUE`, `bool_or` y una comparación usada como valor (también las de MySQL, `SUM(a > 0)`) se adaptan a los motores que no la admiten (10.8.0) | La vista fallaría al crearse |
| Patrones de `LIKE` | `'a\_%'` de PostgreSQL y MySQL lleva `ESCAPE '\'` en SQL Server y Oracle, y `'%[_]%'` de SQL Server pasa a `'%\_%'` (10.8.0) | La vista buscaría la barra o los corchetes y daría otras filas |
| Textos `CHAR(n)` | Al concatenarlos, medirlos, buscarlos con `LIKE` o pasarlos por una función, también desde una subconsulta, se completan con espacios o se les quitan según el origen. Hacia Oracle, también al compararlos con un `VARCHAR`. `CAST(x AS CHAR)` de MySQL, que no corta ni completa, da un texto variable (10.8.0) | La vista daría otro texto u otra longitud |
| Textos hacia SQL Server | Los literales con letras de fuera del inglés llevan `N'…'` y las conversiones a texto usan `NVARCHAR` (10.8.0) | Se perderían, sin error, los caracteres que no están en la página de códigos del servidor |
| Mismo número de filas y decimales | `ROWNUM` con agregados, `TOP n PERCENT` y `WITH TIES` no se convierten en un límite normal; un `CAST` a decimal o a entero redondea o trunca como el origen (10.7.0) | La vista devolvería más o menos filas, u otros importes |
| Sin traducción fiable → sin reescribir | `CONNECT BY` fuera del subconjunto anterior, `ROWNUM` fuera de un límite de filas, funciones y formatos de fecha sin equivalente comprobado (10.7.0) o SQL que sqlglot no entiende se copian tal cual con aviso `WARNING` «VIEW (sin reescribir)» | Hay que adaptar esa vista a mano |
| Referencias externas | Una vista que usa objetos fuera del schema migrado se reescribe con aviso `WARNING` «VIEW (referencia externa)» | El objeto referenciado debe existir en el destino |
| Validación sin cambios | En PostgreSQL y SQL Server se crean tablas y vistas en una transacción que se deshace; en MySQL, MariaDB y Oracle (el DDL confirma solo) se comprueba solo la sintaxis | Validar con DDL no transaccional dejaría objetos en el destino |

## 3. Casos de Uso

### Flujo principal

```mermaid
sequenceDiagram
    actor Dev as Desarrollador / DBA
    participant Plan as Planificador de Migración
    participant Rew as Reescritura de vistas
    participant Dst as Motor destino

    Dev->>Plan: Configurar (origen, destino, estrategia de vistas)
    Dev->>Plan: Planificar (conexión origen, schema)
    Plan->>Rew: SQL de cada vista + nombres y tipos del plan
    alt Traducción fiable
        Rew-->>Plan: SQL en el dialecto destino + aviso INFO
    else Construcción sin traducción
        Rew-->>Plan: SQL original + aviso WARNING
    end
    Dev->>Plan: Validar vistas (conexión destino)
    Plan->>Dst: Crear tablas y vistas en una transacción
    Dst-->>Plan: Error o éxito por vista (se deshace todo)
    Plan-->>Dev: Resultado por vista
    Dev->>Plan: Revisar avisos y ejecutar
    Plan->>Dst: DDL del plan
```

### Flujos alternativos

**Sin sqlglot:** con la estrategia `"auto"` las vistas se copian sin reescribir, con aviso de revisión; con
`"transpile"` el planificador falla al construirse y pide instalar el extra.

**Mantener el SQL original:** la estrategia `"passthrough"` copia siempre el SQL sin reescribir (comportamiento
hasta 0.19.0).

**Vistas de SQL Server con columnas en la cabecera** (`CREATE VIEW v (a, b) AS ...`): los nombres de la cabecera
pasan a ser alias de las columnas del `SELECT`.

**Límites y exclusiones:**

- No reescribe rutinas (procedimientos, funciones, triggers): siguen copiándose sin reescribir
- `CONNECT BY` solo se convierte en el subconjunto simple: `ORDER SIBLINGS BY` por algo que no es una columna de la
  tabla, joins en la consulta jerárquica, condiciones distintas de `PRIOR a = b` con `AND LEVEL <= n`
  (por ejemplo `AND activo = 1`), `ROWNUM` y jerarquías dentro de subconsultas se copian sin
  reescribir, con el motivo en el aviso
- Sin `ORDER BY`, la vista convertida no conserva el orden en profundidad de Oracle (las filas son las mismas)
- Se quedan sin reescribir, con el motivo en el aviso (10.7.0): la resta de fechas con hora de PostgreSQL (un intervalo),
  `TIMESTAMP` más o menos un número de Oracle, `ADD_MONTHS`, `MONTHS_BETWEEN`, `TRUNC(fecha)`, `TIMESTAMPDIFF`, las
  semanas, los trimestres con `EXTRACT`, `DATE_TRUNC` salvo al mes o al año, `DATENAME`, `DATEFROMPARTS`, `NEXT_DAY`,
  `STR_TO_DATE` hacia motores distintos de MySQL y MariaDB, `AGE`, `CONVERT` con estilo, `TRY_CAST`, `TRY_CONVERT`, los
  formatos de fecha con nombres de mes o día y los de números. Tampoco se reescribe, desde un origen que no sea MySQL ni
  MariaDB, una suma o resta sobre una columna cuyo tipo no se conoce (por ejemplo, de una tabla fuera del plan), porque
  podría ser una fecha
- Hacia y desde Oracle tampoco se reescribe una fecha o un número con decimales convertido a texto sin formato, también al
  concatenar: el resultado depende de la configuración de Oracle. Entre los demás motores no se reescribe si el número de
  decimales puede cambiar: divisiones, `FLOAT`, funciones cuyo número de decimales no se puede asegurar (`ABS`, `IFNULL`,
  `AVG`) y, con SQL Server, `ROUND` y el `FLOOR` de un `FLOAT` o de una columna calculada
- Hacia Oracle no se reescriben `RIGHT` ni las operaciones de bits, salvo `&`, y hacia MariaDB tampoco `LAG` ni `LEAD` con un valor por defecto.
  Desde MySQL y MariaDB, donde los bits no tienen signo, solo se reescribe `&` con un número escrito en la vista
- Hacia SQL Server no se reescribe una concatenación con un valor de tipo desconocido, como una función propia: con un número,
  `+` sumaría en vez de concatenar
- `CAST(x AS BIT)` de SQL Server solo se reescribe si `x` es 0, 1, una columna `BIT` o un `CASE`, `IIF` o `ISNULL` con esos
  valores; con cualquier otro número, el destino daría un resultado distinto. `CAST(x AS SMALLDATETIME)` no se reescribe
- No se reescribe un `LIKE` de SQL Server con un conjunto (`'[0-9]%'`), ni el que se forma con otras columnas si algún trozo tendría
  que cambiar. Si el patrón entero está en una columna, se copia sin avisar: revisa si contiene `\` o `[`
- Desde PostgreSQL no se reescribe una comparación con una matriz (`= ANY ('{1,2}'::int[])`, `LIKE ANY (…)`), salvo la que PostgreSQL
  guarda para `IN (1, 2)`
- Tampoco se reescriben: `>>` entre motores que tratan distinto los negativos; `id & 4 + 1` de SQL Server sin paréntesis, que allí es
  `(id & 4) + 1`; `~` sobre un `TINYINT`; `CAST(x AS UNSIGNED)`, `MATCH … AGAINST` y un texto usado como condición de MySQL; un
  `BIT` de MySQL de más de un bit usado como número hacia SQL Server y Oracle; y la desviación o la varianza de valores distintos hacia MySQL, MariaDB y Oracle
- No se reescriben `~activo` sobre un `BIT` ni la comparación de un `BIT` con un texto que no sea `'true'`, `'false'`, `'0'` o `'1'`.
  Hacia PostgreSQL, tampoco `&`, `|` y `^` con un `BIT`, ni `ISNULL(activo, 5)`, que en SQL Server da 1
- Donde un `BIT` se mezcla con números (un `CASE` o un `UNION`), la vista da un número, como en SQL Server. Las vistas suponen que un `BIT`
  se crea en PostgreSQL como `BOOLEAN`: si lo cambias con `type_overrides`, revisa las que lo usan
- Desde SQL Server y Oracle no se reescribe la vista si concatena o mide la columna de una subconsulta que mezcla un `CHAR(n)` con
  otros textos (`COALESCE(codigo, '-')`). En Oracle, un `CHAR(n)` con menos de `n` caracteres no es igual al mismo texto en un
  `VARCHAR2`, ni en `DECODE`; en los demás motores, sí: la vista puede dar más filas
- Un booleano de otro motor convertido a texto no se reescribe hacia ninguno
- Una CTE que lee la tabla de su mismo nombre no se reescribe hacia SQL Server ni Oracle, que la toman por recursiva. Hacia ningún
  motor, si la vista lee la tabla donde ya vale la CTE (`WITH e AS (…) SELECT … FROM s.e`). Hacia SQL Server tampoco se
  reescriben los demás casos de una CTE y una tabla, o dos CTE, con el mismo nombre. Una tabla de otro schema no cuenta: lo
  conserva
- `AT TIME ZONE` no se reescribe donde la hora cambiaría con la zona del servidor o de la sesión: con la fecha actual, entre SQL
  Server y otro motor; con una fecha sin zona, desde Oracle (salvo `FROM_TZ`), o si al resultado se le quita la zona o se le extrae
  una parte. Tampoco si se compara una fecha con zona con otra sin ella, ni, con PostgreSQL, si se convierte a fecha sin decir la
  zona. Con SQL Server solo se reescribe la zona `'UTC'`: las demás tienen otro nombre allí. MySQL y MariaDB no tienen `AT TIME ZONE`
- Estas funciones no se reescriben, con el motivo en el aviso (10.8.0): `ROUND` de un `FLOAT` o `DOUBLE` (cada motor redondea de una
  forma), salvo entre MySQL y MariaDB; `SUBSTR` e `INSTR` con la posición en una columna, que podría ser 0 o negativa, si los dos
  motores la tratan distinto; `INSTR` con una aparición que no es la primera o buscando desde el final; la longitud en bytes con
  SQL Server (`LENGTH` de MySQL, `DATALENGTH`); `GREATEST` y `LEAST` con más de dos valores que pueden ser `NULL`, desde
  PostgreSQL y SQL Server hacia los demás, y `AVG` de un valor de tipo desconocido con SQL Server
- Tampoco se reescribe si habría que escribir dos veces una función aleatoria, una subconsulta o una función propia
- `GREATEST` y `LEAST` necesitan SQL Server 2022. En SQL Server, un carácter fuera del plano básico, como un emoji, cuenta como dos
  en las longitudes. La longitud en bytes supone el mismo juego de caracteres en los dos motores
- MySQL y MariaDB, con su cotejamiento por defecto, no distinguen mayúsculas ni acentos: `GROUP BY`, `DISTINCT`, `LIKE`, `=` e
  `INSTR` pueden dar otras filas en un motor que sí los distingue. No se avisa
- Una CTE recursiva con `UNION` sin `ALL` no se reescribe hacia Oracle ni SQL Server, que no la admiten. Con `SEARCH` o
  `CYCLE`, hacia ningún motor
- Una vista que usa una función que no existe en el destino, como `LPAD` en SQL Server o `REGEXP_COUNT` en MySQL, no se
  reescribe, y el aviso da el nombre de la función. Se comprueban unas 240 funciones habituales, con las versiones MySQL 8.4,
  MariaDB 11.4, PostgreSQL 17, SQL Server 2022 y Oracle 23: en una versión anterior puede faltar alguna más
- Los filtros `IS NULL`, `COALESCE` y `DISTINCT` de Oracle sobre cadenas vacías solo se avisan; no se corrigen
- En MySQL, MariaDB y Oracle la validación es solo sintáctica: no detecta funciones o columnas inexistentes

## 4. Criterios de Aceptación

Derivados de los tests de la reescritura y validación de vistas.

| ID | Dado | Cuando | Entonces |
|---|---|---|---|
| AC-01 | Estrategia `"auto"` | Se resuelve con y sin sqlglot instalado | Con sqlglot se reescribe; sin él se copia el SQL sin reescribir |
| AC-02 | Estrategia `"transpile"` sin sqlglot, o una estrategia desconocida | Se resuelve o se crea el planificador | `ImportError` que indica el extra `util_bbdd[migrate]`, o `ValueError` sobre `view_strategy` |
| AC-03 | Una vista de MySQL que referencia `zzv.zzv_clientes` | Se reescribe a PostgreSQL | Pierde el prefijo del schema de origen, usa nombres entrecomillados del destino y lleva el aviso `INFO` «VIEW (reescrita)» |
| AC-04 | Una vista con origen o destino Oracle | Se reescribe | Lleva el aviso «VIEW (semántica Oracle)» |
| AC-05 | `WHERE activo = 1 AND ROWNUM <= 3` en Oracle | Se reescribe a MySQL | Termina en `LIMIT 3`, sin `ROWNUM` y conservando el resto del filtro |
| AC-06 | `ROWNUM` fuera de un límite de filas, `CONNECT BY` sin traducción fiable o SQL que no se puede analizar | Se reescribe | Se copia sin cambios con el aviso «VIEW (sin reescribir)» |
| AC-07 | Una vista válida y otra con error de sintaxis | Se validan en una transacción | Se informa cuál es válida y el error de la otra, y la base de datos queda sin tablas ni vistas nuevas |
| AC-08 | `ini + INTERVAL 2 HOUR` en MySQL | Se reescribe a Oracle | Suma dos horas, no dos días |
| AC-09 | `SELECT COUNT(*) ... WHERE ROWNUM <= 1` en Oracle | Se reescribe a cualquier destino | Se copia sin cambios con el aviso «VIEW (sin reescribir)» |
| AC-10 | `SELECT *` en SQL Server sobre una tabla con una columna `hierarchyid` | Se reescribe | La vista conserva todas las columnas |
| AC-11 | `AVG(ent)` en SQL Server, con `ent` entero | Se reescribe a cualquier destino | Da un entero, sin decimales |
| AC-12 | `WHERE flag = 1` en SQL Server, con `flag` de tipo `BIT` | Se reescribe a PostgreSQL | La vista se crea y compara con `TRUE` |
| AC-13 | `LPAD(txt, 5, '0')` en MySQL | Se reescribe a SQL Server | Se copia sin cambios con el aviso «VIEW (sin reescribir)» y el nombre de la función |

## 5. Glosario y Términos

| Término | Definición |
|---|---|
| Reescritura (transpilado) | Traducción del SQL de una vista del dialecto del motor origen al del destino |
| Estrategia de vistas | Opción `view_strategy` del planificador: `"auto"`, `"transpile"` o `"passthrough"` |
| Pass-through | Copia del SQL original sin modificarlo, con aviso de revisión manual |
| DDL transaccional | Motores (PostgreSQL, SQL Server) en los que `CREATE TABLE`/`CREATE VIEW` se pueden deshacer con `ROLLBACK` |
| CTE recursiva | `WITH RECURSIVE` (`WITH` en SQL Server): una consulta ancla más otra que se une a la propia CTE, equivalente estándar de `CONNECT BY` |
| Top-N | Consulta que devuelve las N primeras filas según un orden (`LIMIT`, `TOP`, `FETCH FIRST`, `ROWNUM`) |
