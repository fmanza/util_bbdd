# AUDIT_PLAN

Plan: [01_PLAN.md](01_PLAN.md).

**Resultado: GO_CONDICIONAL**, pendiente de las decisiones del usuario. Los arreglos se probaron antes en un prototipo.

## Aprobación

**2026-12-25**: el usuario aprueba la entrega con lo recomendado en todas las decisiones, y después, empezar sin esperar a los demás bloques.
Implementación solo en local; publicarla necesita su permiso.

## Decisiones

| Decisión | Aprobado | Alternativa descartada |
|---|---|---|
| Columnas que chocan en mayúsculas, si no se sabe cuál va a cuál | Error antes de escribir. En `dump` se detiene el volcado entero, como con las tablas que chocan | Dejar solo esa tabla en `error`: más tolerante, pero distinto de la regla de las tablas |
| `bulk_session()` dentro de otra | Rechazarla | Unirla a la exterior: si la interior falla y se captura el error, sus filas a medias se guardarían |
| Filas huérfanas tras una carga paralela | Avisar en el resultado y en el log | Lanzar un error: las filas ya están guardadas y se perdería el resultado |
| Versión | MINOR: hay códigos de error y un campo nuevos | — |

## Lo que la revisión cambió en el plan

| Problema | Cambio |
|---|---|
| Las columnas se emparejan al cargar cada tabla, después de vaciar el destino | El rechazo va en el análisis previo |
| Arreglar solo `dump` no basta: `bulk` vuelve a juntar las columnas | BK-11 va primero |
| Otros tres ficheros de `dump` buscan la columna destino en minúsculas | Incluidos en el arreglo de DP-4 |

## Riesgos

| Riesgo | Qué lo limita |
|---|---|
| Cargas que hoy terminan pasan a dar error | Solo si dos columnas van a la misma. `preview` ya lo marcaba desde la 10.3.0 |
| Un DELETE que hoy no borra nada pasa a borrar | Es lo que se pide, y `preview` da el mismo número |
| Una consulta más por FK, lenta en tablas grandes | La carga ya está confirmada: si falla, sale `unverified` |
| El segundo análisis de un orquestador vuelve a leer el catálogo | No está medido |
