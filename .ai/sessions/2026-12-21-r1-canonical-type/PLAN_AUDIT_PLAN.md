# R-1 de TY-11 · `CanonicalType`, capacidades por motor y la puerta de equivalencia

`/refactor`. Sin cambios funcionales: no cambia el DDL, los avisos, `type_choices` ni la huella de ningún plan. Va en
9.3.0 sin entrada propia en el CHANGELOG, salvo D-4.

## PLAN

### Objetivo

Preparar el motor de tipos v2 (TY-11) sin tocar el camino actual (v1: 12 mapas `type_map_*` y 12 transformers por
par). R-1 tiene dos partes; la primera va antes:

1. **La puerta de equivalencia sobre v1** (huecos G-1 a G-4 de R-0 § 5). Son instantáneas de lo que produce hoy la
   migración. R-3 comparará v2 con ellas. Sin la puerta, R-2 y R-3 no tienen contra qué comprobarse, y un refactor de
   unas 5400 líneas quedaría sin red.
2. **El modelo canónico y las capacidades**, código nuevo y privado que v1 no usa:
   - `CanonicalType`: qué es un tipo, independiente del motor;
   - `TypeCapabilities`: qué admite cada motor destino, por versión y opciones.

### Parte 1 · Puerta de equivalencia (`test(migrate):`)

Fixtures en `tests/fixtures/migrate_gate/`, generadas desde v1. Se regeneran con `UTIL_BBDD_UPDATE_GATE=1`, como los
dorados de IR con `UTIL_BBDD_UPDATE_GOLDEN`, y siempre con orden estable (claves ordenadas, listas en orden de salida).

| Hueco | Test | Qué fija |
|---|---|---|
| G-1 | `test_gate_ir.py` | IR de los 5 dorados (`metadata_golden/*_migrate_ir.json`) → `MigrationPlanner` con el extractor sustituido (técnica del prototipo `reproduce_ir_ddl.py` de R-0) → los 20 pares. Compara el DDL de tablas, índices y FK con el dorado, sin BD. Las rutinas de Oracle se excluyen, porque su orden en el dorado no es el del extractor |
| G-3 (IR) | mismo test + `ir_plans.json` | Por par: la lista **completa** de avisos en orden (`code`, `category`, `severity`, `message`, `proposals`, `source_type`, `target_type`) y `fingerprint()`. El dorado de IR solo guarda `code:tabla:columna` |
| G-2 + G-3 (sondas) | `test_gate_probes.py` + `probes.json` | Una tabla de sondas por motor origen, con los conceptos y longitudes de R-0 § B (100/1500/5000/20000, fracciones 0/3/6-7, sin longitud, `MAX`, etc.), planificada hacia los 4 destinos y MySQL. Se repite con cada juego de opciones: por defecto, `oracle_max_string_size` 4000/32767, `oracle_length_semantics="BYTE"`, los 4 `number_fallback`, los 3 `numeric_fallback`, `charset="latin1"` e `int_display_width`. Fija `emit_statements()`, avisos completos y `fingerprint()` |
| G-4 | `test_gate_type_choices.py` + `type_choices.json` | `type_choices()` de los 12 pares y MySQL (todos los campos de `TypeChoice`), con `oracle_max_string_size` ∈ {`None`, 4000, 32767} y `target_version` ∈ {`None`, la de cada `requires` y la anterior}. Incluye `choice_for` de las claves con parámetros (`TINYINT(1)`, `RAW(16)`, `NVARCHAR(MAX)`, `NVARCHAR(>2000)`, `CHARACTER VARYING(MAX)`), los códigos de error de `resolve_overrides` para entradas inválidas y `number_fallback_choices`/`numeric_fallback_choices` |

- Los helpers comunes (reconstruir el IR, sustituir el extractor, la lista de sondas) van en
  `tests/unit/migrate/_gate.py`. Salen de los scripts de R-0, que no se tocan.
- Tamaño esperado: unos 2 MB de JSON entre las tres fixtures. Si `type_choices.json` pasa de 1 MB, las combinaciones
  que dan el mismo resultado se guardan una vez y se referencian.

### Parte 2 · `CanonicalType` y `TypeCapabilities` (`refactor(migrate):`)

Paquete privado `src/util_bbdd/migrate/_types/`. No es un paquete de primer nivel, así que no cambia el diagrama de
capas.

- **`canonical.py`**:
  - `TypeKind` (`StrEnum`), con los conceptos de R-0 § 2 agrupados: booleano; entero (1/2/3/4/8 bytes); decimal;
    coma flotante (4/8); moneda; texto; binario; bits; fecha; fecha y hora; hora; intervalo año-mes y día-segundo;
    año; UUID; JSON; XML; `ENUM`; `SET`; espacial; red; `ROWID`; desconocido.
  - `CanonicalType`: `dataclass(frozen=True, slots=True)` con `kind`, `length` (y si es ilimitado), `length_unit`
    (`CHAR`/`BYTE`), `national`, `fixed`, `precision`, `scale`, `fsp`, `time_zone` (`none`/`offset`/`local`),
    `unsigned`, `display_width`, `values` (`ENUM`/`SET`), `binary_json` y `source_type` (texto original, para los
    mensajes).
  - `__post_init__` valida las combinaciones (p. ej. `fsp` solo en tipos temporales; `unsigned` solo en enteros).
- **`capabilities.py`**:
  - `TypeCapabilities` (frozen) y `type_capabilities(engine, *, version=None, max_string_size=None,
    length_semantics=None, charset=None)`.
  - Reúne lo que hoy está repartido (R-0 § 4):
    - texto variable, nacional y fijo en línea;
    - binario en línea;
    - `MAX_STRING_SIZE`;
    - bytes por carácter según `charset`;
    - límite por fila;
    - fracciones máximas;
    - decimal máximo;
    - enteros sin signo;
    - longitud de identificadores;
    - tipo de hora sí/no;
    - tipos por versión (`JSON`, `BOOLEAN`, `UUID`).
  - MySQL comparte familia con MariaDB y se distingue por versión y tipos disponibles: `UUID` no existe, y `JSON`
    desde 5.7.
- **v1 no se modifica** (D-2). Un test compara cada capacidad con la constante de v1 de la que sale, para que no
  diverjan hasta R-3:
  - `_oracle_strings.py`, `_mariadb_limits.py` y `_sqlserver_limits.py`;
  - `_MAX_FSP` de `type_choices.py` y `_FRACTIONAL_TARGETS` de `_base_transformer.py`;
  - `identifier_rules.py` y `unsigned_ints.py`;
  - los `requires` de `type_choices.py`.
- **Especificación ejecutable para R-2**: un test con una tabla concepto → `CanonicalType` esperado. Cubre al menos
  una sonda por concepto de R-0 § B; los lectores de R-2 tendrán que cumplirla.

### Rutas afectadas

| Ruta | Cambio |
|---|---|
| `tests/unit/migrate/_gate.py`, `test_gate_ir.py`, `test_gate_probes.py`, `test_gate_type_choices.py` | Nuevos |
| `tests/fixtures/migrate_gate/{ir_plans,probes,type_choices}.json` | Nuevos (generados desde v1) |
| `src/util_bbdd/migrate/_types/{__init__,canonical,capabilities}.py` | Nuevos, privados |
| `tests/unit/migrate/types/test_canonical.py`, `test_capabilities.py`, `test_concepts_spec.py` | Nuevos |
| `src/util_bbdd/migrate/transformers/postgresql_to_mariadb.py` y una entrada de mapa | Solo si D-4 = a |

### Componentes implicados

`MigrationPlanner` (`plan`, `emit_statements`, `fingerprint`, `type_choices`, `number_fallback_choices`,
`numeric_fallback_choices`), `_compat/type_choices.py` (`choice_for`, `resolve_overrides`), extractores (solo
sustituidos en los tests), los 12 transformers y sus mapas, y las constantes de límites de R-0 § 4.

### Riesgos de regresión

Ninguno en el código público: la parte 1 solo añade tests y la parte 2, módulos que nadie importa. El riesgo está en
la puerta misma:

- una instantánea mal tomada (no determinista, o incompleta) daría a R-3 una falsa seguridad;
- una puerta demasiado rígida obligaría a regenerar por cambios de texto legítimos.

## AUDIT_PLAN

### Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Alcance de R-1 | a) Puerta (G-1 a G-4) + `CanonicalType` + `TypeCapabilities`, en dos commits; b) solo el modelo, y la puerta en R-2 | **a)**: R-0 lo pide así y R-2 ya necesita comprobarse contra algo |
| D-2 | Constantes de v1 | a) v1 no se toca; un test fija que las capacidades coinciden con sus constantes, y v1 pasa a leerlas en R-3; b) v1 lee ya de `TypeCapabilities` (sin cambio de salida, con más diff ahora) | **a)**: R-1 queda como «solo código nuevo», según el plan de la ola 16 |
| D-3 | Ubicación y nombres | a) `migrate/_types/`, privado, con `CanonicalType` y `TypeCapabilities`; b) público | **a)**: `EngineCapabilities` ya es público con otro significado (`core/capabilities.py`); nada de TY-11 debe ser API hasta R-4 |
| D-4 | `BIT(n > 64)` de PostgreSQL → MariaDB/MySQL da DDL inválido (MariaDB admite hasta 64; hallazgo de la ola 1) | a) `fix(migrate):` aparte antes de la puerta: `CHAR(n)`/`VARCHAR(n)` con la cadena de bits y aviso, como Oracle; se mide en el banco y se añade un caso a la fidelidad de volcado; b) dejarlo para R-3, dentro de C-19 | **a)**: es DDL inválido, como la ola 1, y así la puerta nace sin el defecto (lección de C-1/C-3 en R-0) |

### Riesgos funcionales

| Riesgo | Prob. | Impacto | Mitigación |
|---|---|---|---|
| La puerta fija defectos de v1 que no conocemos, y v2 tendría que copiarlos | Media | Medio | Es lo buscado: R-3 debe ser equivalente. Un defecto que aparezca se corrige con su `fix:` y se regenera la puerta en ese commit, como en las olas de R-0 |
| Las sondas no cubren un tipo que solo aparece con datos reales (R-0 § 5: `XMLTYPE`, `GEOMETRY`, `MONEY`…) | Media | Medio | Las sondas incluyen esos tipos explícitamente. Los dorados de IR se mantienen como segunda red, con el banco |
| `CanonicalType` se diseña antes que sus lectores y luego no encaja | Media | Bajo | Es privado y nadie lo usa hasta R-2. La especificación concepto → tipo canónico se escribe con las sondas reales; R-2 puede ajustarla en su commit |

### Riesgos técnicos

- **Determinismo**:
  - orden de las tablas, columnas y avisos, y de los diccionarios del IR;
  - las fixtures se generan dos veces seguidas y deben salir idénticas;
  - el test lo comprueba al generar.
- **Rigidez**: los mensajes de aviso están en español y cualquier cambio de texto rompe la puerta. Es intencionado (la
  web los muestra), pero cada cambio legítimo exige regenerar con `UTIL_BBDD_UPDATE_GATE=1` y revisar el diff contra
  un ID, como con los dorados.
- **Tiempo de la suite**: estimado en menos de 5 s más (planes en memoria, sin BD). Se medirá; si pasa de 10 s, las
  sondas se agrupan en menos planes.
- **Tamaño del repositorio**: unos 2 MB de JSON. Es aceptable, porque los dorados actuales suman 4060 líneas solo en
  `migrate_type_maps.json`; se deduplica si hace falta (§ Parte 1).
- **Sustituir extractores en los tests** depende de nombres internos del planificador (`planner_module.*Extractor`).
  Se encapsula en `_gate.py` y el test falla con un mensaje claro si un nombre cambia.

### Riesgos de seguridad

- **Sin SQL ni conexiones**: la puerta trabaja en memoria con IR reconstruido.
- **Fixtures**: solo nombres de tablas de prueba y tipos. Los dorados de IR de los que salen ya están en el
  repositorio y no llevan credenciales; las URLs del banco no se escriben.
- **D-4 = a**: el DDL nuevo usa el mismo escape de identificadores; no hay literales de usuario.

### Simplificaciones posibles

- Reutilizar el código de los scripts de R-0 (`reproduce_ir_ddl.py`, sondas de `gen_matriz.py`), copiándolo a
  `tests/unit/migrate/_gate.py`, en lugar de escribirlo de nuevo.
- G-2 y G-3 comparten instantánea: un único plan por (origen, destino, opciones) da DDL, avisos y huella a la vez.
- `test_type_choices_compat.py` (9.2.1) se mantiene: protege a la web frente a quitar opciones; G-4 protege frente a
  cualquier cambio.

### Commits previstos

1. `fix(migrate): BIT(n > 64) de PostgreSQL a MariaDB/MySQL` (solo si D-4 = a; con su CHANGELOG).
2. `test(migrate): puerta de equivalencia de tipos (G-1 a G-4 de R-0)`.
3. `refactor(migrate): CanonicalType y TypeCapabilities (R-1 de TY-11)`.
4. `docs(ai): cierre de la sesión de R-1`.

Cada uno con ruff, mypy y la suite; el 1 también con integración contra el banco.

### Veredicto AUDIT_PLAN

**GO_CONDICIONAL**: el plan es ejecutable con las recomendaciones de D-1 a D-4. No se implementa nada hasta la
aprobación.
