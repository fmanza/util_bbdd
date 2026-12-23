# Listados con mucha información: PLAN + AUDIT_PLAN (web 3.15.0)

Marco común: [00_PLAN_GENERAL.md](00_PLAN_GENERAL.md).

# PLAN

## Objetivo

Que en cualquier pantalla con muchas tablas se encuentre una por texto o por letra, sin pintar cientos de filas y sin esconder ninguna.

## El mecanismo que ya existe

| Pieza | Qué hace |
|---|---|
| Índices del Markdown, en la librería | Una página por letra, partida en subpáginas de 200 (`doc/infrastructure/renderers/markdown/_site_pages.py:169`, `doc/infrastructure/renderers/shared/print_config_manager.py:106`). Agrupa en `a`-`z` sin tildes, `0-9` y `otros` (`doc/infrastructure/renderers/markdown/_slugs.py:46`) |
| Árbol del visor Markdown, en la web | Búsqueda por texto y, con más de 40 objetos, botones por letra (`features/runs/documentation/MarkdownViewer.tsx:151` y `features/runs/documentation/MarkdownViewer.tsx:167`) |
| `MasterDetail` | Búsqueda y páginas de 20, con detalle al lado (`features/runs/results/MasterDetail.tsx:27`). **Sin letras** |
| `DataTable` | Búsqueda, orden y páginas de 25 (`components/DataTable.tsx:126`) |

Dos detalles que condicionan el diseño:

- **Las letras no coinciden.** La web separa `Á` de `A` y cada dígito (`features/runs/documentation/markdownNav.ts:135`); la librería los junta.
- **La letra sola no basta.** En un esquema con prefijos (`MVG_*`, `COB_*`), casi todo cae en una o dos letras. El árbol actual pinta la letra entera (`features/runs/documentation/MarkdownViewer.tsx:184`). La librería lo resuelve con subpáginas; la web debe hacer lo mismo.

## Inventario

### Web: ya cubierto, no se toca

Diferencias, tablas y avisos del plan de migración, tablas del volcado (vista previa y resultado), grafos y todas las listas de administración, conexiones, motores, proyectos y ejecuciones. Usan `MasterDetail` o `DataTable`.

### Web: por cubrir

| ID | Pantalla | Qué lista | Hoy | Propuesta | Prioridad |
|---|---|---|---|---|---|
| V1 | Explorador, `features/explorer/ExplorerPage.tsx:164` | Todas las tablas, vistas y rutinas del esquema | Filtro por texto; pinta todas | Texto, letras y páginas | Alta |
| V2 | Resultado de consultas, `components/ResultTable.tsx:36` | Hasta 10 000 filas | Solo desplazamiento | `DataTable`: texto, orden, páginas y CSV. Sin letras: son datos, no nombres | Alta |
| V3 | Avisos de la vista previa del volcado, `features/runs/dump/DumpPreviewViewer.tsx:104` | Un aviso o más por tabla | Muestra 10; **el resto no se puede ver** | `DataTable` con filtro por código y CSV | Alta |
| V4 | Informe de migración, `features/runs/migrate/MigrationReportView.tsx:46`, `features/runs/migrate/MigrationReportView.tsx:62` y `features/runs/migrate/MigrationReportView.tsx:85` | Conflictos, objetos rechazados y vistas | Todo seguido | `DataTable` y CSV | Alta |
| V5 | Evolución de la comparación, `features/runs/compare/DiffEvolution.tsx:35` | Diferencias nuevas, resueltas y que siguen | Tres tablas completas | `DataTable` con filtro por estado y CSV | Media |
| V6 | «No comparado», `features/runs/compare/DiffViewer.tsx:79` | Un motivo por objeto | Caja con desplazamiento | `DataTable` | Media |
| V7 | Elección de tipos por columna, `features/runs/migrate/ColumnChoices.tsx:98` | Columnas con aviso | Texto; corta en 100 | Páginas en lugar del corte | Media |
| V8 | FK que no encajan, `features/runs/migrate/PlanViewer.tsx:36`; constraints del volcado, `features/runs/dump/DumpResultView.tsx:41` y `features/runs/dump/PendingConstraints.tsx:54` | Una por relación | Todo seguido | `DataTable` por encima de 10 | Media |
| V9 | Probar patrones, `features/runs/PatternPreview.tsx:30`; tablas de frontera, `features/runs/TableFilterSummary.tsx:42` | Nombres de tablas | Corta en 30 y dice cuántas faltan | Lista desplegable con texto, letras y páginas | Media |
| V10 | Artefactos, `features/runs/ArtifactBrowser.tsx:140` | Ficheros que no tienen sección propia | Todo seguido | Texto y páginas | Baja |

V3 a V10 están en `features/runs`, así que hoy incumplen la regla 2 del ADR-016 («ninguna vista pinta más de 100 elementos de golpe») cuando la lista es larga, o esconden elementos.

**No conviene** en el detalle de un objeto del explorador (`features/explorer/ObjectDetail.tsx:100`), las vistas de carga masiva ni la ficha de un motor: son listas cortas o se leen enteras.

### Salidas de la librería

| Salida | Qué tiene ya | Decisión |
|---|---|---|
| Documentación HTML, índice | Texto por tipo de objeto y páginas de 15 (`doc/templates/pages/index.html.j2:163`) | No se toca |
| Documentación HTML, colecciones | Texto, orden, páginas y descarga en CSV, TSV, XLSX y PDF (`doc/templates/pages/collection.html.j2:154`) | No se toca |
| Documentación Markdown | Letras y subpáginas | Es el modelo |
| Documentación Excel | Tablas de Excel, con filtro en cada columna (`doc/infrastructure/renderers/excel_generator.py:1176`) | No se toca |
| Comparación HTML | Texto y filtros por categoría, sin páginas (`comparar/reporters/templates/diff_report.html.j2:325` y `comparar/reporters/templates/diff_report.html.j2:551`) | No ahora: la web ya tiene su visor con páginas |
| Comparación y migración en Markdown | Un solo fichero, sin índice (`comparar/reporters/markdown_reporter.py:288`) | No ahora: para leer y versionar, el editor ya busca |
| Excel de comparación y de volcado | Cabecera fija, **sin filtro** | Autofiltro, en el [tema 4](04_EXCEL.md) |
| Word | Un documento o varias partes | No: Word ya busca |

## Historias

| ID | Historia |
|---|---|
| L1 | Regla única de letras, igual que `index_letter`, con los mismos casos de prueba que la librería |
| L2 | `LetterBar`: los botones de letra, sacados de `PageTree` |
| L3 | `NameList`: texto, letras (con más de 40) y páginas. La usan el visor Markdown y el explorador (V1) |
| L4 | `MasterDetail` acepta letras. Se activan donde se listan nombres de tabla: diferencias, plan de migración y grafos |
| L5 | V3, V4, V5, V6 y V8 pasan a `DataTable` |
| L6 | V2 pasa a `DataTable`, con CSV |
| L7 | V7, V9 y V10 |
| L8 | Regla en `resultRule.test.ts`: ningún visor recorta una lista sin dar acceso al resto. ADR-016 y ayuda en los dos idiomas |

## Fases

| Fase | Contenido | Puerta |
|---|---|---|
| F0 | Pruebas con 600 tablas por pantalla: hoy fallan por pintar de más o esconder | En rojo por ese motivo |
| F1 | L1, L2 y L3 | El visor Markdown se comporta igual, salvo L-2 |
| F2 | L4 y L5 | Pruebas en verde |
| F3 | L6 y L7 | Pruebas en verde |
| F4 | L8, revisión visual, AUDIT_CODE y publicación | Tu confirmación |

## Criterios de aceptación

- Con 600 tablas, ninguna pantalla de la lista pinta más de 100 elementos.
- Todo elemento es alcanzable por texto o pasando páginas. Ningún «y N más» sin salida.
- Con 600 nombres que empiezan igual, la letra se reparte en páginas.
- Teclado y lector de pantalla: cada botón de letra dice si está activo, y el recuento se anuncia.
- `Á`, `a` y `A` caen en la misma letra, como en la librería.

## Pruebas

- Vitest: las piezas comunes y cada pantalla con 0, 1, 40, 41 y 600 elementos.
- Las que ya cubren el visor Markdown, sin cambiar lo que comprueban.
- E2E: buscar una tabla en el explorador y ver el último aviso del volcado.

## Reparto y compatibilidad

- **Librería**: nada. **Web**: todo. Sin cambios de API ni de contrato.
- MINOR. Los enlaces a páginas del visor Markdown siguen valiendo: la letra no va en la URL.

# AUDIT_PLAN

## Contraste con el código

| Afirmación | Resultado |
|---|---|
| Los Excel de la librería no llevan filtro | **Falso en parte, corregido**: los de documentación sí; faltan los de comparación y volcado |
| Basta con copiar el mecanismo de letras | **Corregido**: sin páginas no sirve con prefijos comunes |
| Hace falta un índice por letra en la documentación HTML | **Descartado**: ya tiene texto y páginas |
| El explorador no busca | **Falso, corregido**: busca, pero pinta todo |
| Los resultados de consultas necesitan letras | **Descartado**: son filas de datos |

## Riesgos

| Tipo | Riesgo | Mitigación |
|---|---|---|
| Funcional | Cambiar las letras del visor Markdown sorprende a quien lo usa | Solo afecta a tildes y dígitos; se dice en las notas |
| Técnico | `ResultTable` admite columnas con el mismo nombre | La clave es la posición, no el nombre |
| Rendimiento | Buscar en 10 000 filas a cada tecla | Se mide en F3. Si se nota, te lo consulto |
| Rendimiento | Pintar menos elementos debería ir más rápido | No se promete: se mide en V1 y V2 y se te enseña |
| Accesibilidad | Muchos botones de letra seguidos | Grupo con nombre, como hoy en `PageTree` |

## Simplificaciones aplicadas

- Sin dependencias nuevas ni virtualización.
- Tres piezas comunes (`LetterBar`, `NameList` y las dos que ya existen), no una por pantalla.

## Decisiones

| ID | Decisión | Recomendación |
|---|---|---|
| L-1 | Diez pantallas o solo las cuatro de prioridad alta | **Las diez**: una vez hechas las piezas, cada una es pequeña |
| L-2 | Igualar las letras del visor a la librería | **Sí** |
| E-2 | CSV en los resultados de consultas | **Sí** (ver [tema 4](04_EXCEL.md)) |

## Veredicto: GO

Sin condiciones técnicas. Es solo web y no depende de los otros temas.
