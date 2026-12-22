# Informe de auditoría: módulo `bulk`

- **Fecha**: 2026-12-22
- **Versiones**: util_bbdd 9.4.0 (`c60a3899`), util_bbdd_web 3.8.1 (`d64695a`)
- **Alcance**: `src/util_bbdd/bulk/` (51 ficheros, 13 225 líneas) y la carga de ficheros de la web. Solo lectura: no se ha cambiado código.

**Cómo leer el estado de cada hallazgo**

- **Ejecutado**: reproducido en contenedores desechables (PostgreSQL 17, MariaDB 11.4, MySQL 8.4, SQL Server 2022, Oracle Free 23).
- **Lectura**: deducido del código, sin reproducir.

## 1. Conclusión

La carga es rápida y tiene buenas defensas (topes de ficheros, huella, recuento posterior). Los problemas están en **los valores**:

1. **B-13 (crítica, web)**: los CSV y Excel se leen dejando que pandas adivine los tipos. `01234` se guarda como `1234`, sin aviso.
2. **B-12 (alta)**: un UPDATE sobre una tabla con clave IDENTITY falla en cuanto se usa la vía de respaldo; en la web basta con una columna DECIMAL.
3. **B-1 y B-2 (altas)**: microsegundos y horas cambiados sin aviso.

## 2. Últimos cambios

- **Librería 9.1.0**: carga por bloques en paralelo (`03a2b759`), OPENJSON con `pymssql`, COPY binario.
- **9.3.0**: INSERT de Oracle con tuplas (`2cdc7da9`), driver `mssql_python` (`7201b0b4`), PK de fecha en SQL Server (`669a8ebc`) y correcciones de Oracle 11 (`d95b9f71`, `361eb678`).
- **Web 3.8.1** (`94ea5ba`): respuesta 409 en altas simultáneas y aviso de memoria (`memory_warning`) solo en UPDATE y DELETE.
- La vuelta a `executemany` cuando una columna no es exacta para OPENJSON (vía de 9.1.0) es la que activa B-1 y B-12 en SQL Server.

## 3. Hallazgos

| ID | Severidad | Estado | Se nota | Hallazgo |
|---|---|---|---|---|
| B-13 | **Crítica** (web) | Ejecutado | No | CSV y Excel: pandas cambia los valores al leer |
| B-12 | Alta | Ejecutado | Error | UPDATE de respaldo: la clave primaria entra en el `SET` |
| B-1 | Alta | Ejecutado | No | SQL Server: microsegundos perdidos según el resto de columnas |
| B-2 | Alta | Ejecutado | No | Fecha con zona hacia columna sin zona: se guarda la hora local |
| B-8 | Alta | Ejecutado | Error | «Apartar filas» no aparta varios errores habituales |
| B-9 | Media | Ejecutado | No | La sincronización de la PK reutiliza identificadores |
| B-4 | Media | Ejecutado | No | El recorte de espacios se aplica en INSERT pero no en DELETE |
| B-6 | Media | Ejecutado | No | Claves `a` y `A`: el resultado depende de la vía usada |
| B-5 | Baja | Ejecutado | No | Nanosegundos truncados sin aviso |
| B-3 | Baja | Ejecutado | Error | JSON con `NaN`: error claro en los tres motores probados |
| B-10 | Media | Lectura | — | Triggers desactivados en paralelo sin diario de recuperación |
| B-11 | Baja | Lectura | — | `reflect_table` separa el nombre por el primer punto |

### B-13. La lectura del fichero cambia los datos (web)

- **Dónde**: `backend/app/domain/uploads/files.py`, líneas 393-398, 492 y 499 y 541-542. `read_csv` y `read_excel` se llaman sin `dtype` ni `keep_default_na`.
- **Prueba** con el código real de la web:

| En el fichero | Columna destino | Se guarda |
|---|---|---|
| `01234`, `007` | VARCHAR | `1234`, `7` |
| `NA`, `null`, `None` | VARCHAR | NULL |
| `True`, `False` | VARCHAR | `1`, `0` |
| `9007199254740993`, con otra fila vacía | BIGINT | `9007199254740992` |
| `123456789012345678.91` | DECIMAL | `123456789012345680.00` |
| `8001`, con otra fila vacía | VARCHAR (SQL Server) | `8001.0` |
| `5`, con otra fila vacía | INTEGER (PostgreSQL) | Error: `invalid input syntax for type integer: "5.0"` |

- **Impacto**: códigos postales, cuentas, teléfonos e importes grandes alterados. Ni la vista previa ni `docs/guides/carga.md` lo advierten. Parquet no tiene el problema.
- **Propuesta**: leer todo como texto (`dtype=str`, `keep_default_na=False`) y convertir según el tipo de la columna destino, que la web ya conoce por la reflexión. El texto que cuenta como NULL debería ser una opción del formulario.
- **Alternativa mínima**: avisar en la vista previa de las columnas cuyo tipo inferido no coincide con el del destino.

### B-12. La clave primaria en el `SET`

- **Dónde**: `crud.py`. `blocks()` (1604-1609) añade el alias de la clave al registro sin quitar la columna original, y la sentencia (1645-1652) solo declara las columnas que se actualizan.
- **Causa comprobada**: al ejecutar, SQLAlchemy añade al `SET` cualquier parámetro que se llame como una columna. Con la clave en el registro sale `SET id=?, n=?`; sin ella, `SET n=?`.

| Motor | Resultado |
|---|---|
| SQL Server, IDENTITY | Error 8102 |
| PostgreSQL, `GENERATED ALWAYS` | Error: «can only be updated to DEFAULT» |
| Oracle, `GENERATED ALWAYS` | ORA-32796 con las opciones por defecto (siempre usa esta vía) |
| `BY DEFAULT` y MySQL | Funciona |

- **Cuándo ocurre**: SQL Server entra en esta vía si alguna columna no es exacta para OPENJSON (`varbinary`, o `float` hacia DECIMAL). Un CSV con decimales produce `float`.
- **Prueba con la web**: CSV `id,precio`, clave IDENTITY y precio DECIMAL. La vista previa indica 2 coincidencias y ningún aviso; al aplicar, error 8102 y 0 filas.
- **Propuesta**: quitar la columna original del registro al crear el alias. Es un cambio pequeño y además reduce los datos enviados.

### B-1 y B-2. Fechas y horas

- **B-1**: con `pymssql`, `DATETIME2` es exacta por OPENJSON (`.123456`), pero queda en `.123000` si otra columna obliga a `executemany`. El CHANGELOG de 9.1.0 y `docs/guides/drivers.md:307` explican que pymssql recorta por esa vía, pero ni la carga ni la vista previa avisan. Propuesta: enviar las fechas como texto ISO también en esa vía; las que llegan como texto se guardan bien.
- **B-2**: `2026-…T10:20:30+02:00` hacia una columna sin zona guarda `10:20:30` en los cuatro motores. Hacia `TIMESTAMP` de MySQL o MariaDB, que representa un instante, el valor queda dos horas desplazado. `dump` tiene `timezone_policy`; `bulk`, no. Propuesta: la misma opción y un aviso en la vista previa.

### B-8. «Apartar filas» se detiene con errores normales

| Motor | Aparta | No aparta (falla toda la carga) |
|---|---|---|
| PostgreSQL | Los 7 casos probados | — |
| MySQL y MariaDB | El resto de los probados | Fecha no válida (1292), CHECK (3819 y 4025) |
| SQL Server con `pymssql` | CHECK y NOT NULL | Texto demasiado largo (2628), fecha no válida (241), texto en un entero (245), desborde decimal (8115) y de `smallint` (220) |

- La librería documenta solo el texto demasiado largo (`docs/api/bulk_crud.md`). La guía de la web promete apartar «las que el destino no admita» (`carga.md:45`).
- **Causa**: solo se aíslan `IntegrityError` y `DataError`, y esos drivers clasifican estos errores de otra forma.
- **Propuesta**: decidir también por el número de error del motor.

### B-9. Sincronización de la clave

- Con identificadores usados hasta el 11 y borrados los mayores de 5, tras sincronizar el siguiente es el 6 en los cuatro motores. Si otra tabla o sistema guarda los antiguos, se mezclan.
- En SQL Server, una tabla nueva o truncada y vacía queda en 0: la siguiente fila recibe el id 0 (`_support/pk_sync.py:214-216`). Afecta sobre todo al volcado (D-20).
- La web lo activa por defecto en INSERT. **Propuesta**: no retroceder nunca y no tocar las tablas vacías.

### B-4 y B-6. Claves con espacios o mayúsculas

- **B-4**: `strip_strings=True` recorta en INSERT, pero no en DELETE: se inserta `a` a partir de `"  a"` y el borrado con el mismo fichero no encuentra nada. En UPDATE, una clave que en la base tiene espacios no casa. Contradice `docs/api/bulk_crud.md:75`, que incluye DELETE y el SQL generado. La guía de la web no menciona el recorte.
- **B-6**: si el destino no distingue mayúsculas y el fichero trae `a` y `A`, por conjuntos se aplica la primera y fila a fila la última, que además cambia la clave a `A` (por B-12).

### Descartado

El SQL generado en modo seco reproduce bien barras, griego, chino, comillas, `%`, `:x` y JSON en los cuatro motores.

## 4. Rendimiento

SQL Server local, 10 000 filas:

| Datos | Filas por segundo | Vía |
|---|---|---|
| Con el tipo correcto | 66 000 | OPENJSON |
| `float` hacia DECIMAL o fecha como texto (lo que da un CSV) | 13 000-14 000 | `executemany` |
| Con una columna `time` | 11 000 | `executemany` |

**Convertir los valores al tipo del destino (B-13) corrige los datos y además hace las cargas CSV unas 5 veces más rápidas en SQL Server.** Es la mejora con más valor del módulo.

Otras oportunidades, por lectura y sin medir:

- La tabla temporal del UPDATE se crea en cada lote.
- El UPDATE construye un `dict` por fila, cuando el INSERT ya evita ese coste.
- La web lee el fichero otra vez solo para contar las filas.

## 5. Seguridad

- **Bien resuelto**: topes contra ficheros bomba (gzip, xlsx, Parquet), SHA-256 del fichero, huella de la estructura, confirmación con filas y alias, y rechazos que neutralizan fórmulas (`audit/rejects.py`).
- **W-1 (media, lectura)**: la protección contra dos escrituras a la vez busca por proyecto y alias (`domain/runs/targets.py:44`), no por base real. `carga.md:118` promete «el mismo destino».
- **B-10 (lectura)**: en paralelo, los triggers se desactivan sin diario. Si el proceso muere, quedan así; `dump` sí tiene ese diario. Además, `ENABLE TRIGGER ALL` activa los que ya estaban desactivados (comprobado en `dump`, D-5; comparten `_support/dialect.py:21`).

## 6. Deuda técnica

- `crud.py` tiene 2 239 líneas y `parallel_loader.py`, 1 188.
- Cinco funciones superan la complejidad 10.
- 23 `except Exception` y 17 `noqa`, las cifras más altas de los cinco módulos.
- Hay tres vías de escritura en SQL Server con conversiones distintas (OPENJSON, `executemany`, tabla temporal). B-1, B-6 y B-12 nacen de esas diferencias. Una prueba que compare las tres con los mismos datos evitaría repetirlas.

## 7. Orden de trabajo propuesto

| Orden | Qué | Por qué |
|---|---|---|
| 1 | B-13 | Datos alterados sin aviso; mejora también la velocidad |
| 2 | B-12 | Cambio pequeño; hoy bloquea UPDATE normales |
| 3 | B-1 y B-2 | Fechas incorrectas sin aviso |
| 4 | B-9 y D-20 | Mismo fichero |
| 5 | B-8, o corregir la guía | Promesa que no se cumple |
| 6 | B-4, B-6, B-10 | Coherencia y recuperación |
| 7 | Rendimiento del UPDATE y división de `crud.py` | Medir antes |

## 8. Pendiente de verificar

- B-10 y B-11: solo lectura.
- `preview.py`, `parallel_planner.py`, `session.py`, `retry.py`, `persistence.py` y `secondary_indexes.py` no se han leído enteros.
- SQL Server se probó solo con `pymssql`, no con `pyodbc` ni `mssql_python`.
- No se ha ejecutado la suite de pruebas del proyecto.

## Fuentes

- [SQL Server: DBCC CHECKIDENT](https://learn.microsoft.com/es-es/sql/t-sql/database-console-commands/dbcc-checkident-transact-sql)
