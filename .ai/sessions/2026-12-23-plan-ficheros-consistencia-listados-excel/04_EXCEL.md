# Descargas de Excel que faltan: PLAN + AUDIT_PLAN (util_bbdd 9.11.0, web 3.16.0)

Marco común: [00_PLAN_GENERAL.md](00_PLAN_GENERAL.md).

# PLAN

## Objetivo

Dar en Excel lo que hoy solo se ve en pantalla o en JSON y se suele repasar entre varias personas.

## Lo que ya hay

| Resultado | Descarga |
|---|---|
| Documentación | Excel completo, con filtros. Además, cada colección del HTML se descarga en XLSX (`doc/templates/pages/collection.html.j2:154`) |
| Comparación | Excel con nueve hojas (`comparar/reporters/excel_reporter.py:81`) |
| Volcado terminado | `volcado.xlsx`: tres hojas fijas y hasta cinco opcionales (`dump/reporters.py:172`) |
| Auditoría en CSV de `bulk` | `auditoria.xlsx`, solo en la librería (`audit/exporters.py:74`) |
| Avisos del plan de migración y tablas del volcado | CSV en la web (`features/runs/migrate/PlanSections.tsx:240`, `features/runs/dump/DumpTables.tsx:146` y `features/runs/dump/DumpTables.tsx:286`) |
| Filas apartadas en carga y volcado | `rechazos.csv` |

## Propuestas

| ID | Resultado | Hojas | Volumen | Utilidad | Decisión |
|---|---|---|---|---|---|
| X1 | **Plan de migración** | Resumen, Tablas, Columnas (tipo de origen y de destino), Avisos (con código y propuestas), Vistas, Rutinas | Una fila por columna. El ADR-016 cita un plan real con 1 258 avisos | Alta: es lo que se reparte para revisar. Hoy solo hay texto y Markdown (`migrate/reporters/markdown.py:11`) | **Entra** |
| X2 | **Comprobación y aplicación de la migración** | Resumen, Conflictos, Objetos rechazados, Vistas, FK que no encajan | Bajo | Alta: lista de tareas para corregir | **Entra** |
| X3 | **Vista previa del volcado** | Resumen, Orden de carga, Avisos, Columnas que no se copian u obligatorias sin origen | Una fila por tabla | Media: se aprueba antes de escribir. El CSV de hoy no lleva los avisos | **Entra** |
| X4 | **Hoja de comentarios** en el Excel de comparación | Objeto, columna, comentario en origen y en destino | Una fila por diferencia | Alta y barata: hoy solo da el número (`comparar/reporters/excel_reporter.py:197`). El Markdown sí los detalla (`comparar/reporters/markdown_reporter.py:255`) | **Entra** |
| X5 | **Autofiltro** en los Excel de comparación y volcado | Las hojas que ya hay | — | Alta y barata | **Entra** |
| X6 | Resultado de consultas SQL | Una hoja | Hasta 10 000 filas; textos cortados a 2 000 caracteres (`backend/app/integrations/util_bbdd/sql.py:47`) | Media | **CSV**, en el tema 3 |
| X7 | Evolución de la comparación | Nuevas, resueltas y que siguen | Bajo | Baja: la calcula la web (`backend/app/domain/runs/diff.py:161`), no la librería | **CSV**, en el tema 3 |
| X8 | Inventario del explorador | — | — | Ya lo da la documentación en Excel | **No**: duplicado |
| X9 | Auditoría y ejecuciones de la web | Una hoja | Alto: se pagina en el servidor | Media | **No ahora**: hay que decidir quién puede y con qué tope |
| X10 | Carga masiva | — | — | Hay `rechazos.csv` y la auditoría | **No** |

## Historias

### Librería

| ID | Historia |
|---|---|
| E1 | Escritor común de hojas en `_core/`: cabecera, ancho, fila fija y autofiltro. Siempre sobre `SafeWorkbook` (`_core/export_safety.py:92`), que neutraliza fórmulas |
| E2 | X1: función pública en `migrate/reporters/`, junto a las de texto y Markdown |
| E3 | X2: igual, a partir de `TargetCheck` y `ExecutionResult` (`migrate/ir/models.py:416` y `migrate/ir/models.py:372`) |
| E4 | X3: a partir de `DumpPlan` (`dump/_models.py:552`), con filas por tabla opcionales |
| E5 | X4 y X5 en los generadores actuales |
| E6 | Textos en español e inglés, documentación de la API y ejemplo |

### Web

| ID | Historia |
|---|---|
| E7 | Los trabajos guardan el libro en `outputs/excel/`: plan, comprobación o aplicación y vista previa. Se llama desde `integrations/util_bbdd/` |
| E8 | Descarga en la cabecera de cada resultado y regla en `features/runs/results/promotedArtifacts.ts:32` |
| E9 | Idioma del informe, ayuda en los dos idiomas y ADR-016 |

Si falla el Excel, la ejecución **no** falla: queda como aviso. El resultado principal ya está guardado.

## Fases

| Fase | Contenido | Puerta |
|---|---|---|
| F0 | Dorados de los Excel actuales y tiempo y memoria de un plan grande sin Excel | Referencia guardada |
| F1 | E1 y E5 | Las hojas actuales no cambian, salvo el filtro y la hoja nueva |
| F2 | E2, E3 y E4 | Pruebas en verde |
| F3 | E6, medida, AUDIT_CODE y publicación de la 9.11.0 | **Te enseño lo que añade a cada ejecución** y confirmas |
| F4 | E7, E8 y E9. Web 3.16.0 | Suites, E2E y tu confirmación |

**Medida**: tiempo y memoria del plan con y sin Excel, con 600 tablas. Si el coste no compensa, la alternativa es generarlo solo cuando se pida.

## Criterios de aceptación

- Los números del Excel coinciden con los de la pantalla.
- Un valor que empieza por `=`, `+`, `-` o `@` no se ejecuta como fórmula.
- Ningún libro lleva contraseñas, cadenas de conexión ni valores de filas en los errores.
- Las hojas nuevas van al final: las que ya hay no cambian de posición.
- Se abre en Excel y en LibreOffice sin avisos de reparación.

## Pruebas

- Librería: contenido de cada hoja, plan vacío, texto muy largo, fórmulas y los dos idiomas.
- Web: el fichero existe, se descarga con el permiso de la ejecución y no aparece dos veces.
- E2E: descargar el Excel de un plan.

## Compatibilidad

- MINOR en los dos lados. Funciones nuevas y nada retirado.
- Las ejecuciones anteriores no tendrán el Excel nuevo. No se regeneran.

# AUDIT_PLAN

## Contraste con el código

| Afirmación | Resultado |
|---|---|
| Falta Excel en la documentación HTML | **Falso, corregido**: cada colección ya se descarga en XLSX |
| Falta filtro en todos los Excel | **Falso en parte, corregido**: solo en comparación y volcado |
| El plan de migración no tiene Excel | **Confirmado**: `migrate/reporters/` solo tiene texto y Markdown |
| El Excel de comparación pierde los comentarios | **Confirmado**: solo el recuento |
| Los libros se pueden escribir por partes para gastar menos memoria | **Falso**: `SafeWorkbook` rechaza `write_only`. Por eso se mide |
| X6 en Excel es trivial | **Corregido**: la web recibe los textos ya cortados. El CSV debe avisarlo |

## Riesgos

| Tipo | Riesgo | Mitigación |
|---|---|---|
| Seguridad | Fórmulas dentro de nombres o comentarios | `SafeWorkbook`, con prueba en cada libro nuevo |
| Seguridad | Los mensajes de error de X2 podrían llevar valores | Se usan los ya saneados que muestra la pantalla |
| Seguridad | X6 facilita sacar datos | Solo baja lo que el usuario ya ve; no crea acceso nuevo |
| Rendimiento | Más tiempo y memoria en cada plan y vista previa | Medida en F3 y decisión tuya |
| Funcional | Excel limita cada celda a 32 767 caracteres | Se corta y se indica |
| Mantenimiento | Otro generador más | Escritor común (E1). Los actuales no se reescriben |

## Simplificaciones aplicadas

- Sin SQL dentro del Excel: ya hay un script descargable.
- Sin gráficos, macros ni plantillas en los libros nuevos.
- Tres propuestas descartadas por duplicadas o prematuras.

## Decisiones

| ID | Decisión | Recomendación |
|---|---|---|
| E-1 | Qué Excel entran | **X1, X2, X3 y X4**. Si quieres menos, X1 y X4 son los de más valor |
| E-2 | Resultados de consultas | **CSV** con el tema 3 |
| E-3 | Autofiltro en comparación y volcado | **Sí** |

## Veredicto: GO_CONDICIONAL

Condiciones: tu respuesta a E-1 y ver la medida de F3 antes de publicar.
