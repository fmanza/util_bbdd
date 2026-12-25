# AUDIT_PLAN

Plan: [01_PLAN.md](01_PLAN.md).

**Resultado: GO_CONDICIONAL**. El plan es viable. Se puede implementar cuando las versiones 10.2.0 y 10.3.0 estén
publicadas.

## Estado de la aprobación

- **2026-12-25**: el usuario aprueba las opciones recomendadas, antes de ver el plan. Lo comunica la sesión de la auditoría.
  Puede cambiar cualquiera al leerlo.
- **D-4 (COR-06)**: aprobada aparte por el usuario en esta sesión, porque su causa es otra. El commit 3 se hace.
- **IMPLEMENT** empieza cuando existan los tags de la 10.2.0 y la 10.3.0: rama sobre `develop` y hallazgos comprobados otra vez.
- **Publicación**: la sesión de la auditoría comunica que el usuario la autoriza cuando el bloque esté listo: IMPLEMENT
  terminado, revisión independiente aprobada y todas las comprobaciones correctas. Hasta entonces, solo commits locales. Antes
  de subir nada se confirma con el usuario en esta sesión.

## Decisiones

| Id | Decisión | Recomiendo | Alternativa y consecuencia |
|---|---|---|---|
| D-1 | **META-1**: qué hacer si el usuario de SQL Server no puede leer las definiciones | Seguir, poner `<expresión>` donde falte el dato y avisar en `migrate` y `comparar` | Dar error: más estricto, pero un usuario de solo lectura ya no podría documentar ni comparar |
| D-2 | **DC-1**: qué extensiones se quitan de `fichero_salida` | Solo `.docx`, `.xlsx`, `.html` y `.md`. `informe.txt` crearía la carpeta `informe.txt` | No quitar ninguna: más simple, pero `informe.docx` crearía la carpeta `informe.docx` |
| D-3 | **DC-2**: la primera comparación con una documentación anterior a esta versión | Avisar de que las sobrecargas no se pueden comparar esa vez | No hacer nada: saldrían todas como «modificadas» una vez, sin haber cambiado |
| D-4 | **COR-06**: incluir en este bloque que un LOB ilegible dé error en vez de `""` | Sí: es un dato falso y el cambio es pequeño. A cambio, una sola fila ilegible hace fallar la consulta entera | Dejarlo para otro bloque: seguiría sin distinguirse un documento vacío de uno que no se pudo leer |
| D-5 | **Ampliaciones** con la misma causa: índices filtrados, vistas y rutinas en `comparar`, `F` y `f`, `%s` y META-10 | Incluirlas: están en las mismas funciones. La de `%s` es obligatoria, porque sin ella el arreglo de COR-02 estropea un caso que hoy funciona | Solo los cinco hallazgos y `%s`: `comparar` seguiría dando diferencias falsas en vistas e índices |
| D-6 | **Versión** | 10.4.0: no cambia la API, pero sí resultados y nombres de carpeta. Mismo criterio que la 10.1.0 y la 10.2.0 | 10.3.1: quien actualice no esperará cambios de comportamiento |
| D-7 | **Repositorio público** | No subir la rama ni estos documentos hasta tenerlo todo corregido; fusionar y publicar el mismo día | Subirlos antes: los fallos quedarían a la vista sin versión que los corrija |

## Cambios de comportamiento

| Caso | Hallazgo | Qué notará el usuario |
|---|---|---|
| MariaDB: consultas con `%` | COR-02 | Dan el resultado correcto. Quien haya comparado con el texto `%Y-%m` verá otro valor |
| MariaDB sync: `%%` escrito a mano junto a parámetros | COR-02 | Llega como `%%`; en MariaDB async y en MySQL se convierte en `%`. Hay que escribir un solo `%` |
| Oracle: LOB que no se puede leer | COR-06 | `DatabaseOperationError` en vez de `""` |
| Nombre de base o `fichero_salida` con un punto | DC-1 | Otra carpeta: `informe v1.2` en vez de `informe v1`. Los nombres sin punto no cambian |
| Rutinas sobrecargadas en `catalog.json` | DC-2 | Pasan a tener firmas y `hash` |
| SQL Server sin `VIEW DEFINITION` | META-1 | Aparece `<expresión>`, y `migrate` y `comparar` dan avisos nuevos |
| SQL Server sin `VIEW DEFINITION`, documentación con una anterior | META-1 | Las tablas afectadas pueden salir como modificadas una vez |
| SQL Server: DEFAULT enlazado con `sp_bindefault` | META-1 | Aparece `<expresión>` incluso para un administrador. Hoy se pierde sin aviso |

Los usuarios con todos los permisos solo notan en SQL Server el último caso y el tipo correcto de META-10.

## Riesgos

| Riesgo | Qué lo limita |
|---|---|
| El DDL con `<expresión>` no se puede ejecutar | Es lo que se busca: hoy se ejecuta y crea una tabla distinta, salvo si hay un CHECK, que deja una línea `None` |
| `<expresión>` se cuela en un script de `comparar` | Una prueba recorre el script y exige que solo aparezca en comentarios. **Esta parte no tiene prototipo** |
| Con COR-06, consultas que hoy terminan empiezan a fallar | Solo si un LOB no se puede leer. Aviso destacado en el CHANGELOG |
| `is_computed`, `has_filter` y `default_object_id` no visibles en alguna versión | Probado en SQL Server 2022. Existen desde la 2008, pero no se han probado versiones anteriores |
| Conflictos al integrar con la 10.2.0 | Solo en ejecutores y en `comparar/reporters`. Se parte de `develop` con las dos versiones ya fusionadas |

## Efecto en `util_bbdd_web`

Revisado en solo lectura. No necesita cambios obligatorios.

- COR-01, COR-02 y DC-1 no le afectan: solo usa la parte sync, ejecuta el SQL por otro camino y fija el nombre de salida.
- DC-2 mejora su documentación comparada con la anterior.
- META-1 mejora explorador, migración, comparación y documentación con usuarios de solo lectura.
- Recomendable: su visor traduce `DEFINITION_UNAVAILABLE` como «ninguno de los dos lados da su definición», que ya no será
  exacto. Está en `frontend/src/i18n/{es,en}/features.json:1518`.

## Seguridad

- COR-02 no cambia cómo se envían los valores: siguen yendo aparte del SQL, por el driver.
- La marca es un texto fijo. Se ha comprobado que sale escapada en Markdown.

## Simplificaciones aplicadas

- Sin parámetros, clases ni códigos de error nuevos. Se reutilizan `UNKNOWN_EXPRESSION`, `DEFINITION_UNAVAILABLE`,
  `maybe_await` y `commented()`.
- `migrate` no se toca.
- Se descarta consultar los permisos con `HAS_PERMS_BY_NAME`: diría que falta un permiso, pero no qué dato falta.

## Orden y vuelta atrás

Ocho commits, cada uno con sus pruebas en verde. Los commits 1 a 5 son independientes. El 7 depende del 6, porque usa la marca:
para revertir el 6 hay que revertir antes el 7.

## Qué se ha probado

Prototipos en una copia fuera del repositorio, sin tocar `src/` ni `tests/`.

| Parte | Resultado |
|---|---|
| COR-01, COR-02, DC-1, DC-2 | Funcionan en los motores reales. En COR-02, 12 de 13 consultas dan lo correcto en los cuatro caminos |
| META-1 en catálogo, DDL, `migrate` y documentación Markdown | Funciona en SQL Server 2022; el catálogo, en sync y async |
| META-1 en `comparar`: columnas y CHECK | Funciona: sin diferencias falsas entre las dos lecturas |
| 754 pruebas actuales de los módulos afectados (751 pasan) | Fallan 3: las dos de COR-02 y la que obliga a usar un método estático en DC-1 |

## Sin probar

- COR-06, META-10, el aviso de D-3 y la parte de `comparar` sobre índices, vistas, rutinas y script: el fallo está confirmado,
  pero el arreglo no tiene prototipo.
- La suite completa y la documentación en Word, Excel y HTML con la marca en SQL Server.
- Los permisos de solo lectura en MySQL y HSQLDB. En MariaDB, PostgreSQL y Oracle los DEFAULT, calculadas, CHECK e índices se
  leen bien sin permisos extra.
