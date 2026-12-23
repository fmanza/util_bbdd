# Aplicar migraciones: destino, fallos y borrado — PLAN (util_bbdd 9.11.0, web 3.15.0)

Auditoría y decisiones: [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md).

Rutas: `migrate/`, `metadata/` y `connection/` son de `util_bbdd/src/util_bbdd/`. Las que empiezan por `backend/` o `frontend/` son de `util_bbdd_web/`.

## 1. Qué pasó en la ejecución

| Dato | Valor |
|---|---|
| Plan | Oracle → MariaDB, 36 tablas, 69 sentencias ejecutables |
| Aplicadas | 67: las 36 tablas, 19 índices y 12 claves foráneas |
| Falló | La 68, `SURVEY_APLIC_CORE_AP_FK` hacia `CORE_APLICACION` |
| Sin enviar | La 69, `SURVEY_PUBLI_CORE_AP_FK`, hacia la misma tabla |
| Modo seco previo | Correcto, con «comprobación parcial» |

**Causa**: en Oracle, `CORE_APLICACION` es de otro esquema. El plan no la crea, pero sí emite las dos claves que apuntan a ella, y sin decir de qué esquema es. MariaDB la busca en la base de destino. Las tablas propias están completas: solo faltan esas dos claves.

**Límite de la comprobación**: no me he conectado a tu base. MariaDB da el mismo `errno 150` si la tabla no existe y si existe con otro tipo de columna. Lo he reproducido en los dos casos. Que en la tuya sea lo primero es lo más probable, no un hecho comprobado.

### Defectos que explican el mal rato

| ID | Defecto | Dónde |
|---|---|---|
| H-1 | El modo seco no mira si existen las tablas a las que apuntan las claves externas. En PostgreSQL y SQL Server salta al crear en la transacción; en MariaDB, MySQL y Oracle, no | `migrate/views/validation.py:253` |
| H-2 | El plan no guarda el esquema de la tabla referenciada, aunque el catálogo lo da | `migrate/extractors/_snapshot.py:155` y `metadata/model.py:178` |
| H-3 | MariaDB guarda la causa exacta en `SHOW WARNINGS` («Referenced table … not found») y no se lee | `migrate/ir/models.py:920` |
| H-4 | La pantalla enseña como sentencia fallida el comentario, no el `ALTER TABLE` | `backend/app/integrations/util_bbdd/migrate.py:438` |
| H-5 | La librería ya sabe continuar tras un fallo, pero la web no lo ofrece | `migrate/ir/models.py:598` |
| H-6 | Dos escrituras simultáneas en la misma base se detectan por la base de la conexión, no por la elegida al lanzar | `backend/app/domain/runs/targets.py:47` |
| H-7 | Con destino MariaDB o MySQL, dejar vacíos charset y collation no usa los de la base: fija `utf8mb4` y una collation concreta | `migrate/planner.py:292` y `migrate/emitters/mariadb.py:255` |
| H-8 | Elegir solo el charset o solo la collation falla si no es de `utf8mb4`: la librería completa el otro con su valor fijo | `migrate/charset.py:207` |

## 2. Qué se va a poder hacer

### 2.1 Elegir la base de datos de destino

En **Aplicar en una base de datos destino**, tras elegir la conexión, aparece **Base de datos**. Sale marcada la de la conexión.

| Motor | Lista |
|---|---|
| MariaDB y MySQL | Bases que ve el usuario |
| PostgreSQL y SQL Server | Bases del servidor a las que puede conectarse |
| Oracle | No se elige: el destino es el usuario de la conexión (decisión M-2) |

- Las bases del sistema no salen.
- Ver una base no implica poder crear en ella. Si se sabe que falta el permiso, se indica; si no se puede saber, no se oculta.
- Si la lista no se puede leer, se escribe a mano, como ya hace la carga masiva.
- El modo seco vale solo para la base en la que se hizo.
- Para confirmar se escribe `alias` si es la base de la conexión y `alias/base` si es otra.

### 2.2 Crear la base de datos

Junto al desplegable, el botón **Crear base de datos…**. Pide nombre y las opciones del motor, crea la base vacía y la deja elegida. Después se hace el modo seco sobre ella.

| Motor | Opciones | De dónde salen las listas |
|---|---|---|
| MariaDB y MySQL | Charset y collation | Del servidor. La collation se filtra por el charset elegido |
| SQL Server | Collation. No hay charset aparte: va dentro (las `_UTF8` guardan UTF-8) | Del servidor, con buscador: son más de 5.000 |
| PostgreSQL | Codificación (charset) y configuración regional (collation) | Las que tiene instaladas el servidor |
| Oracle | No se ofrece | Allí equivale a crear un usuario |

**Valores propuestos**: los que el plan fije para las tablas (§ 2.3). Si no fija ninguno, `utf8mb4` en MariaDB y MySQL, `UTF8` en PostgreSQL y la collation del servidor en todos.

Las tablas migradas usan los de la base, salvo que el plan fije otros. Si no coinciden, la pantalla lo avisa.

**Quién puede**: los mismos que aplican (`ddl.apply`, propietario y conexión que no sea de solo lectura), y además el usuario de la conexión debe poder crear bases en el servidor.

| Permiso en el servidor | Pantalla |
|---|---|
| Lo tiene | Botón activo |
| Seguro que no | Botón desactivado, con el motivo |
| No se puede saber, o solo para ciertos nombres | Botón activo. Decide el servidor y se muestra su respuesta |

Si la base ya existe, no se toca: se dice y se puede elegir. Crear queda en la auditoría con nombre, charset y collation.

### 2.3 Charset y collation de las tablas

Son opcionales. **Vacío significa «los de la base de datos»**: la sentencia no los lleva y los pone el motor al crear la tabla.

**Ningún motor los exige.** Lo que hoy los hace obligatorios es nuestra librería, y solo con destino MariaDB y MySQL.

| Motor | Charset por tabla | Collation por tabla | Si no se indica | En la pantalla |
|---|---|---|---|---|
| MariaDB y MySQL | Sí | Sí | Los de la base | Los dos, opcionales. **Cambia**: hoy vacío es `utf8mb4` |
| SQL Server | No existe | Por columna | La de la base | Collation opcional, como hoy |
| PostgreSQL | No existe: es de toda la base | Por columna | La de la base | Collation opcional. **Nuevo** |
| Oracle | No existe: es de toda la base | Solo con `MAX_STRING_SIZE=EXTENDED` | La de la base | No se ofrece (decisión M-13) |

- Se eligen **al generar el plan**, donde ya están hoy, porque forman parte del SQL que se revisa. Para cambiarlos se genera otro plan.
- Valen para todas las tablas del plan (decisión M-12).
- Se puede indicar solo uno. Solo el charset: la collation es la que el servidor tenga por defecto para él, no la de la base. Solo la collation: el charset sale de ella.
- La lista ofrece los valores habituales y deja escribir otro. El modo seco comprueba que existan en el servidor.
- El modo seco dice qué van a llevar las tablas y de dónde sale: por ejemplo, «`latin1` / `latin1_spanish_ci`, de la base de datos».

El modo seco avisa además en tres casos:

1. **La base no es Unicode** y las tablas toman lo suyo: los caracteres que no existan en ese charset se rechazarán al cargar los datos.
2. **Una clave externa une textos con charset o collation distintos**: MariaDB, MySQL y SQL Server no la crean.
3. **Una clave o un índice de texto pasa del límite de InnoDB** con ese charset (3.072 bytes).

Si alguien cambia el charset o la collation de la base entre el modo seco y la aplicación, hay que repetir el modo seco.

### 2.4 Parar, continuar o deshacer

Al aplicar se elige **Si falla una sentencia**:

| Opción | Qué hace |
|---|---|
| **Parar** (por defecto, como hoy) | Se detiene. Lo anterior queda |
| **Continuar** | Sigue con las demás y al final lista todos los fallos |
| **Deshacer** | Sigue con las demás, como **Continuar**, lista todos los fallos y al final borra lo que creó esa ejecución |

Con **Deshacer**, el informe se completa antes de borrar y añade lo borrado y lo conservado, con su motivo. Si no falla nada, no se borra nada. Si se cancela a mitad, tampoco: queda el botón.

Con **Continuar** y **Deshacer**, la ejecución termina como fallida si hubo algún fallo, con «N de M». Los fallos que vienen de otro (el índice de una tabla que no se creó) se marcan como consecuencia.

### 2.5 Borrar lo creado después

Una aplicación fallida o cancelada tendrá el botón **Borrar lo creado**. Antes de borrar enseña la lista y pide confirmación. Es una ejecución nueva, `migrate_undo`, con su auditoría.

Reglas, iguales en automático y a mano:

1. Solo se borra lo que creó esa ejecución: tablas, vistas y, en Oracle, secuencias.
2. Una tabla **con filas** no se borra.
3. Una tabla cuyas columnas ya no son las del plan no se borra: alguien la cambió o la recreó.
4. Una tabla a la que apunta otra que no es del plan no se borra: el motor lo impide y se respeta.
5. Lo que no se borra se lista con su motivo.
6. La base de datos no se borra nunca, aunque se creara desde aquí y quede vacía.

Orden: vistas, claves añadidas aparte, tablas en orden inverso y secuencias. **Nunca** `CASCADE` ni desactivar la comprobación de claves.

Cancelar no borra nada por su cuenta: deja el botón.

### 2.6 Claves hacia tablas que no están

- El modo seco comprueba, en todos los motores, que existan la tabla y las columnas referenciadas. En MariaDB y MySQL también compara el tipo, el charset y la collation; en SQL Server, la collation.
- Si falta alguna, lo dice con nombre y esquema de origen, y ofrece **No crear estas claves**.
- Las claves que no se crean salen en `pendientes.sql`, para lanzarlo cuando existan las tablas.

En tu caso, el modo seco habría avisado de dos claves y la aplicación habría terminado bien con 67 sentencias y dos pendientes.

## 3. Reparto

| Librería | Web |
|---|---|
| Listar las bases de destino | Desplegable y API |
| Decir si se puede crear, dar las opciones del servidor y crear la base | Ventana, permisos y auditoría |
| Omitir charset y collation, y decir cuáles resultan en el destino | Campos del plan y aviso en el modo seco |
| Comprobar las referencias externas | Mostrar el resultado |
| Omitir claves sin tabla y dar su SQL | Opción y descarga |
| Causa real del error y fallos derivados | Tabla de fallos |
| Qué creó la ejecución y cómo borrarlo | Opción, botón, permisos, confirmación y auditoría |

## 4. Historias

### Librería (nombres propuestos, no existen aún)

| ID | Historia | Contenido |
|---|---|---|
| L1 | Bases de destino | `SyncDatabaseManager.get_databases()`: nombre, si es la actual, si es del sistema y si se puede crear (`True`, `False` o `None`). SQL solo en `metadata/` (ADR-003) |
| L2 | Referencia con esquema | `CanonicalFK.ref_schema`, opcional. Se usa en el aviso, **no** en el SQL emitido |
| L3 | Referencias que faltan | `TargetCheck.missing_references`, con motivo `table`, `column`, `type` o `collation`. Solo consulta si el plan tiene claves externas |
| L4 | Omitir y continuar | `execute(skip_missing_references=...)`, `ExecutionResult.skipped`, `ExecutionResult.applied_positions` y `StatementFailure.caused_by` |
| L5 | Causa real | `StatementFailure.detail` con `SHOW WARNINGS` en MariaDB y MySQL, leído antes del `rollback` |
| L6 | Deshacer | `MigrationPlan.undo(destino, posiciones, dry_run=...)`: devuelve lo borrado y lo conservado con su motivo. Primero calcula qué se conserva, con todo lo que eso referencia (en cadena), y solo quita claves de las tablas que va a borrar: una conservada queda intacta. Admite posiciones con huecos. `dry_run` da el mismo resultado |
| L7 | Cancelación con resultado | La cancelación informa de las posiciones aplicadas |
| L8 | Crear la base | Función pública en `migrate`: opciones del servidor, permiso (`True`, `False` o `None`) y creación con charset y collation. Las lecturas, en `metadata/` (ADR-003) |
| L9 | Charset y collation opcionales | `MigrationPlanner` acepta `None` en los dos (hoy da error) y uno sin el otro. Collation por columna también con destino PostgreSQL, como opción que se omite al guardar si no se usa: los planes de la 9.10 se leen, y la 9.10 lee los que no la usan. Admite los nombres nuevos de MariaDB (`utf8mb3`, `uca1400`) |
| L10 | Charset real en el modo seco | `TargetCheck` con el charset y la collation que tendrán las tablas, si existen en el servidor, y las claves demasiado largas |
| L11 | Documentación | Guía de migración, códigos de error, API y CHANGELOG |

### Web

| ID | Historia | Contenido |
|---|---|---|
| W1 | Base de destino | `target_database` en modo seco y aplicación; ruta para listar bases; desplegable |
| W2 | Una escritura por base | La huella usa la base elegida, también en el volcado y la carga en MariaDB y MySQL (H-6) |
| W3 | Si falla una sentencia | `on_error`: `stop`, `continue` o `undo`. `undo` ejecuta con `stop_on_error=False` y llama a `MigrationPlan.undo` si hubo fallos |
| W4 | Informe | Fallos con su causa, sentencia real (H-4), omitidas y `pendientes.sql` |
| W5 | Borrar lo creado | Operación `migrate_undo`: permiso `ddl.apply`, propietario, conexión que no sea de solo lectura, confirmación y una sola escritura por base |
| W6 | Crear la base | Ruta y ventana **Crear base de datos…**, con el proceso aislado y el límite de tiempo que ya usa el explorador |
| W7 | Charset y collation de las tablas | Vacío pasa a ser «los de la base de datos». Campo nuevo en PostgreSQL. Resultado y avisos en el modo seco |
| W8 | Textos y ayuda | Español e inglés, `docs/help/es/migracion.md`, `docs/guides/migracion.md` y enmienda del ADR-008 |

## 5. Fases

| Fase | Contenido | Puerta |
|---|---|---|
| F0 | Prueba en rojo con un plan como el tuyo: dos claves a una tabla de otro esquema | Falla hoy en la sentencia que toca |
| F1 | L2, L3 y L5 | El SQL emitido y su huella no cambian |
| F2 | L4 y L7 | `stop_on_error=True` se comporta igual que hoy |
| F3 | L6 | Pruebas de borrado en los cinco motores |
| F4 | L1 y L8 | Lista, permiso y creación correctos en cuatro motores, con usuario limitado y sin límite |
| F5 | L9 y L10 | Con el charset y la collation de 9.x indicados, el SQL no cambia. Con «los de la base», las tablas los heredan en los cinco motores |
| F6 | L11, `/security-review` del borrado y de la creación, AUDIT_CODE y publicación de la 9.11.0 | Tu confirmación |
| F7 | W1 a W8. Web 3.15.0 | Suites, contrato OpenAPI, E2E y tu confirmación |

## 6. Criterios de aceptación

- Con una clave a una tabla inexistente, el modo seco la nombra en los cinco motores.
- Omitiendo esas claves, la aplicación termina correcta y `pendientes.sql` se puede ejecutar tal cual al crear la tabla.
- El error de MariaDB dice «no se encuentra la tabla referenciada» y no solo `errno 150`.
- Tras **Deshacer** sobre una base vacía con varios fallos, el informe los lista todos y la base queda vacía.
- **Deshacer** sin ningún fallo no borra nada.
- Una tabla ajena, con filas, cambiada o referenciada desde fuera nunca se borra.
- No se puede aplicar en una base con el modo seco de otra.
- La base creada tiene el charset y la collation elegidos, leídos del servidor.
- Sin elegir nada, las tablas tienen el charset y la collation de la base, leídos del servidor en los cinco motores.
- Se puede elegir solo el charset o solo la collation, y el plan se genera.
- El modo seco avisa de una base que no es Unicode y de una clave entre textos con collation distinta.
- Una combinación imposible no se puede elegir; si llega por la API, se rechaza sin crear nada.
- Sin permiso en el servidor no se crea nada y se dice por qué.
- Un nombre con comillas o punto y coma no ejecuta otra cosa.
- Dos aplicaciones a la misma base por conexiones distintas: la segunda recibe 409.
- Los planes guardados con la 9.9.x se siguen pudiendo aplicar.

## 7. Pruebas

| Nivel | Qué |
|---|---|
| Librería, unidad | Referencias, omisión, fallos derivados, orden de borrado con ciclos, nombres con comillas y SQL con y sin charset y collation |
| Librería, integración | Cinco motores: fallo a mitad, continuar, deshacer, tabla con filas, referencia externa y usuario con permisos limitados. Cuatro motores: crear base con y sin permiso, base que ya existe y combinación no válida. Tablas en una base `latin1` y en otra `utf8mb4`, con y sin charset propio |
| Web, API | Permisos, base distinta de la del modo seco, 409 y confirmación `alias/base` |
| Web, pantalla | Desplegable, opciones, informe y botón, en los dos idiomas |
| E2E | Crear una base, elegirla, fallar, deshacer y comprobar que se puede volver a aplicar |

## 8. Compatibilidad

- MINOR en los dos lados: todo es opcional.
- En la librería, quien no indique charset ni collation obtiene los de la base (decisión M-11, 10.0.0). Para el SQL de 9.x hay que indicar los dos.
- **En la web sí cambia el resultado**: un plan nuevo hacia MariaDB o MySQL sin charset ya no fija `utf8mb4`, sino que toma el de la base. También al relanzar uno antiguo que los tuviera vacíos. Se destaca en el CHANGELOG y en la ayuda. Los planes ya generados no cambian.
- Cambia una cosa: en PostgreSQL y SQL Server, una clave externa sin tabla deja de ser «objeto rechazado» y pasa a la lista nueva.
- Sin migración de `config.db`: `operation` no tiene lista cerrada (`backend/app/db/models.py:314` solo limita `status`).
- **Tu ejecución actual**: **Borrar lo creado** funcionará también con ella, porque el plan guardado y las 67 aplicadas bastan para saber qué creó. Condición: que no se purgue antes ninguna de las dos ejecuciones.

## 9. Fuera de alcance

- Reanudar desde la sentencia que falló.
- Borrar bases de datos, cambiar el charset de una existente o dar permisos sobre ella.
- Opciones de creación que no sean charset y collation (ficheros, tamaños, propietario).
- Convertir el charset de tablas que ya existen.
- Todo en una transacción en PostgreSQL y SQL Server: daría dos comportamientos distintos según el motor.
- Elegir base en el volcado y la carga, que ya permiten elegir el esquema.
