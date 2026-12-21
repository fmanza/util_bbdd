# PLAN + AUDIT_PLAN — Contradicciones de tipos de R-0 (9.3.0)

## 0. Estado de partida (verificado el 2026-12-21)

- Se regeneró la matriz de R-0 con el código actual (`MATRIZ_actual.md`, `matriz_sondas_actual.csv`, generadas por
  `../2026-12-20-r0-inventario-tipos/scripts_r0/gen_matriz.py`). Frente a la del inventario solo cambian las filas
  de C-1 y C-3, corregidas en 9.2.1. **Las otras 20 contradicciones y los 4 defectos de § 3.3 siguen vivos.**
- Cambio respecto al plan de la ola 16:
  - D-3 decía «`v2` las reproduce y se corrigen después, cada una como `fix:`».
  - Corregirlas **antes** de R-1 cumple el mismo principio, porque el refactor sigue sin cambiar comportamiento.
  - Además deja a la puerta v1 = v2 una referencia sin errores conocidos, como ya se hizo con C-1 y C-3.
- **Restricciones**:
  - Las elecciones (`type_choices`) son API pública y la web guarda `type_overrides` validados contra ellas. **No se
    quita ninguna clave ni alternativa; solo se añaden.**
  - Cambiar el tipo por defecto de una clave sí está permitido: los `type_overrides` guardados siguen siendo válidos.
  - La web (`backend/app/integrations/util_bbdd/`) consume `proposals` y `TypeChoice` de forma genérica.
  - Por ADR-006, la web no cambia hasta que se publique 9.3.0.

## 1. Alcance por olas

Cada ola es un commit `fix(migrate): …` con sus tests unitarios, la matriz regenerada y una entrada del CHANGELOG:
«Corregido», más «Cambios de comportamiento» cuando cambia el DDL.

### Ola 1 — DDL inválido o pérdida de datos (sin decisión de diseño)

| ID | Qué pasa hoy | Arreglo |
|---|---|---|
| C-5 | Oracle `NUMBER(1..2,0)` → SQL Server `TINYINT` (0–255): un negativo falla al cargar | `SMALLINT` por defecto y `TINYINT` como alternativa, igual que desde MariaDB |
| C-6 | SQL Server `DATETIME` → MariaDB `DATETIME` (sin fracciones): se pierden los ms sin aviso | `DATETIME(3)` |
| C-7a | SQL Server `DATETIME2(7)` → Oracle `TIMESTAMP` (6): trunca un dígito que Oracle admite | `TIMESTAMP(7)` (Oracle admite 9) |
| C-9 | `VARCHAR2(n)` de Oracle y `VARCHAR(n)` de SQL Server → MariaDB `VARCHAR(n)` sin límite. PostgreSQL compara con 65535 (bytes), pero el límite real en utf8mb4 son caracteres | Un límite en caracteres según el charset: por encima, `TEXT`/`MEDIUMTEXT`/`LONGTEXT` y WARNING, en los tres orígenes. **Antes**: medir el límite real en MariaDB 11.4 y MySQL 8.4 (paso S-0) |
| C-10 | Oracle `RAW(n>8000)` (`EXTENDED`) y PostgreSQL `BIT VARYING` → SQL Server `VARBINARY(n)` sin límite: DDL inválido | Límite común de 8000 → `VARBINARY(MAX)` y aviso, como desde MariaDB |
| C-16 | Tipo desconocido desde Oracle → MariaDB `TEXT` (64 KB, trunca) | `LONGTEXT`, como desde SQL Server y PostgreSQL |
| D-a (§ 3.3) | `CHAR(n>255)` y `BINARY(n>255)` → MariaDB: DDL inválido | `VARCHAR(n)` / `VARBINARY(n)` (o la familia `TEXT`/`BLOB` si C-9 lo exige) y WARNING |
| D-b (§ 3.3) | PostgreSQL `CHARACTER(n>4000)` → SQL Server `NCHAR(n)`: DDL inválido | `NVARCHAR(MAX)` y WARNING |
| D-c (§ 3.3) | PostgreSQL `OID` (32 bits sin signo) → SQL Server `INT`: desborda por encima de 2^31 − 1 | `BIGINT` |
| D-d (§ 3.3) | Dorado `mariadb_migrate_ir.json`/`mysql_migrate_ir.json` sin el `TYPE_CHOICE_AVAILABLE` del `ENUM` (9.2.0) | Comprobar contra el banco y regenerar si procede (solo test) |

### Ola 2 — Avisos y mensajes (el DDL no cambia, salvo C-21, que es solo textual)

| ID | Arreglo |
|---|---|
| C-4a | Aviso WARNING cuando el `NUMERIC` sin precisión de PostgreSQL pasa a `numeric_fallback` (hoy trunca a 10 decimales **sin aviso**) y cuando `DECIMAL` sin precisión de MariaDB, SQL Server u Oracle pasa a `(18,0)`. El valor por defecto no cambia (ver D-2) |
| C-8 | El mismo WARNING para el texto variable > 4000 hacia SQL Server (`NVARCHAR(MAX)`) desde Oracle y MariaDB que desde PostgreSQL |
| C-11a | Booleano hacia Oracle: mismo nivel (INFO) desde PostgreSQL, y el comentario «`'Y'/'N'`» se corrige a «`'1'/'0'`», que es lo que escribe la carga |
| C-13 | XML: mismo nivel en los tres orígenes; se quita la propuesta «`JSON` — MariaDB 10.2+» para un XML (es una `proposal` del aviso, no una alternativa de `type_choices`) |
| C-18 | Mensajes calculados con el tipo final (no «mapeado a NVARCHAR2» cuando sale `NCLOB`) y un solo aviso por decisión en el desbordamiento hacia Oracle |
| C-20 | `JSON` y `JSONB` de PostgreSQL → MariaDB con el mismo nivel |
| C-21 | Coma flotante de 8 bytes → SQL Server: `FLOAT(53)` sin aviso desde los tres orígenes (`FLOAT` = `FLOAT(53)`) |
| C-22 | `TYPE_CHOICE_AVAILABLE.proposals[0]` = tipo emitido (MariaDB `DATETIME(n>0)` → Oracle `TIMESTAMP(n)`) |

### Ola 3 — Decisiones de diseño (cambian DDL por defecto o añaden elecciones)

| ID | Opción recomendada | Alternativa |
|---|---|---|
| C-2 | Instante UTC (Oracle `TIMESTAMP WITH LOCAL TIME ZONE`) → PostgreSQL `TIMESTAMPTZ` (como el `TIMESTAMP` de MariaDB); SQL Server `DATETIME2` con alternativa `DATETIMEOFFSET`; MariaDB `TIMESTAMP` | Dejarlo y documentarlo |
| C-7b | Propagar la precisión fraccionaria (`fractional_precision`, acotada a `_MAX_FSP`) en todos los pares; hoy casi siempre ensancha a 6 | Solo C-7a (ola 1) |
| C-11b | Alternativa `CHAR(1)` también para `TINYINT(1)` de MariaDB → Oracle | — |
| C-12 | UUID de MariaDB → Oracle con la misma elección que PostgreSQL y SQL Server (`CHAR(36)` / `RAW(16)`), y `proposals` también en el mapa de SQL Server | — |
| C-14 | Oracle → MariaDB: la cláusula `CHARACTER SET` usa el `charset` del planificador, que hoy se guarda y nunca se lee. Con el valor por defecto (`utf8mb4`) el DDL no cambia | Quitar la cláusula |
| C-17 | Clave de elección también para el `CHARACTER VARYING` sin longitud de PostgreSQL; `NCLOB` para todo texto nacional de SQL Server que no cabe (hoy `NVARCHAR(MAX)` → `CLOB`) | — |
| C-15 | **No se toca**: `int_display_width` es una opción del planificador para Oracle → MariaDB; aplicarla a los demás orígenes solo cambia el DDL de forma cosmética. Se documenta como justificada | Aplicarla a todos |
| C-19 | **No se toca**: no hay una representación canónica de bits sin perder algo (`RAW` frente a `CHAR` frente a `BIT`). Se documenta y se deja para R-1 (`CanonicalType`) | Elegir una ahora |
| C-4b | **No se toca** el valor por defecto de `number_fallback` (`DOUBLE`): cambiarlo altera el DDL de todo `NUMBER` sin precisión de Oracle. La ola 2 añade el aviso | `DECIMAL(65,30)` / `NUMERIC` exactos por defecto |

## 2. Verificación

- **S-0 (antes de la ola 1)**: crear en MariaDB 11.4 y MySQL 8.4 del banco, en modo estricto, `VARCHAR(n)`, `CHAR(256)`
  y `BINARY(256)` con utf8mb4 para fijar los límites reales de C-9 y D-a. En SQL Server, `VARBINARY(8001)` y
  `NCHAR(4001)`.
- **Unitarios** por cada ID: el transformer emite el tipo, el aviso y las `proposals` esperados; `type_choices` no
  pierde claves ni alternativas (test nuevo que compare con la lista de 9.2.1).
- Dorados:
  - `tests/fixtures/migrate_type_maps.json` y su test `test_type_maps_reference.py`, regenerados solo donde cambia un
    mapa;
  - IR dorados de `tests/integration/metadata/characterization/`.
  - Cada diferencia de dorado debe corresponder a un ID de este plan.
- Matriz regenerada tras cada ola; el diff solo puede tocar las filas de sus IDs.
- **Integración** en `tests/integration/test_migrate_types_e2e.py`, con el DDL ejecutado en motores reales:
  - C-5: negativo de Oracle en SQL Server;
  - C-6: ms de SQL Server en MariaDB;
  - C-9 y D-a: texto y char largos en MariaDB;
  - C-10 y D-b: binario y char largos en SQL Server;
  - C-16: Oracle → MariaDB con más de 64 KB.
- Al cerrar: suite completa, ruff, mypy, `zensical build --strict`, integración `migrate` en los 5 motores.

## 3. AUDIT_PLAN

| Riesgo | Prob. | Impacto | Mitigación |
|---|---|---|---|
| Un `type_override` guardado en la web deja de validar | Baja | Alto | Regla: solo añadir claves y alternativas; test que lo garantiza |
| El cambio de DDL por defecto (C-5, C-6, C-9, C-16, ola 3) sorprende a quien regenera un plan | Media | Medio | CHANGELOG «Cambios de comportamiento» con el antes y el después por par; todos amplían rango o precisión, ninguno la reduce |
| C-9 con un límite mal medido convierte en `TEXT` columnas que cabían, o deja DDL inválido | Media | Medio | S-0 en el banco antes de codificar; frontera probada (n y n+1) |
| Avisos duplicados o reordenados (C-18) rompen comparaciones de `MigrationPlan` serializado | Media | Bajo | Tests de la lista completa de avisos de los pares afectados |
| La web muestra un texto de aviso distinto | Alta | Bajo | Los códigos de aviso no cambian; solo el nivel y el texto en C-8, C-11a, C-13, C-18, C-20 |
| Mezcla con TY-11 (R-1..R-3) | Baja | Medio | R-1 empieza después de esta sesión; los IDs que no se tocan (C-15, C-19, C-4b) se anotan en el inventario como entrada de R-1 |

**Simplificación posible**: si quieres menos alcance para 9.3.0, las olas 1 y 2 son independientes de la 3, que puede
quedar para después de R-1.

**Veredicto AUDIT_PLAN**: GO_CONDICIONAL, pendiente de D-1 a D-3.

## 4. Decisiones para el usuario

| ID | Pregunta | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Alcance para 9.3.0 | a) olas 1, 2 y 3 (con C-15, C-19 y C-4b documentadas como no tocadas); b) olas 1 y 2; la 3 después de R-1 | **a)**: la ola 3 solo añade elecciones o corrige el tipo por defecto donde hay pérdida de información (C-2), y la puerta de R-3 se beneficia de partir sin contradicciones |
| D-2 | `number_fallback` por defecto (C-4b) | a) se mantiene `DOUBLE` y se añade el aviso (ola 2); b) se cambia a un decimal exacto | **a)**: cambia el DDL de todo `NUMBER` sin precisión de Oracle; `number_fallback` ya permite elegirlo |
| D-3 | Orden | a) ola 1 → ola 2 → ola 3, un commit por ola; b) un único commit | **a)**: cada ola se puede revisar y revertir por separado |
