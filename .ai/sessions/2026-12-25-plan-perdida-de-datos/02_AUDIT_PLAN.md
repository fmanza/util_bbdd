# AUDIT_PLAN

Plan: [01_PLAN.md](01_PLAN.md).

**Resultado: GO_CONDICIONAL**. El plan es viable y las soluciones centrales están probadas en motores reales. Falta que decidas D-1 a D-4.

## Decisiones

| Id | Decisión | Recomiendo | Alternativa |
|---|---|---|---|
| D-1 | **CON-6**: hoy, un `INSERT` lanzado con `manager.execute_custom_many` sobre el pool de MariaDB se guarda, aunque la configuración diga `autocommit=False`. Al corregirlo dejará de guardarse, como ya pasa en MySQL, PostgreSQL y SQL Server | Respetar la configuración. Quien dependa de ello pone `autocommit=True` | No cambiarlo y documentarlo: `rollback()` seguiría sin deshacer nada |
| D-2 | **DP-1**: qué hacer si vaciar una tabla cambiaría filas de otra que no se vuelca | Dejarla en `error`, sin vaciar ni cargar. Se resuelve incluyendo la hija en el volcado | Solo avisar y seguir borrando |
| D-3 | **Versión** | 10.1.0: hay códigos de error nuevos y operaciones que ahora se rechazan | 10.0.3, si prefieres tratarlo todo como corrección |
| D-4 | **Ampliar** el bloque con BK-16, BK-17 y DP-5 | Sí: mismas funciones, mismas pruebas y también cambian o duplican filas | Dejarlos para otro bloque |

## Riesgos funcionales

| Riesgo | Qué lo limita |
|---|---|
| D-1 convierte escrituras que hoy se guardan en escrituras que se pierden **sin error** | Es el riesgo mayor del plan. Aviso destacado en el CHANGELOG y en la guía de conexión. En la librería, solo `migrate` puede ejecutar por esa vía y únicamente con objetos sin Engine (`migrate/_execution.py:156`): se comprueba con un manager de MariaDB |
| BK-02 rechaza a quien borraba «por grupo» con media clave a propósito | No hay test ni documento que lo dé por válido, y `preview` ya lo marcaba |
| DP-1 deja en `error` tablas que antes se cargaban | Solo si la hija ajena tiene filas y su FK propaga el borrado |
| BK-01: quien borraba con decimales sin redondear deja de encontrar la fila | Igual que en los demás motores y que en SQL Server desde la corrección A1 |
| BK-04: un `float` entero se guarda como `1234` en MySQL, MariaDB y Oracle, y como `1234.0` en SQL Server y SQLite | La conversión sigue al INSERT de cada motor. **Cerrado en IMPLEMENT**: con una columna solo de `float`, PostgreSQL y SQL Server guardan `1234.0` y MySQL, MariaDB y Oracle, `1234` |

## Riesgos técnicos

- **BK-03**: el SAVEPOINT no salva una conexión cortada; en ese caso el COMMIT falla con error, que es lo correcto.
- **DP-1**: si el usuario no ve la tabla hija en el catálogo, solo se detecta cuando el motor rechaza el `TRUNCATE`. Se documenta.
- **DP-2**: queda la ventana entre el análisis y el vaciado si alguien borra la tabla del origen en ese momento. Se acepta.
- **BK-17**: un lote con claves que no caben va fila a fila, más lento. Los demás lotes siguen igual.
- **BK-16**: rechaza la operación entera antes de enviarla, también con `on_error="isolate"`.

## Seguridad

- Sin SQL nuevo con valores del usuario: las claves siguen como parámetros y los nombres van citados.
- La consulta de reglas de FK es de solo lectura y no pide permisos nuevos.
- Los mensajes de error llevan nombres de tablas y columnas, no valores de claves.

## Simplificaciones aplicadas

- Una sola función para convertir claves, en vez de un arreglo en cada estrategia.
- Sin opción nueva para permitir el borrado en cascada: si alguien la necesita, se añade después.
- `schema_fk_edges` no cambia de firma: la regla de borrado va en una consulta aparte.

## Orden y vuelta atrás

Cinco commits independientes en una rama desde `develop`, en el orden del plan, cada uno con sus pruebas en verde. Para revertir, `git revert` del commit afectado. No hay cambios de datos ni de formato.

## Sin probar

- Oracle 11, HSQLDB y los drivers distintos de psycopg, PyMySQL, Connector/Python de MariaDB, pymssql y oracledb.
- La corrección de DP-1 como tal: he comprobado el fallo y que la regla se puede leer en SQL Server, Oracle y SQLite, no el código nuevo.
