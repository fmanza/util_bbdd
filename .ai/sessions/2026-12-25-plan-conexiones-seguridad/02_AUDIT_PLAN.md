# AUDIT_PLAN

Plan: [01_PLAN.md](01_PLAN.md).

**Resultado: GO_CONDICIONAL**. El plan es viable y los arreglos principales están probados con prototipos. D-1 a D-9: aprobadas con la opción recomendada.

## Decisiones

| Id | Decisión | Recomiendo | Alternativa |
|---|---|---|---|
| D-1 | **CON-2**: qué hacer con un alias de `tnsnames.ora` o LDAP y `verify-*`. La librería no puede saber si cifra | Rechazarlo. Quien lo use quita `tls_mode` (y queda como hoy) o escribe el descriptor completo | Aceptarlo con un aviso en el log |
| D-2 | **CON-1**: hoy, en SQL Server, un cambio sin `commit()` puede acabar guardado si otro confirma con la misma conexión. Al deshacerlo dejará de guardarse | Deshacerlo al devolver la conexión, como en los demás motores | Solo comprobar que la conexión está viva: seguirían los bloqueos y los cambios ajenos |
| D-3 | **CON-4**: `tls_ca` sin un `tls_mode` que la use | Avisar en la 10.2.0 y rechazar en la próxima versión MAJOR | Rechazar ya: dejan de conectar configuraciones que hoy funcionan sin cifrar |
| D-4 | **COR-08 y COR-04**: qué se garantiza en SQL Server y con funciones que escriben (`setval`, `lo_export`) | Documentar el límite: hace falta un usuario sin permisos de escritura | Una lista de funciones prohibidas, que nunca estará completa |
| D-5 | **CON-12**: espacios en la contraseña | Respetarlos y quitar solo los saltos de línea finales, habituales en ficheros de secretos | Respetarlo todo, o dejarlo como está y documentarlo |
| D-6 | **CON-15**: PostgreSQL async, `require` con `tls_ca` | Validar la CA, como sync | Documentar la diferencia |
| D-7 | **Versión** | 10.2.0: hay un código de error nuevo y conexiones que se rechazan. Mismo criterio que la 10.1.0 | 10.1.1, como proponía la auditoría |
| D-8 | **Ampliar** con otros hallazgos de la auditoría | No: otro bloque | Añadir algunos |
| D-9 | **Repositorio público**: cuándo se ven los fallos | No subir la rama ni estos documentos hasta tener todo listo; fusionar y publicar la versión el mismo día | Un aviso de seguridad privado de GitHub, con su rama privada |

## Conexiones que hoy funcionan y dejarían de hacerlo

| Caso | Hallazgo | Qué hacer |
|---|---|---|
| Oracle: `dsn` sin TCPS, o alias, con `verify-*` | CON-2 | `dsn` con TCPS, o quitar `tls_mode` |
| Oracle: `dsn` que desactiva la comprobación del nombre, con `verify-full` | CON-2 | `verify-ca` |
| MariaDB async: `verify-full` y un nombre que no está en el certificado | CON-3 | Usar el nombre del certificado, o `verify-ca` |
| PostgreSQL async: `require` con la CA de otro servidor | CON-15 | Corregir o quitar `tls_ca` |
| Oracle async con `thick` | CON-11 | Quitar `oracle_client_mode` |
| PostgreSQL y SQL Server async: servidor que tarda más de 10 o 20 s en aceptar | CON-13 | Subir `connect_timeout` |
| Contraseña guardada con espacios de más | CON-12 | Corregirla |

Salvo la última, o la conexión era menos segura de lo pedido o el parámetro no se aplicaba.

## Riesgos funcionales

| Riesgo | Qué lo limita |
|---|---|
| D-2: escrituras que hoy se guardan por casualidad se pierden **sin error** | Es el riesgo mayor. Aviso destacado en el CHANGELOG. MySQL y PostgreSQL ya deshacen al devolver y la librería funciona con ellos; en IMPLEMENT se repasan los caminos propios de SQL Server en `bulk`, `dump` y `migrate` |
| CON-1 añade una ida al servidor en cada devolución | Unos 6 ms en local con pymssql; más con el servidor lejos. Se mide antes de cerrar. Una alternativa es deshacer solo si hay transacción abierta, si el driver lo indica |
| COR-08 en PostgreSQL prepara cada consulta | psycopg ya lo hace a partir de la quinta repetición, así que un PgBouncer en modo transacción sin soporte de sentencias preparadas ya falla hoy. Con el cambio falla desde la primera: hay que documentarlo |
| COR-08 en MySQL y MariaDB: la sesión ya podía estar en solo lectura por configuración | Guardar el valor anterior y reponerlo, no poner siempre lectura y escritura |
| COR-04: SQL válido que se rechace | Solo comentarios `/*!` y `/*M!`, y palabras que T-SQL ya reserva. Un comentario `-- !texto` en MySQL también se rechazaría: se afina en IMPLEMENT |

## Riesgos técnicos

- **CON-1**: el recuento de conexiones es lo delicado. Si una conexión rota no libera su hueco, el pool se agota. Necesita pruebas con hilos en espera y con fallo al reconectar.
- **CON-2**: `parse_connect_string` es de python-oracledb. En modo `thick`, el cliente de Oracle puede aplicar además su `sqlnet.ora`, que la librería no ve.
- **COR-03**: proteger la limpieza sin límite de tiempo cambiaría un cuelgue por otro. El límite es parte del arreglo.
- **COR-03 y COR-08 tocan las mismas funciones**: el commit 4 va después del 3 y repite sus pruebas.
- **CON-9**: `make_conninfo` conserva los caracteres especiales de la contraseña (probado), pero hay que repetir las pruebas de inyección del CNX-01.
- **DC-3**: cambiar los identificadores de los nodos puede afectar a pruebas que comparan el DOT.

## Seguridad

- Aun con todo aplicado, `read_only` y `validate_read_only` son una segunda barrera. La primera es un usuario sin permisos de escritura.
- PostgreSQL sync sin `tls_mode` seguirá pudiendo quedar en texto claro: es lo que significa `prefer`. El aviso de CON-4 lo dirá si hay `tls_ca`.
- `redact_secrets` y `sanitize_error_message` funcionan por patrones: un formato nuevo de un driver puede no quedar cubierto.
- Un mensaje de rechazo no debe incluir el `dsn`, que puede llevar credenciales.

## Simplificaciones aplicadas

- Sin parámetros nuevos: el umbral de 5 s del pool es una constante.
- Se reutilizan códigos y funciones que ya existen (`CONNECTION_TLS_MODE_UNSUPPORTED`, `SQL_READ_ONLY_FORBIDDEN_NODE`, `commented`, `sanitize_error_message`). Solo hay un código nuevo, para Oracle.
- El SQL Server async no necesita comprobar la conexión: el driver ya la detecta.

## Orden y vuelta atrás

Nueve commits en una rama desde `develop`, en el orden del plan y cada uno con sus pruebas en verde. Los cuatro primeros son los de más riesgo y pueden salir solos si hace falta adelantar la versión. Para revertir, `git revert` del commit afectado; el 4 depende del 3. No hay cambios de datos.

## Sin probar

- Los arreglos de CON-3, CON-7, CON-10, CON-11, CON-13 a CON-16, COR-12, COR-15 y los del commit 7, salvo DC-4: he comprobado el fallo, no el código nuevo.
- El rechazo de Oracle en COR-08, y PostgreSQL con `prepare_threshold=None` tras el cambio propuesto.
- CON-2 con un servidor TCPS real y con el modo `thick`.
- PgBouncer, HSQLDB real, Oracle 11 y `pool_recycle` en SQL Server.
