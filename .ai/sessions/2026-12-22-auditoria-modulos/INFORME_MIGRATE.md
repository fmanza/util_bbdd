# Informe de auditoría: módulo `migrate`

- **Fecha**: 2026-12-22
- **Versiones**: util_bbdd 9.4.0 (`c60a3899`), util_bbdd_web 3.8.1 (`d64695a`)
- **Alcance**: `src/util_bbdd/migrate/` (87 ficheros, 16 133 líneas) y su uso en la web. Solo lectura: no se ha cambiado código.

**Cómo leer el estado de cada hallazgo**

- **Ejecutado**: reproducido en contenedores desechables (PostgreSQL 17, MariaDB 11.4, MySQL 8.4, SQL Server 2022, Oracle Free 23).
- **Lectura**: deducido del código, sin reproducir.

## 1. Conclusión

El motor de tipos nuevo (9.3.0) funciona bien: en siete pares de motores, todo el DDL de prueba se aplicó. El problema está en **lo que no son tipos**: índices, valores por defecto, restricciones y columnas generadas se pierden o cambian **sin aviso en el plan**. La web solo bloquea los avisos `ERROR`, así que el usuario no se entera.

En rendimiento hay una mejora clara y medida: **16,4 s → 3,0 s** con el mismo resultado.

## 2. Últimos cambios

- **9.1.0**: tipo por columna, versión del destino, `NUMBER` exacto, `rowversion`, semántica de longitud de Oracle.
- **9.2.1**: tipos de Oracle con parámetros en medio (`a89b596c`).
- **9.3.0**: motor de tipos nuevo (R-1 a R-4) y tablas cuya fila no cabe en MariaDB/MySQL (`0fd3fd84`).
- **9.4.0**: retirada del motor anterior (`3d759bce`). Después, limpieza menor (`b2cf4fe2`, `452ae864`, `b751a858`).
- No se han encontrado regresiones de estos cambios. Los hallazgos están en índices, DEFAULT y vistas, que no forman parte del motor nuevo; la excepción es M-12.

## 3. Hallazgos

| ID | Severidad | Estado | Hallazgo |
|---|---|---|---|
| M-3 | Alta | Ejecutado | Un índice único parcial se convierte en único completo |
| M-6 | Alta | Ejecutado | CHECK, columnas generadas y otros elementos se pierden sin aviso |
| M-4 | Alta | Ejecutado | Un DEFAULT con expresión se convierte en un texto literal |
| M-5 | Alta | Ejecutado | `text` de PostgreSQL en claves o índices: el DDL falla al aplicarse |
| M-12 | Alta | Ejecutado (plan) | `NUMBER(p,-s)` de Oracle va a un entero demasiado pequeño |
| M-1 | Alta (rendimiento) | Ejecutado | El esquema se reprocesa dos veces por cada vista |
| M-8 | Media | Ejecutado | MySQL: `DEFAULT ''` y `DEFAULT 'NULL'` se pierden |
| M-13 | Media | Ejecutado | SQL Server: DEFAULT sin `N'…'`, los caracteres no latinos se pierden |
| M-7 | Media | Ejecutado | `GETUTCDATE()` pasa a hora local |
| M-10 | Media | Ejecutado | `TIME` de MySQL va a `TIME(0)` sin avisar de los valores que no caben |
| M-2 | Media (rendimiento) | Ejecutado | La ordenación de vistas crece con el cuadrado de su número |
| M-11 | Media | Lectura | Los fallos aparecen al aplicar, no al planificar |

### M-3. Índices parciales que se vuelven más estrictos

`CREATE UNIQUE INDEX … WHERE activo` pasa a un `UNIQUE` sobre toda la tabla. Repetido con SQL Server → PostgreSQL y → MariaDB (`ux_f` con `WHERE e>5`): sale `CREATE UNIQUE INDEX "ux_f" ON "r" ("n")` y ningún aviso.

- **Impacto**: la carga posterior rechaza filas que en el origen son válidas.
- **Propuesta**: PostgreSQL y SQL Server admiten predicado, así que se puede traducir entre ellos. En MySQL y MariaDB, no crear el índice y avisar. `IndexMeta.predicate` ya existe.

### M-6. Elementos que desaparecen del plan

Ninguno de estos genera aviso:

| Elemento | Qué queda en el destino |
|---|---|
| `CHECK` | Nada |
| Columna generada o calculada | Una columna normal, sin fórmula |
| `IDENTITY(100,5)` | Autoincremento desde 1, de 1 en 1 |
| `ON UPDATE CURRENT_TIMESTAMP` | Solo el DEFAULT |
| Intercalación de columna | La del destino |
| Índice `FULLTEXT` o `GIN` | Un índice normal sobre el texto |
| Prefijo de índice `t(10)` | La columna entera |
| `INCLUDE` y `DESC` | Un índice sin ellos |

La única mención encontrada es «No soporta columnas computadas» en `docs/functional/migrate_sqlserver_source.md:60`; el plan no lo dice. La tabla de códigos de `ddl_migration_guide.md` no tiene ninguno para estos casos.

**Propuesta en dos pasos**: primero, un aviso `WARNING` por elemento perdido (sin cambiar el DDL). Después, traducir lo que el destino admite: `CHECK` sencillos, columnas generadas e inicio e incremento de IDENTITY.

### M-4, M-7, M-8 y M-13. Valores por defecto

- **M-4**: `emitters/_default_fallback.py` solo avisa si el valor tiene forma de llamada, `nombre(...)`. Una expresión como `a + 1` o una función anidada se escribe entre comillas como texto, sin aviso. Los UUID avisan, aunque tienen función equivalente en los cuatro destinos.
- **M-7**: `GETUTCDATE()` se convierte en `CURRENT_TIMESTAMP` sin aviso. Las filas nuevas guardan la hora de la sesión, no UTC.
- **M-8**: `VARCHAR(9) NOT NULL DEFAULT ''` y `DEFAULT 'NULL'` llegan sin DEFAULT. El origen está en `metadata/mariadb/catalog.py`, así que afecta a todo lo que lea esos metadatos.
- **M-13**: `emitters/sqlserver.py` (397-404) escribe `'…'` sin el prefijo `N`. El valor `'Ωμ 漢字'` quedó como `'Oµ ??'`; `'año €'` se conservó.

### M-5 y M-12. Tipos

- **M-5**: `text` de PostgreSQL pasa a un tipo largo que el destino no admite en claves, índices o DEFAULT: errores 1170 y 1101 en MySQL, 1919 en SQL Server. Propuesta: avisar al planificar y ofrecer `VARCHAR(n)` con `column_overrides`.
- **M-12**: la escala negativa no se suma a la precisión.

| Origen (Oracle) | Destino | Valor que Oracle guarda y no cabe |
|---|---|---|
| `NUMBER(4,-2)` | SMALLINT | 999900 |
| `NUMBER(9,-2)` | INTEGER | 99999999900 |
| `NUMBER(18,-3)` | BIGINT | 1e21 |

Ocurre hacia PostgreSQL, MariaDB y SQL Server. Los tipos y los valores se comprobaron; la carga de esas filas no se ejecutó. Propuesta: usar `p + |s|` como precisión.

### M-10. `TIME` de MySQL

MySQL admite de `-838:59:59` a `838:59:59`; los destinos, un día. El plan no avisa y el volcado falla después (D-18 en el informe de `dump`).

### Descartado

`rowversion` se había anotado como pérdida sin aviso. Al repetir la prueba, el plan **sí** emite un aviso `INFO`, como dice la documentación.

## 4. Rendimiento

Medido con PostgreSQL local, 800 tablas y 400 vistas.

| ID | Prueba | Tiempo |
|---|---|---|
| M-1 | Plan actual | 16,4 s |
| M-1 | Esquema de sqlglot construido una sola vez | 3,0 s, con DDL idéntico (misma huella) |
| M-1 | Plan actual con filtro de 1 tabla y 1 vista | 16,5 s |
| M-2 | Ordenar las vistas, en cada emisión | ~2 s |

- **M-1, causa**: `_resolve_types` (`views/transpiler.py:324`) pasa el esquema como `dict` y sqlglot lo normaliza en cada llamada. sqlglot admite un esquema ya construido.
- **M-1, filtro**: `_build_plan` (`planner.py`) reescribe todas las vistas y **después** aplica el filtro. El comentario del código lo justifica por los nombres y tipos de todo el schema, pero para eso basta con conservar los nombres: se pueden reescribir solo las vistas elegidas.
- **M-2**: `_detect_view_deps` y `_topological_sort_views` (`emitters/mariadb.py`, 366-420) comparan cada vista con todas las demás. La web emite el DDL varias veces por ejecución. Propuesta: guardar el resultado en el plan.

## 5. Seguridad y web

- **Bien resuelto**: identificadores escapados, plan verificado por SHA-256, `execute()` se niega a empezar con avisos `ERROR`; en la web, permiso `ddl.apply` más rol propietario, modo seco reciente (60 minutos) y confirmación escribiendo el alias.
- **M-11 (lectura)**: el modo seco de la web solo valida contra el motor si el plan tiene vistas. Los errores de M-5 no aparecen hasta aplicar.
- **W-1 (media, lectura)**: la protección contra dos escrituras a la vez busca por proyecto y alias (`domain/runs/targets.py:44`). La misma base con otro alias no queda cubierta, y `migracion.md:95` promete «el mismo destino».

## 6. Deuda técnica

- Nueve funciones superan la complejidad 10 (`transformers/_fk_types.py:40`, con 17) y una supera el límite de sentencias.
- `views/_rewrites.py` tiene 1 212 líneas.
- Cada emisor formatea los DEFAULT por su cuenta a partir de un dialecto «canónico» distinto, como explica el docstring de `_default_fallback.py`. Es la causa de M-4, M-7 y M-13: un paso común, como el que ya existe para los tipos, los resolvería juntos.
- 13 `except Exception`.

## 7. Orden de trabajo propuesto

| Orden | Qué | Por qué |
|---|---|---|
| 1 | Avisos para M-3, M-4, M-6 y M-10 | No cambian el DDL y eliminan la pérdida silenciosa |
| 2 | M-1 | Cambio pequeño, 5 veces más rápido |
| 3 | M-3, M-12, M-8, M-13 | DDL incorrecto con arreglo acotado |
| 4 | M-5 y validación en el modo seco (M-11) | Errores antes de aplicar |
| 5 | Traducción común de DEFAULT (M-4, M-7) | Quita la causa |
| 6 | M-2 y traducción de CHECK y columnas generadas | Mejora de alcance |

## 8. Pendiente de verificar

- `emitters/oracle.py`, `views/_rewrites.py`, `ir/_serialization.py`, `type_choices.py` y `charset.py` no se han leído enteros.
- Oracle se usó como origen para M-12; no como destino de una migración aplicada.
- La mejora de M-1 se midió sustituyendo la función en memoria, no con un cambio en el repositorio.
- No se ha ejecutado la suite de pruebas del proyecto.
