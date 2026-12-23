# PLAN general: ficheros grandes, lectura consistente, listados y Excel

- **Fecha**: 2026-12-23
- **Petición**: en [00_REQUEST.md](00_REQUEST.md)
- **Estado**: **aprobado** por el usuario el 2026-12-23 («Apruebo todo»), con todas las recomendaciones de § 5. En IMPLEMENT el tema 1.

Rutas: las que empiezan por `dump/`, `bulk/`, `doc/`… son de `util_bbdd/src/util_bbdd/`. Las que empiezan por `features/` o `components/` son de `util_bbdd_web/frontend/src/`.

## 1. Temas, orden y versiones

| Orden | Tema | util_bbdd | util_bbdd_web | Documento | Veredicto |
|---|---|---|---|---|---|
| 1 | Dividir los ficheros grandes | 9.9.2 | — | [01](01_DIVISION_FICHEROS.md) | GO_CONDICIONAL |
| 2 | Lectura consistente en el volcado | 9.10.0 | 3.14.0 | [02](02_LECTURA_CONSISTENTE.md) y [borrador de ADR](02_ADR_BORRADOR_lectura_consistente.md) | GO_CONDICIONAL |
| 3 | Listados grandes: búsqueda y letras | — | 3.15.0 | [03](03_LISTADOS.md) | GO |
| 4 | Excel que faltan | 9.11.0 | 3.16.0 | [04](04_EXCEL.md) | GO_CONDICIONAL |

Los números son la propuesta de hoy. Si antes sale una corrección urgente, se desplazan.

## 2. Por qué este orden

```mermaid
flowchart LR
  A["1 · División (9.9.2)"] -->|"mismo fichero: orchestrator.py"| B["2 · Consistencia (9.10.0 / 3.14.0)"]
  C["3 · Listados (3.15.0)"] -->|"tablas y botones comunes"| D["4 · Excel (9.11.0 / 3.16.0)"]
```

- **1 antes que 2**: los dos tocan `dump/orchestrator.py`. Mover primero deja la revisión del segundo limpia.
- **3 es independiente**: solo web. Se puede adelantar si interesa verlo antes.
- **3 antes que 4**: el tema 4 coloca sus botones en pantallas que el 3 cambia.

## 3. Qué va en la librería y qué en la web

| Tema | Librería | Web, y por qué |
|---|---|---|
| 1 | Todo | Nada. La recoge al adoptar la 9.10.0 |
| 2 | Cómo se obtiene la foto, avisos del plan, errores y resultado | La opción en el formulario, los textos y la ayuda |
| 3 | Nada: sus salidas ya buscan y paginan | Todo: son pantallas |
| 4 | Generar los libros | Llamar, guardar como artefacto y ofrecer la descarga |

## 4. Fases comunes

| Fase | Contenido | Puerta |
|---|---|---|
| F0 | Pruebas de partida y, si toca rendimiento, medidas | Lo que se quiere cambiar queda demostrado |
| F1… | Historias, una por commit | Sus pruebas y la suite completa en verde |
| Fn-1 | AUDIT_CODE y publicación de la librería | Cero hallazgos altos y tu confirmación |
| Fn | Web: adoptar, guías y publicación | Suites, contrato OpenAPI y E2E en verde, y tu confirmación |

Reglas: rama por tema desde `develop`; textos en español e inglés; sin dependencias nuevas; toda medida de rendimiento se te enseña antes de decidir.

## 5. Decisiones (aprobadas el 2026-12-23, todas con la recomendación)

Están todas aquí. El detalle, en cada documento.

| ID | Decisión | Recomendación |
|---|---|---|
| G-1 | «Cada módulo una única versión» no encaja: el tema 1 toca cinco módulos y el 4, tres. ¿Una versión por **tema**? | **Sí** |
| G-2 | ¿Se respeta el orden 1-2-3-4 o se adelanta el 3, que es solo web? | **1-2-3-4**, el que pediste |
| F-1 | ¿Qué ficheros se dividen? | **Siete**: `_rewrites`, `orchestrator`, `sql_reporter`, `html_generator`, `comparator`, `crud` y `word_generator`. Los otros seis, no |
| F-2 | ¿Se pueden adaptar pruebas en la división? | **Solo rutas de importación**, nunca lo que comprueban |
| C-1 | ¿La lectura consistente es opcional o por defecto? | **Opcional**, apagada por defecto |
| C-2 | Si el motor no puede garantizarla, ¿error o seguir con un aviso? | **Error** antes de tocar el destino |
| C-3 | **Rendimiento**: con la opción activa, en MySQL, MariaDB, SQL Server, Oracle y SQLite las tablas se leerían de una en una. ¿Lo aceptas? | **Sí**, y te enseño la medida antes de publicar |
| C-4 | **Rendimiento**: en Oracle se puede conservar el paralelo con `AS OF SCN`, pero exige el permiso `FLASHBACK` y reescribir las consultas. ¿Entra? | **No ahora**; solo si la medida lo justifica |
| C-5 | **Rendimiento**: la copia dentro del servidor no se usaría con esta opción. ¿Lo aceptas? | **Sí** |
| L-1 | ¿Se cambian las diez pantallas de la lista o solo las prioritarias? | **Las diez**: comparten piezas |
| L-2 | El visor Markdown agrupa las letras de otro modo que la librería (tildes y dígitos). ¿Se iguala? | **Sí**, a la regla de la librería |
| E-1 | ¿Qué Excel entran? | **Cuatro**: plan de migración, comprobación y aplicación de la migración, vista previa del volcado y hoja de comentarios en la comparación |
| E-2 | Resultados de consultas SQL: ¿CSV, Excel o nada? | **CSV**, dentro del tema 3 |
| E-3 | ¿Se añade autofiltro a los Excel de comparación y volcado? | **Sí** |

## 6. Fuera de estos planes

| Qué | Motivo |
|---|---|
| Oracle RAC | Indicación tuya |
| Unificar código repetido al dividir | Mezclaría movimiento con cambio |
| Activar opciones en las bases de origen (`ALLOW_SNAPSHOT_ISOLATION`…) | Es decisión de su administrador; la librería solo dice qué falta |
| Exportar la auditoría de la web | Pide una consulta nueva y decidir quién puede; ver [04](04_EXCEL.md) |

## 7. Vuelta atrás

- **Librería**: fijar la versión anterior.
- **Web**: volver a la imagen anterior. Ningún tema prevé migraciones de `config.db`; si apareciera una, se para y se consulta.
- **Tema 2**: además, basta con no activar la opción.
