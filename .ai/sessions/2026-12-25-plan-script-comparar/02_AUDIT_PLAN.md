# AUDIT_PLAN

Plan: [01_PLAN.md](01_PLAN.md).

**Resultado: GO_CONDICIONAL**. El plan es viable. Todas las decisiones están aprobadas. Se puede implementar cuando
esté fusionada la 10.5.0 (objetos no visibles en `comparar`) y los hallazgos se hayan comprobado otra vez sobre ella.

## Estado de la aprobación

- **2026-12-25**: el usuario aprueba las opciones recomendadas, antes de ver el plan. Lo comunica la sesión de la auditoría.
  Puede cambiar cualquiera al leerlo.
- **D-5 (META-6)**: aprobada aparte por el usuario en esta sesión, porque toca `metadata/` y `migrate`. El commit 2 se hace.
- **IMPLEMENT** empieza cuando la sesión de la auditoría avise de que la 10.5.0 está en `develop`: rama sobre
  `develop` y hallazgos comprobados otra vez. La 10.2.0, la 10.3.0 y la 10.4.0 ya están publicadas.
- **Publicación**: la sesión de la auditoría comunica que el usuario la autoriza cuando el bloque esté listo: IMPLEMENT
  terminado, revisión independiente aprobada y todas las comprobaciones correctas, también en los motores reales. Hasta
  entonces, solo commits locales. Antes de subir nada se confirma con el usuario en esta sesión. La web no entra.
- **10.7.0 compartida con el bloque 5** (`migrate`), por decisión del usuario que comunica la sesión de la auditoría. PR propia
  a `develop` cuando exista el tag `v10.6.0`. Con las dos fusionadas, esta sesión cierra la versión: suite completa con los
  dos cambios juntos, un solo bloque `[10.7.0]` en el `CHANGELOG`, PR a `main`, tag y release.

## Decisiones

| Id | Decisión | Recomiendo | Alternativa y consecuencia |
|---|---|---|---|
| D-1 | **CMP-03**: qué schema escribe el script de SQL Server | El del destino: `[dbo].f`. El script vale aunque los dos schemas se llamen distinto | El del origen: el script crearía los objetos en otro schema, o fallaría si no existe |
| D-2 | **CMP-02 y CMP-03**: cómo se modifican vistas y rutinas en SQL Server | `CREATE OR ALTER`: si algo falla no se pierde el objeto, y se conservan sus permisos. Exige SQL Server 2016 SP1 | Seguir con `DROP` + `CREATE`: vale en 2016 sin SP1, pero cualquier error deja la base sin la vista |
| D-3 | **CMP-05**: entornos cuyos schemas se llaman distinto (`dev_comun` y `pro_comun`) | Mostrar esas FK como diferencia: apuntan a tablas distintas. Quien compare así verá diferencias nuevas y deberá revisar el script | No mostrarlas: habría que dar una equivalencia de schemas, que es una función nueva |
| D-4 | **Ampliar con CMP-06 y CMP-11** | Sí: están en las mismas funciones. Sin CMP-11, un texto acabado en `\` vuelve a abrir CMP-01 | Solo los cinco: CMP-01 quedaría a medias |
| D-5 | **Ampliar con META-6** (textos en los CHECK de MySQL 8) | Sí: sin él, el script sigue fallando en MySQL y la tabla pierde el CHECK. Toca `metadata/` y `migrate` | Dejarlo para el bloque 6: CMP-01 no quedaría cerrado en MySQL |
| D-7 | **Versión** | 10.7.0, a confirmar al cerrar: hay campos públicos nuevos y cambian resultados. La 10.5.0 y la 10.6.0 están reservadas | Un PATCH: no corresponde según SemVer, porque se añade API |
| D-8 | **Repositorio público** | No subir la rama ni estos documentos hasta tenerlo corregido; fusionar y publicar el mismo día | Subirlos antes: los fallos quedarían a la vista sin versión que los corrija |

## Cambios de comportamiento

| Caso | Hallazgo | Qué notará el usuario |
|---|---|---|
| DEFAULT, CHECK, calculadas o índices con un texto que contiene el nombre del schema | CMP-01 | Diferencias que antes no salían |
| SQL Server | CMP-03 | El script lleva el schema destino en vistas, rutinas y expresiones. Los informes también lo muestran en DEFAULT, CHECK y calculadas |
| SQL Server: vistas y rutinas modificadas | CMP-02, CMP-03 | `CREATE OR ALTER` en vez de `DROP` + `CREATE` |
| Oracle frente a otro motor | CMP-04 | `NUMBER(10,2)` pasa a ser distinto de un entero y deja de serlo de `NUMERIC(10,2)`. `NUMBER` sin precisión también es distinto de un entero |
| FK a otro schema | CMP-05 | Diferencias nuevas. Aplicar el script en Oracle exige el permiso `REFERENCES` sobre la otra tabla |
| MySQL 8 | META-6 | Los textos salen sin barras (`_utf8mb4'a'`) también en la documentación. `migrate` traduce algún CHECK con apóstrofos que antes omitía |

## Riesgos

| Riesgo | Qué lo limita |
|---|---|
| La documentación de una base MySQL cambia entera una vez, porque cambia el texto de sus CHECK | Va al `CHANGELOG`. Solo afecta a expresiones con textos |
| Una consulta más por lado, para leer las FK del catálogo | Va en la misma lectura por lotes, una por schema. **Sin medir** en esquemas grandes: hacerlo antes de cerrar |
| Diffs guardados o creados a mano, sin los campos nuevos | Son opcionales. `FORMAT_VERSION` no cambia |
| Conflictos con el bloque 3 | Zonas del apartado 1 del plan. Se parte de `develop` con la 10.5.0 ya fusionada |

## Qué se ha comprobado

Con un prototipo sobre la 10.2.0 (`6b821946`), en una copia fuera del repositorio:

| Comprobación | Resultado |
|---|---|
| Casos de los seis motores: aplicar el script y volver a comparar | Sin diferencias, salvo los límites documentados en la guía |
| Unitarias de `comparar`, `metadata` y `migrate` | 4098 pasan y 1 falla: la que exige `DROP` + `CREATE` en SQL Server |
| `test_comparar_roundtrip.py`, por motor | Todas pasan: MySQL 8, MariaDB 7, PostgreSQL 9, Oracle 8 y SQL Server 9 (con `test_comparar_prefetch_engines.py`) |
| Unitarias de `migrate`, repetidas con la forma final de META-6 | 3155 pasan |

La primera pasada de las unitarias no valía: `tests/conftest.py` usa siempre el `src/` de su propio árbol y estaba probando el
código sin cambios. Se repitió con las pruebas dentro de la copia.

**Sin probar**: Oracle 11, SQL Server 2016 a 2019 y Azure, MySQL 5.7, PostgreSQL 18, HSQLDB, una base de SQL Server que
distinga mayúsculas, un schema con `]` en el nombre, la suite completa y `util_bbdd_web` con esta versión.
