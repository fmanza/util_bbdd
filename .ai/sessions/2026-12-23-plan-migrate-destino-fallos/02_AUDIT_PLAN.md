# Aplicar migraciones: destino, fallos y borrado — AUDIT_PLAN

Plan auditado: [01_PLAN.md](01_PLAN.md).

## 1. Contraste con el código y con los motores

Cada motor se probó en un contenedor propio, ya retirado.

| Afirmación o idea inicial | Resultado |
|---|---|
| El fallo es de tipos distintos | **No comprobado**: MariaDB da el mismo mensaje. Lo más probable es que falte la tabla. `SHOW WARNINGS` lo distingue |
| `SHOW WARNINGS` se puede leer con el driver de la librería | **Confirmado** antes del `rollback`. Después, `PENDIENTE DE VERIFICAR`; no hace falta |
| MySQL tiene el mismo problema | **Solo a medias**: MySQL 8.4 ya dice `Failed to open the referenced table`. El modo seco tampoco avisa |
| Poner el esquema de origen en el comentario del SQL | **Descartado**: el comentario cuenta para la huella y los planes guardados dejarían de valer. Va en el aviso |
| Borrar con la comprobación de claves desactivada | **Descartado, peligroso**: en MariaDB borró una tabla a la que apuntaba otra base |
| Basta un `DROP TABLE a, b` | **Falso** con ciclos en MariaDB. Hay que quitar antes las claves. Probado en MariaDB, MySQL y SQL Server |
| El motor impide borrar una tabla referenciada desde fuera | **Confirmado** en MariaDB, PostgreSQL, SQL Server y Oracle |
| Mostrar solo las bases donde se puede crear | **Corregido**: MariaDB enseña bases con solo lectura, y en PostgreSQL no se sabe sin conectarse a ellas. Se avisa, no se oculta |
| SQL Server indica acceso y permiso por base | **Confirmado** con `HAS_DBACCESS` y `HAS_PERMS_BY_NAME` |
| Oracle permite crear en otro esquema | **Confirmado**, pero exige permisos `ANY`. Sin ellos, `ORA-01031` |
| Continuar ya funciona en la librería | **Confirmado** en MariaDB y MySQL. Pero la web cuenta como aplicadas todas las enviadas si se cancela (`backend/app/integrations/util_bbdd/migrate.py:424`): hay que corregirlo |
| Se puede saber qué tabla crea cada sentencia con lo que hay | **Falso en parte**: la expresión actual no reconoce los acentos graves de MariaDB y MySQL (`migrate/views/validation.py:108`) |

### Crear la base de datos

| Afirmación o idea inicial | Resultado |
|---|---|
| El charset de la base decide el de las tablas migradas | **Hoy, falso** en MariaDB y MySQL: cada tabla lleva el del plan. Cierto en PostgreSQL y SQL Server. Con § 2.3 del plan será cierto en todos |
| Todos los motores tienen charset y collation | **Falso**: SQL Server solo collation; PostgreSQL, codificación y configuración regional |
| Valen las listas que ya tiene la librería | **Falso**: `migrate/charset.py:34` es una lista corta y fija. Se leen del servidor |
| Las collations de MariaDB dicen su charset | **Falso en parte**: en la 11.4, 184 de 550 no. El nombre completo sale de `COLLATION_CHARACTER_SET_APPLICABILITY`, que MySQL no tiene igual |
| El permiso se sabe antes de crear | **Solo en parte**: sí en PostgreSQL y SQL Server. En MariaDB y MySQL puede valer solo para nombres con un prefijo; probado con `app_%` |
| Quien crea la base puede migrar en ella | **Falso** en MariaDB y MySQL: con solo `CREATE` se crean la base y la tabla, pero fallan los índices, las claves y el borrado. En PostgreSQL y SQL Server, quien la crea es su dueño |
| Se puede crear al aplicar, dentro del mismo paso | **Descartado**: el modo seco no tendría dónde probar. Además, PostgreSQL y SQL Server no admiten crearla dentro de una transacción |
| Cualquier configuración regional vale en PostgreSQL | **Falso**: `es_ES.utf8` no existe en la imagen oficial. Solo se ofrecen las instaladas |

### Charset y collation de las tablas

| Afirmación o idea inicial | Resultado |
|---|---|
| Algún motor los pide obligatorios | **Falso** en los cinco. Probado creando tablas sin indicarlos: todas toman lo de la base |
| La librería permite no indicarlos | **Falso** con destino MariaDB y MySQL: con `None` da un error interno. En SQL Server ya funciona |
| Hoy se puede elegir solo el charset | **Falso**: `latin1` sin collation da «no es compatible». Igual al elegir solo una collation `latin1` |
| Con solo el charset, la collation es la de la base | **Falso**: es la que el servidor tiene por defecto para ese charset. En una base `utf8mb4_spanish_ci`, la tabla quedó con otra |
| Se puede elegir charset por tabla en todos | **Falso**: solo en MariaDB y MySQL. PostgreSQL y Oracle lo rechazan como error de sintaxis; en SQL Server va dentro de la collation |
| Oracle admite collation por tabla | **Solo** con `MAX_STRING_SIZE=EXTENDED`; si no, `ORA-43929`. Con `EXTENDED`, `PENDIENTE DE VERIFICAR` |
| Una base que no es Unicode pierde caracteres sin avisar | **Falso** con la configuración por defecto de MariaDB 11.4 y MySQL 8.4: rechaza la fila con el error 1366 |
| Una clave puede unir textos con collation distinta | **Falso** en MariaDB (`errno 150`), MySQL (3780) y SQL Server (1757). En PostgreSQL sí se puede |
| El límite de una clave de texto no depende del charset | **Falso**: `VARCHAR(1000)` como clave vale en `latin1` y falla en `utf8mb4` (error 1071). Hoy el modo seco no lo mira |
| Al generar el plan se sabe el charset de la base | **Falso**: aún no hay conexión de destino. Los tamaños se calculan con 4 bytes por carácter, el peor caso |
| Las columnas `NVARCHAR2` de Oracle pueden seguir llevando `utf8mb4` | **Corregido**: tomarían la collation del servidor y quedarían distintas de las demás. Con «los de la base» no lo llevan, y el modo seco avisa si la base no es Unicode |

## 2. Riesgos

| Tipo | Riesgo | Mitigación |
|---|---|---|
| **Seguridad** | Borrar algo que no es de la ejecución | Las seis reglas de § 2.5 del plan. El `CREATE TABLE` falla si ya existe, así que una tabla creada es nuestra. `/security-review` antes de publicar |
| **Seguridad** | Alguien mete datos entre la comprobación y el borrado | Se comprueba justo antes de cada tabla. Queda una ventana mínima en MariaDB, MySQL y Oracle; la pantalla lo dice |
| **Seguridad** | Elegir base amplía dónde se puede escribir con una conexión compartida | Mismo permiso y mismo control que hoy; la auditoría guarda la base. Decisión M-3 |
| **Seguridad** | El nombre de la base llega de la pantalla | Al elegirla va como parámetro de conexión. Al crearla sí entra en el SQL: patrón de nombres y comillas del motor. Charset y collation, solo valores de la lista del servidor |
| **Seguridad** | Crear bases en un servidor compartido | Exige `ddl.apply`, propietario, conexión que no sea de solo lectura y permiso del servidor. Queda en la auditoría. Decisión M-10 |
| **Seguridad** | Los mensajes de `SHOW WARNINGS` podrían llevar valores | Pasan por el mismo recorte que los errores de hoy |
| Funcional | Una vista con el mismo nombre creada entre el modo seco y la aplicación se sustituiría | Ya se vuelve a comprobar al aplicar. Riesgo previo, no nuevo |
| Funcional | Continuar genera muchos fallos en cadena | Se marcan como consecuencia del primero |
| Funcional | Un corte por tiempo deja la ejecución sin informe | Las aplicadas se sacan de `migracion.jsonl`. La que estaba en curso se avisa y no se borra |
| Funcional | La base se crea, pero faltan permisos para índices o claves (MariaDB y MySQL) | El modo seco compara los permisos que se puedan leer y avisa. Si aun así falla, **Deshacer** puede no poder borrar: se dice |
| Funcional | El mismo plan da tablas distintas según la base | Es lo pedido. El modo seco dice cuáles quedan, y vale solo para esa base |
| Funcional | Con 4 bytes por carácter, alguna columna pasa a `TEXT` sin necesidad en una base `latin1` | Se avisa como hoy. Si se elige el charset, se calcula con el suyo |
| Funcional | Quien contaba con `utf8mb4` al dejarlo vacío obtiene otra cosa | Aviso en el modo seco, CHANGELOG y ayuda |
| Funcional | Se corta la espera mientras se crea | Se vuelve a leer la lista y se dice si la base llegó a crearse |
| Funcional | Aplicar sin las claves deja la base sin esa regla | Lo elige el usuario y queda en `pendientes.sql` |
| Técnico | `CanonicalFK` gana un campo: cambian los dorados del plan | Campo opcional, prueba con un plan de la 9.9.1 |
| Rendimiento | Una lectura más del catálogo en el modo seco | Solo si hay claves externas. Se mide en F1 y te la enseño |
| Coordinación | Listados (V4) cambia la misma pantalla del informe, y Excel (X2) usa el mismo resultado | Este tema va antes que esos dos |

## 3. Simplificaciones aplicadas

- Un solo selector con tres opciones, en lugar de dos casillas que se contradicen (continuar y deshacer a la vez).
- La base se elige cambiando un parámetro de la conexión: `execute` no necesita saberlo.
- Un mismo borrado para todos los motores.
- Oracle queda fuera del selector y de la creación.
- Charset y collation se quedan en el formulario del plan: no se añade otra pantalla al aplicar.
- Crear la base es un paso aparte: el modo seco y la aplicación no cambian por ello.

## 4. Decisiones

| ID | Decisión | Recomendación |
|---|---|---|
| M-1 | ¿Cuándo entra? | **Después de la lectura consistente y antes de listados**: util_bbdd 9.11.0 y web 3.15.0. Listados pasa a la web 3.16.0, y Excel a la 9.12.0 y la web 3.17.0 |
| M-2 | ¿En qué motores se elige base? | **MariaDB, MySQL, PostgreSQL y SQL Server**. En Oracle no: exige permisos `ANY`, y basta una conexión con el otro usuario |
| M-3 | ¿Se puede elegir cualquier base que vea la conexión? | **Sí**, como ya pasa con el esquema en el volcado y la carga. Alternativa: que quien crea la conexión pueda fijarla |
| M-4 | Claves a tablas que no existen | **Avisar en el modo seco y ofrecer no crearlas**, con la opción ya marcada. Alternativa: impedir aplicar hasta que existan |
| M-5 | ¿Qué se hace por defecto si falla? | ~~Parar, como hoy~~. **Respuesta del usuario (2026-12-23): Deshacer** es la opción marcada en la web. La librería no cambia (`stop_on_error=True`) |
| M-6 | ¿Se borran tablas con filas? | **No, nunca** |
| M-7 | ¿Crear la clave hacia una tabla de otra base del mismo servidor? | **No ahora**. Funciona en MariaDB, pero obliga a decir en qué base está cada esquema |
| M-8 | ¿Cuándo se crea la base? | **Antes del modo seco**, con su botón. Alternativa: al aplicar, pero entonces el modo seco no puede probar nada en ella |
| M-9 | ¿**Deshacer** borra también la base creada? | **No, nunca**: queda vacía. Borrar una base entera por error no tiene vuelta atrás |
| M-10 | ¿Quién puede crear bases? | **Los mismos que aplican** (`ddl.apply` y propietario). Alternativa: un permiso nuevo en los roles |
| M-11 | ¿Cambia también el valor por defecto de la librería? | **No**: la web pide «los de la base» y la librería lo admite. Cambiarlo rompería a quien la usa directamente y exigiría una versión mayor. **Respuesta del usuario (2026-12-23): los de la base, salvo que se indique otra cosa**. Sin implementar: pendiente de confirmar que implica una versión mayor |
| M-12 | ¿Charset y collation para todas las tablas o tabla a tabla? | **Para todas**. Con valores distintos, las claves entre textos fallan |
| M-13 | ¿Collation con destino Oracle? | **No ahora**: no hay charset por tabla, y la collation exige `EXTENDED` |

## 5. Veredicto: GO_CONDICIONAL

Respuestas del usuario (2026-12-23): M-2, M-4, M-6, M-7, M-9 y M-13, como se recomienda; M-5 y M-11, cambiadas (ver la tabla).

Condiciones: tu respuesta a M-1, M-3, M-8, M-10 y M-12, y la `/security-review` del borrado y de la creación sin hallazgos altos antes de publicar la 9.11.0.
