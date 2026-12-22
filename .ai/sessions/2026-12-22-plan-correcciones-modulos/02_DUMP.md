# dump: PLAN + AUDIT_PLAN (util_bbdd 9.6.0, web 3.10.0)

Origen: [INFORME_DUMP.md](../2026-12-22-auditoria-modulos/INFORME_DUMP.md). Marco común: [00_PLAN_GENERAL.md](00_PLAN_GENERAL.md).

# PLAN

## Objetivo

Que un volcado no dañe el destino y que `success` signifique que los datos están completos y sin alterar.

**Requisito**: bulk 9.5.0. Resuelve D-14 (fechas por `executemany`), D-20 (contador en tablas vacías) y la parte común de D-5.

## Fases

### F0. Pruebas en rojo

- **D-1**: dos bases del mismo servidor y dos servidores distintos, con y sin vaciado, en los cinco motores. Amplía `tests/integration/test_dump_server_copy.py`, que hoy solo prueba el caso correcto.
- **D-15, D-16, D-6, D-18, D-19**: valores concretos del informe en `tests/integration/test_dump_type_fidelity.py`.
- **D-3, D-4, D-7**: vaciado que falla, hija fuera del volcado y nombres que solo cambian en mayúsculas.
- **D-14 y D-20**: comprobar que ya pasan con bulk 9.5.0.

### F1. Protección del destino

| ID | Cambio | Ficheros |
|---|---|---|
| D-1 | La copia en servidor exige demostrar que es la misma instancia. Si no se puede, vía normal | `_server_copy.py` |
| D-1 | Nombre del origen con su base de datos en MySQL, MariaDB y SQL Server; si origen y destino son la misma tabla, error antes de vaciar | `_server_copy.py`, `orchestrator.py` |
| D-3 | Si el vaciado falla, la tabla queda en `error` y no se carga | `orchestrator.py` (`_cleanup…`, 862-938) |
| D-7 | Dos tablas del origen hacia el mismo destino: error al planificar | `orchestrator.py` |
| D-4 | MariaDB y MySQL: aviso en el plan si una hija fuera del volcado apunta a una tabla que se va a vaciar | plan del volcado |
| D-5 | Restaurar solo lo que estaba activo; una FK que ya estaba sin validar no cuenta como `failed` | `_constraints.py` |

**Cómo demostrar la misma instancia.** Se elige en F0 entre dos opciones:

1. **Marca compartida**: el origen toma un bloqueo con un nombre aleatorio y el destino comprueba que lo ve. No depende de permisos sobre vistas del sistema.
2. **Identificador del servidor**, leído en las dos conexiones.

La regla común es cerrar en caso de duda: sin prueba positiva, no hay copia en servidor.

El motivo por el que no se usa la copia en servidor queda en el resultado de cada tabla, para que la web solo lo muestre.

### F2. Valores exactos

| ID | Cambio |
|---|---|
| D-15 | PostgreSQL: leer `json` y `jsonb` como texto. Reutilizar el camino de JSON ya serializado de `bulk` para no serializar dos veces |
| D-16 | PostgreSQL: leer `interval` como texto. Conserva meses y años en PG → PG |
| D-6 | `sql_variant`: conversión según el tipo base real, con precisión completa. Si no se puede, aviso |
| D-18 | `TIME` de MySQL hacia SQL Server: enviar la hora como texto si está entre 0 y 24 h. Fuera de ese rango, error con tabla y columna |
| D-19 | `inet` como texto. `nan_policy` cubre también infinitos |
| D-17 | Si el destino es texto, conservar el desplazamiento |

Estas lecturas usan `projection()` en `_value_policies.py`. Hoy, cualquier proyección desactiva la copia en servidor. Las que solo existen para que Python no altere el valor **no** deben desactivarla: dentro del servidor el valor ya es exacto.

### F3. Resultado fiable y rendimiento

| ID | Cambio | Puerta |
|---|---|---|
| D-2 | Campo nuevo en el resultado por tabla: recuento esperado y diferencia. Descuenta filas apartadas y previas | Informe, JSON y web lo muestran |
| D-8 | No contar tablas que no existen en el destino | Mismo resultado, menos consultas |
| D-10 | Cargar cada tabla al acabar sus propias dependencias, sin esperar a todo el nivel | Al menos 15 % menos en un esquema desigual; si no, se descarta |
| D-9, D-11 | Confirmar en los motores; corregir solo si se reproducen | Prueba en rojo antes |
| D-12 | Documentar que no hay lectura consistente entre tablas | Guía |

### F4. Auditoría y publicación de 9.6.0

### F5. Web 3.10.0

- Recuperar `server_side_copy` con el motivo cuando no se aplique.
- Mostrar lo que ya decide la librería: diferencia de recuento, avisos de D-4 y tablas en `error` por vaciado fallido, que la web ya trata como `dump_partial`. La web no recalcula nada.
- Guía `volcado.md` y ADR-009.

## Fuera de alcance

- Copia en servidor por rangos, `TABLOCK` y `APPEND`: primero que sea segura.
- División del orquestador y D-12 (ver el plan general).

# AUDIT_PLAN

## Riesgos

| Tipo | Riesgo | Mitigación |
|---|---|---|
| Funcional | Volcados que hoy acaban en `success` pasarán a `error` por D-3 o D-7 | Es el objetivo; mensaje con causa y solución |
| Funcional | Una tabla con error de vaciado hace fallar a sus hijas por FK | Mismo tratamiento que hoy tiene una tabla con error; prueba específica |
| Funcional | D-2 puede dar diferencias falsas si otra aplicación escribe a la vez | Aviso, no error (decisión D-D2) |
| Funcional | JSON e intervalos como texto cambian lo que llega a **otros** motores | Matriz de fidelidad completa antes y después; `interval` hacia texto cambia de formato y va al CHANGELOG |
| Técnico | Texto hacia `jsonb` por `executemany` puede exigir una conversión explícita | Se prueba en F0; si falla, esa columna usa la vía COPY |
| Técnico | El bloqueo de la opción 1 podría quedarse tomado | Vive en la sesión y se libera al cerrarla; prueba con error a mitad |
| Técnico | D-10 cambia el orden de carga y el progreso | Va al final, con puerta y descartable |
| Seguridad | Los identificadores del servidor no deben aparecer en informes | Solo se registra «misma instancia: sí o no» |
| Seguridad | El nombre aleatorio del bloqueo va como parámetro, no concatenado | Prueba unitaria |

## Simplificaciones aplicadas

- Toda la comprobación está en la librería: sirve igual a quien no usa la web.
- No se intenta la copia en servidor entre servidores enlazados.
- D-14 y D-20 no se tocan aquí: se corrigen en su origen, `bulk`.

## Decisiones

| ID | Decisión | Recomendación |
|---|---|---|
| D-D1 | Vaciado fallido | **Error de la tabla**, sin cargarla |
| D-D2 | Recuento que no cuadra | **Aviso visible**, no error |
| D-D3 | Hijas huérfanas al vaciar en MariaDB/MySQL | **Aviso en la vista previa**; el usuario ya confirma escribiendo «VACIAR» |
| D-D4 | Horas de MySQL fuera de 0-24 h | **Error claro**; recortarlas sería otra pérdida silenciosa |

## Veredicto: GO_CONDICIONAL

Condiciones: bulk 9.5.0 publicada, D-D1 a D-D4 aprobadas y método de D-1 demostrado en F0 en cada motor. En el motor donde no se demuestre, la copia en servidor queda desactivada.

## Decisiones tomadas (2026-12-22)

D-D1: error de la tabla, sin cargarla. D-D2: aviso, sigue en `success`. D-D3: aviso en la vista previa. D-D4: error claro.

## Implementación en la librería (2026-12-22)

Rama `feat/dump-9.6.0`, sobre `feat/bulk-9.5.0`, sin publicar. Diferencias con el plan:

- **D-1**: comparar parámetros o `@@hostname` no basta. El origen deja una marca con nombre aleatorio y el destino tiene que verla (`dump/_same_server.py`). Además el nombre del origen va con su base: en MySQL y SQL Server fallaba también dentro del mismo servidor.
- **D-3**: `DELETE` de respaldo también en Oracle. En PostgreSQL no: con los triggers desactivados dejaría huérfanas.
- **D-16**: por partes (`EXTRACT`), no `::text`, que depende de `IntervalStyle` y cambiaba el texto ISO de 9.1.0.
- **D-7**: también en `BulkCrud.reflect_table`: `"Foo"` se buscaba siempre como `foo`.
- **D-10 descartado**: 1,88 → 1,70 s y 1,86 → 1,68 s (10 %) en PostgreSQL, con una tabla de 400 000 filas y una cadena de tres de 120 000. La puerta era 15 %. Confirmado por el responsable.
- **Copia en servidor con proyecciones que solo sirven a Python**: 200 000 filas en PostgreSQL, `jsonb` de 0,87 a 0,47 s e `interval` de 0,86 a 0,30 s. Aprobada por el responsable; D-8, también, sin medir.
- **D-11 sin hacer**: no hay Oracle 11 donde reproducirlo.
- Un `DumpError` de una política de valores detenía el volcado entero; ahora es el error de su tabla.

## Implementación en la web (2026-12-22)

Rama `feat/dump-3.10.0`, sobre `feat/bulk-3.9.0`, sin publicar. Probada con la librería local; no funciona sola hasta publicar la 9.6.0.

- Copia en el servidor ofrecida otra vez, apagada por defecto (decisión del responsable).
- Diferencia de filas, motivo de la copia, tablas hijas fuera del vaciado y mensajes propios para los dos errores nuevos.
- Sin ejecutar: E2E de Playwright y revisión visual en el navegador.

## Directrices para Futuras IAs

- **[dump/copia en servidor]**: «mismo servidor» solo se afirma con `same_server`; ante la duda, vía normal.
- **[dump/constraints]**: el estado previo se lee antes de escribir el diario y viaja en `previous_states`.
- **[dump/valores]**: una proyección nueva tiene que decidir si bloquea la copia en servidor (`blocks_server_copy`, `only_for_python`).
- **[dump/tablas]**: `_load_parallel` sigue por niveles a propósito (D-10 medido y descartado).
- **[pruebas]**: `test_dump_same_server.py` crea la misma tabla con otro contenido en los dos lados; así se ve una copia equivocada.
- **[rendimiento]**: ninguna mejora de rendimiento se aplica ni se descarta sin preguntar al responsable, con cifras.
