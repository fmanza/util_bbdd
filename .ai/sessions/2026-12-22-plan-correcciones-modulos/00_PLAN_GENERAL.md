# PLAN general: correcciones por módulo

- **Fecha**: 2026-12-22
- **Petición**: «Preparar un plan y audit_plan, por módulo y fasear. Cada módulo una única versión.»
- **Origen**: los cinco informes de [`2026-12-22-auditoria-modulos`](../2026-12-22-auditoria-modulos/). Los identificadores (B-, D-, M-, C-, DOC-, W-) son los suyos.
- **Estado**: PLAN y AUDIT_PLAN redactados. **Nada implementado.** La sesión se detiene aquí hasta la aprobación.

## 1. Versiones

**Indicación añadida (2026-12-22)**: «Importante todo lo que pueda estar en la api/librería que esté». Se aplica en el apartado 3.

Cada módulo se publica en una sola versión de la librería. La web la adopta en una sola versión suya, porque solo puede fijar versiones ya publicadas (ADR-006).

| Orden | Módulo | util_bbdd | util_bbdd_web | Plan | Veredicto |
|---|---|---|---|---|---|
| 1 | bulk | 9.5.0 | 3.9.0 | [01_BULK.md](01_BULK.md) | Implementado, sin publicar |
| 2 | dump | 9.6.0 | 3.10.0 | [02_DUMP.md](02_DUMP.md) | Implementado, sin publicar |
| 3 | migrate | 9.7.0 | 3.11.0 | [03_MIGRATE.md](03_MIGRATE.md) | Implementado, sin publicar |
| 4 | comparar | 9.8.0 | 3.12.0 | [04_COMPARAR.md](04_COMPARAR.md) | Implementado, sin publicar |
| 5 | doc | 9.9.0 | 3.13.0 | [05_DOC.md](05_DOC.md) | Implementado, sin publicar |

Todas son MINOR: añaden opciones, campos o códigos y corrigen resultados, sin quitar nada de la API pública. Si una fase obligara a romperla, se para y se consulta.

## 2. Por qué este orden

```mermaid
flowchart LR
  B[bulk 9.5.0] -->|fechas y sincronización de PK| D[dump 9.6.0]
  D -->|tipos que el volcado admite| M[migrate 9.7.0]
  M -->|identidad e índices en metadata| C[comparar 9.8.0]
  M -->|identidad e índices en metadata| O[doc 9.9.0]
```

- **bulk primero**: contiene el fallo crítico que afecta a la web con sus opciones por defecto (B-13) y dos causas que comparte con `dump` (B-1 con D-14, B-9 con D-20).
- **dump segundo**: contiene el otro fallo crítico (D-1), que exige activar una opción.
- **migrate antes que comparar y doc**: amplía `metadata/`. Hoy el modelo no guarda el inicio e incremento de IDENTITY ni `INCLUDE`, orden y prefijo de los índices.
- **comparar y doc** no dependen entre sí y pueden cambiar de orden.

## 3. Qué va en la librería y qué en la web

**Regla**: toda lógica sobre bases de datos, tipos, valores, DDL o comparación va en la API pública de util_bbdd. La web solo la llama, la muestra y pone lo que es propio de una aplicación multiusuario.

| Módulo | En la librería | Se queda en la web, y por qué |
|---|---|---|
| bulk | Lectura fiel de CSV y Excel, conversión al tipo del destino, recuento de valores no convertibles, identidad del destino | Subida y topes del fichero (es una entrada no confiable), cola de trabajos, confirmaciones |
| dump | Prueba de misma instancia, avisos del plan, comprobación del recuento | Permisos, confirmación con «VACIAR», pantallas |
| migrate | Avisos con código y su resumen por tabla, validación completa contra el destino | Permiso `ddl.apply`, caducidad del modo seco |
| comparar | Diferencias, apartado «No comparado» y advertencias dentro del script | Mostrar y descargar |
| doc | DDL por una única función, secciones y lista de lo no incluido | Marco aislado, URL firmadas, opciones |

La API nueva se documenta y prueba en la librería. En la web, la capa `integrations/util_bbdd/` queda como adaptador y sus pruebas comprueban la llamada, no la lógica.

La lógica que la web ya tiene y que ningún hallazgo toca (por ejemplo, los consejos de rendimiento de la carga) no se mueve en estos planes; ver G-4.

## 4. Fases comunes

Cada módulo sigue la misma secuencia. Una fase no empieza sin la puerta de la anterior.

| Fase | Contenido | Puerta |
|---|---|---|
| F0 | Pruebas que reproducen cada fallo y medidas de partida | Las pruebas fallan por el motivo descrito en el informe |
| F1… | Correcciones, una por commit | Sus pruebas y la suite completa en verde |
| Fn-1 | AUDIT_CODE y publicación de la librería | Cero hallazgos altos; tu confirmación para publicar |
| Fn | Web: adoptar la versión, avisos, guías, publicación | Suites, contrato OpenAPI y E2E en verde; tu confirmación para publicar |

**Reglas para todas las fases**

- Rama por módulo desde `develop` en cada repositorio. Commits, push y publicaciones solo con tu autorización.
- Las pruebas unitarias usan SQLite o dobles. Las que necesitan motor van a `tests/integration`, con el banco existente.
- Los textos nuevos van en español e inglés.
- Sin dependencias nuevas ni refactors ajenos a la corrección.
- La parte de la web se registra en su propia sesión al empezar IMPLEMENT.

## 5. Decisiones comunes

| ID | Decisión | Recomendación |
|---|---|---|
| G-1 | «Una única versión» por módulo: ¿una por repositorio? | **Sí**: una de la librería y una de la web. Con ADR-006 no puede ser un solo número |
| G-2 | D-1 no se corrige hasta la segunda versión. ¿Se retira ya la opción de la web? | **Sí**: la web 3.9.0 rechaza `server_side_copy="auto"` y la 3.10.0 la recupera. Es la única excepción a «un módulo por versión» |
| G-3 | Si una fase opcional no pasa su puerta de rendimiento | **Se descarta** y se anota; no retrasa la versión |
| G-4 | Mover también a la librería la lógica que la web ya tiene y funciona | **Después**, con un inventario aparte: es un refactor sin fallo que corregir |

## 6. Fuera de los cinco planes

| Qué | Motivo |
|---|---|
| Dividir `crud.py`, `orchestrator.py`, `sql_reporter.py` y los generadores de `doc` | Es `/refactor`; mezclarlo con correcciones dificulta revisarlas |
| D-12: lectura consistente entre tablas | Cambia el modelo de conexiones del volcado y necesita un ADR. En 9.6.0 solo se documenta |
| Etiquetas git antiguas del traspaso | Ajeno a la auditoría |

## 7. Vuelta atrás

- **Librería**: la versión anterior sigue publicada; basta con fijarla.
- **Web**: volver a la imagen anterior. Ningún plan prevé migraciones de `config.db`; si apareciera una, se para y se consulta.
- Los datos que una carga o un volcado ya hayan escrito no se deshacen al volver atrás.
