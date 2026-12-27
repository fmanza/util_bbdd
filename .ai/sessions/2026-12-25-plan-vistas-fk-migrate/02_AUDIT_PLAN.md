# Vistas y claves foráneas de `migrate`: AUDIT_PLAN

**Resultado: GO_CONDICIONAL.** Condiciones para implementar:

1. ~~D-1 a D-6 respondidas.~~ **Cumplida el 2026-12-25**: el usuario aprueba el plan con la opción recomendada en las seis.
2. **Pendiente** (cambiada el 2026-12-25, ver 01_PLAN §7): aviso para empezar, y repetir el banco de esta sesión sobre
   `develop` antes de escribir código. Ya no hace falta que el bloque 4 esté publicado.

## Decisiones

Aprobadas todas según la columna «Recomiendo».

| Id | Decisión | Recomiendo | Alternativa |
|---|---|---|---|
| D-1 | `ADD_MONTHS`, `TRUNC(fecha)`, `MONTHS_BETWEEN` y `CONVERT` con estilo hoy no se pueden crear en el destino (salvo `ADD_MONTHS` en MariaDB, que da otro día a fin de mes). ¿Se traducen ahora? | **No.** Quedan sin reescribir, con el motivo en el aviso. Traducirlas es una función nueva y va aparte | Traducir ya `TRUNC(fecha)` y `ADD_MONTHS`, las más usadas en Oracle: menos vistas que revisar a mano, pero unas 60 líneas y más casos que probar |
| D-2 | Un `numeric` de PostgreSQL o `NUMBER` de Oracle sin precisión no cabe exacto en MySQL, MariaDB ni SQL Server | **`DECIMAL(38,10)`**, el valor que ya usa `numeric_fallback` para las columnas. Se redondea a partir del décimo decimal | Dejar la vista sin reescribir: cumple el criterio al pie de la letra, pero obliga a revisar a mano toda vista con un `::numeric` |
| D-3 | Una FK de MySQL o MariaDB hacia un índice no único no se puede crear en PostgreSQL, SQL Server, Oracle ni MySQL 8.4. Hoy el plan falla a medias, sin aviso | **Aviso `ERROR`** `FK_TARGET_NOT_UNIQUE`: el plan no se ejecuta hasta resolverlo, como ya hace `FK_TYPE_UNRESOLVED` | Aviso `WARNING` y crear la tabla sin esa FK: la migración termina, pero el destino acepta filas huérfanas |
| D-4 | MA-2: `AUTO_INCREMENT` sin clave en línea en MySQL y MariaDB | **Incluirlo**: misma causa y mismas funciones que MA-1, unas 15 líneas | Dejarlo fuera: esas tablas siguen sin crearse |
| D-5 | MA-4: el `search_path` del plan se queda en el pool | **Incluirlo** en su propio commit: puede llevar tablas o consultas al schema equivocado y el arreglo es pequeño | Dejarlo para otro bloque de `migrate`; de momento, usar un manager en vez de un `Engine` evita el fallo |
| D-6 | Número de versión | **10.7.0**, junto con el bloque 4 (la propuesta inicial era 10.6.0): no cambia la API, pero hay un código de aviso nuevo y vistas que dejan de reescribirse. Mismo criterio que la 10.4.0 | PATCH: son arreglos, pero el cambio de comportamiento pasaría inadvertido |

## Revisión contra el código

| Comprobación | Resultado |
|---|---|
| ¿Basta con corregir sqlglot o sus opciones? | No: 30.40.0 genera esos SQL sin declararlos como no admitidos, y `unsupported_level=RAISE` ya está puesto |
| ¿Hace falta parchear el generador de sqlglot? | No: todas las expresiones nuevas se construyen con el dialecto de destino y vuelven equivalentes |
| ¿El arreglo de MA-1 que proponía la auditoría funciona? | Haría falta una regla aparte para Oracle. Con la clave dentro del `CREATE TABLE` basta una para los cinco, comprobado en los 20 pares |
| ¿Cambian los planes guardados? | El formato no; `statements_sha256`, sí |
| ¿Se solapa con otras ramas? | No, en lo leído hasta hoy. El bloque 4 cambia `migrate/_predicates.py`, que aquí no se toca |
| ¿Respeta ADR-003? | Sí: no hay SQL de catálogo ni `Inspector` nuevos |

## Riesgos

| Riesgo | Cómo se controla |
|---|---|
| Una vista que hoy sale bien pasa a «sin reescribir» | En el corpus solo ocurre con una, `SELECT DISTINCT … WHERE ROWNUM <= 1`, que hoy coincide por los datos de prueba. El corpus se queda como prueba de integración |
| Una vista que lee otra vista: hoy sus columnas no tienen tipo y la aritmética de fechas quedaría sin reescribir | Las columnas de cada vista entran en el esquema de tipos en orden de dependencia. Probado en el prototipo, sin motor real |
| `NVL(fin, SYSDATE) - ini` de Oracle, muy habitual | Con el prototipo queda sin reescribir. Hay que anotar `SYSDATE` como fecha con hora sin fracciones antes de calcular los tipos; lleva su prueba |
| Funciones propias o de tipo desconocido con fechas | Sin reescribir y con aviso. Es el criterio pedido |
| El SQL original, copiado sin reescribir, es válido en el destino y da otros datos | Pasa en 2 vistas de PostgreSQL hacia MySQL y MariaDB (`fin - ini` y la semana del año). Hoy salen igual de mal como «reescritas»; pasarían a llevar un `WARNING`. No crearlas sería otro cambio |
| Un plan con vistas sin reescribir se detiene en la primera al ejecutarse | Es el comportamiento actual para `VIEW_NOT_REWRITTEN`, pero ocurrirá más. Va destacado en el CHANGELOG |
| `sqlglot` está fijado como `>=30,<31`: otra 30.x puede cambiar los nodos | La comprobación final rechaza lo que no conoce de la lista; el corpus unitario fija el SQL generado |
| Una restricción `UNIQUE` admite un solo `NULL` en SQL Server y Oracle admite varios | Igual que hoy con `CREATE UNIQUE INDEX`: no empeora |
| El nombre de la restricción choca con otro objeto del schema | Se reserva con `claim_index_name`, como los índices |
| Planes guardados y aprobados con una versión anterior | Se cargan igual; cambia `statements_sha256` y hay que aprobarlos otra vez |

**Seguridad**: no se añade SQL de catálogo ni consultas nuevas. Los textos que entran en el SQL generado (unidades, máscaras)
salen de listas cerradas; los nombres siguen pasando por las funciones de entrecomillado de cada emisor.

**Rendimiento**: una pasada más por vista sobre un árbol ya analizado. Calcular los tipos de las vistas exige analizarlas en
orden de dependencia; conviene guardar el árbol para no analizarlas dos veces.

## Simplificaciones

- Sin códigos de aviso nuevos para vistas: basta `VIEW_NOT_REWRITTEN` con su motivo.
- Sin opción para volver al comportamiento anterior: `view_strategy="passthrough"` ya permite copiar las vistas sin tocar.
- MA-1 se resuelve sin mover las FK al final ni tratar Oracle aparte.

## Orden y vuelta atrás

Los commits 4 (claves) y 5 (`search_path`) son independientes entre sí y de los de vistas. Los commits 1, 2 y 3 van juntos: el 3
depende de los tipos que añade el 1. Volver atrás es revertir el commit: no hay cambios de formato en los planes guardados.

## Sin probar

- Vistas que leen otras vistas: la traducción sale bien en el prototipo, pero no la he ejecutado en motor real.
- `NVL(fin, SYSDATE) - ini` y el índice con `INCLUDE` en SQL Server: solo diseñados.
- `TOP 100 PERCENT` con más de 100 filas: visto en el SQL (`FETCH FIRST 100 ROWS`), no con datos.
- Restaurar el `search_path` y el aviso `FK_TARGET_NOT_UNIQUE`: sin prototipo.
- Otras versiones de los motores y vistas de esquemas reales. Oracle 11g no se ha probado.
- Todo lo anterior sobre las versiones posteriores a la 10.1.0.
- La suite completa: no se ha ejecutado, solo `tests/unit/migrate`.
