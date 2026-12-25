# AUDIT_PLAN

Plan: [01_PLAN.md](01_PLAN.md).

**Resultado: GO_CONDICIONAL.** El arreglo funciona en un prototipo, sustituido por la implementación, en los cuatro motores
afectados. Condiciones: que decidas D-1 a D-4 y que la 10.4.0 esté en `develop`.

## Decisiones

| Id | Decisión | Recomiendo | Alternativa y consecuencia |
|---|---|---|---|
| D-1 | **Alcance en `comparar`** | Rutinas, tablas, vistas y FK. Es la misma causa, y un `DROP TABLE` falso es peor que un `DROP PROCEDURE` | Solo rutinas, como en el encargo. Cambio menor, pero el `DROP TABLE` falso sigue |
| D-2 | **Qué hacer con lo dudoso** | Sacarlo de las diferencias y listarlo en `not_compared` | Dejarlo como diferencia y comentar solo su `DROP`. Se ve más, pero el informe sigue diciendo «eliminado» de algo que existe |
| D-3 | **`doc` y `migrate`** | Dejarlos en la entrega 6E, que ya incluye META-8 y META-13 y usaría `schema_visibility` | Hacerlo aquí. Se corrige antes, pero toca otros módulos y hay que quitarlo del plan del bloque 6 |
| D-4 | **Cuándo sale** | Justo después de la 10.4.0, como 10.5.0: es pequeño y evita un `DROP` falso. Los bloques 4, 5 y 6 suben un número | Después del bloque 4. No se renumera nada, pero el fallo dura una versión más. Los dos tocan `comparator.py`, así que no pueden ir a la vez |

## Riesgo principal: diferencias reales que pasan a ser dudosas

Un usuario de Oracle con `SELECT` concedido tabla a tabla, algo habitual, no puede demostrar que lo ve todo. Hoy `comparar` le dice «tabla añadida» o
«eliminada» y a menudo acierta. Con el arreglo, esos nombres van a `not_compared`. Es lo correcto, porque no se puede saber, pero cambia lo que ve.

- **Qué lo limita**: los nombres siguen saliendo en el informe y en la cabecera del script, y las tablas comunes se comparan igual.
- **Cómo se evita**: con `SELECT ANY TABLE` o, desde Oracle 23, `SELECT ANY TABLE ON SCHEMA`. En SQL Server basta `SELECT` sobre el schema y, para
  rutinas, `VIEW DEFINITION`.
- Irá destacado en «Cambios de comportamiento» del CHANGELOG.

## Lo que la revisión cambió en el plan

| Problema encontrado | Cambio |
|---|---|
| `HAS_PERMS_BY_NAME` sobre un objeto oculto da 0, igual que si no existe | Se pregunta por el schema, no objeto a objeto |
| Con permiso en el schema y `DENY` en un procedimiento, seguía saliendo su `DROP` | Se buscan los `DENY` sobre objetos que no se ven, también los heredados de un rol |
| `information_schema` de MySQL no incluye los privilegios que vienen de un rol | Se usa `SHOW GRANTS` |
| Deducir las FK ocultas por la tabla que falta no sirve si apunta a otro schema | Se leen del catálogo: SQL Server y Oracle dan la FK, pero no su destino |
| Reutilizar `ROUTINES_UNAVAILABLE` no permite nombrar los objetos ni vale para tablas | Código propio |

## Otros riesgos

| Riesgo | Qué lo limita |
|---|---|
| Un `DENY` en cualquier objeto oculto de la base deja incompletos todos los schemas | No se puede saber en qué schema está. Se equivoca hacia avisar, no hacia borrar |
| `SHOW GRANTS` con un formato no previsto | No se reconoce y la lista se da por incompleta |
| Un `SchemaDiff` guardado con el código nuevo no lo lee una versión anterior | Ya pasó al añadir otros códigos. Se anota en el CHANGELOG |

**Seguridad**: el nombre del schema va siempre como parámetro. Los avisos llevan nombres de objetos que el otro usuario sí ve, igual que hoy.

**Compatibilidad**: no se quita ni se renombra nada público. **Vuelta atrás**: el commit 3 es independiente; el 2 depende del 1.

## Probado con el prototipo

- Mismo schema con dos usuarios: 0 diferencias y ningún `DROP` en SQL Server, MariaDB, MySQL y Oracle.
- Dueño contra dueño en SQL Server, MariaDB y MySQL: las diferencias reales siguen saliendo.
- 6715 pruebas unitarias de `comparar`, `metadata`, `bulk`, `dump`, `migrate`, arquitectura e idiomas, todas bien.
- Las 9 de integración del bloque 3 sobre SQL Server sin `VIEW DEFINITION`, `ruff` en `src/` y `mypy` en los tres ficheros principales.

## Sin probar

- El resto de la suite y de las pruebas de integración, y la documentación con Zensical.
- Oracle 11, Azure SQL, otras versiones de MySQL y MariaDB, y HSQLDB.
- `REVOKE` parcial de MySQL y los comodines de `SHOW GRANTS`: escritos, sin prueba.
- La FK oculta con nombre generado por el motor: escrita, sin prueba.
- Lo que escribe `doc`: he comprobado los recuentos que recibe (0) y he leído el texto que usa, pero no he generado el documento.
