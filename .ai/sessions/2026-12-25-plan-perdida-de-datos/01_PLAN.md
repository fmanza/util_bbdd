# Pérdida de datos en `bulk`, `dump` y el pool de MariaDB: PLAN

Riesgos y decisiones: [02_AUDIT_PLAN.md](02_AUDIT_PLAN.md). Rutas bajo `src/util_bbdd/`. Base: `develop` en `c586f4fa` (10.0.2).

**Objetivo**: que ninguna carga, borrado o volcado cambie filas que no se han pedido ni dé por guardado lo que no lo está.

## 1. Qué ha cambiado respecto a la auditoría

Antes de planificar he probado las soluciones en PostgreSQL 17, MySQL 8.4, MariaDB 11.4, SQL Server 2022 y Oracle 23. Cinco resultados cambian el alcance o la solución:

| Hallazgo | La auditoría decía | Lo medido |
|---|---|---|
| BK-04 | DELETE en MySQL; MariaDB y SQL Server, sin probar | DELETE y recuento de `preview` en MySQL, MariaDB, SQL Server y **Oracle**. El **UPDATE** también: siempre en Oracle, en SQL Server, y en MySQL y MariaDB sin tabla temporal |
| BK-16 (nuevo) | — | MariaDB: borrar la clave `"abc"` en una PK `INT` elimina la fila `id = 0`, y `"1234abc"` elimina la `1234`, sin error. MySQL lo rechaza |
| BK-17 (nuevo) | — | PK `NUMERIC(6,2)` y clave `1.234`: el UPDATE por tabla temporal (la opción por defecto) cambia la fila `1.23` en PostgreSQL, MySQL y MariaDB |
| DP-1 | SQL Server comprobado; Oracle, no | Confirmado también en Oracle 23 (`ON DELETE CASCADE`) y en SQL Server con `SET NULL` |
| DP-2 | «Validar `tables` contra el origen» | Compararlas con la lista de tablas **rompería volcados que hoy funcionan**: se admiten vistas y nombres con otra caja |

En SQL Server, BK-04 con clave entera falla con error 245 si alguna clave de la tabla no es numérica; si todas lo son, afecta a filas de más.

## 2. Solución por hallazgo

### Commit 1. `fix(bulk): comparar la clave con el tipo de la PK` — BK-01, BK-04, BK-16, BK-17

| Id | Cambio | Dónde |
|---|---|---|
| BK-01 | El array va al tipo **sin longitud ni escala**: `VARCHAR[]`, `BPCHAR[]`, `NUMERIC[]`. Una función común para el DELETE y el recuento | `bulk/_execution/delete_strategies.py:217-237`, `bulk/_execution/match_count.py:177` |
| BK-04 | Clave numérica hacia PK de texto: se convierte a texto como la guarda el INSERT de ese motor. Se aplica al DELETE, al UPDATE y al recuento | `bulk/_support/coerce.py` (`TableCoercer.keys`), `bulk/crud.py:1527`, `match_count.py` |
| BK-16 | Clave de texto que no es un número hacia PK numérica, en MySQL y MariaDB: `InvalidArgumentError` antes de enviar nada | `TableCoercer.keys` |
| BK-17 | Si una clave decimal no cabe exacta en la escala, ese lote va fila a fila, que ya compara bien. Es lo que hace SQL Server | `bulk/crud.py:1593-1616` |

- `CHAR(n)` tiene que ir como `BPCHAR`: en PostgreSQL, `CHAR` sin longitud es `CHAR(1)`.
- Los `ENUM` no se tocan, aunque en SQLAlchemy sean subclase de `String`.
- Las fechas con precisión (`TIMESTAMP(0)`) siguen como hoy: el redondeo coincide con el del INSERT.
- Con el tipo sin longitud, PostgreSQL sigue usando los mismos índices (300.000 filas, 5.000 claves; tiempos equivalentes).
- `count_matches` recibe claves sin pasar por `TableCoercer`, y util_bbdd_web la llama directamente: la conversión también tiene que estar ahí.

### Commit 2. `fix(bulk): rechazar UPDATE y DELETE con la clave primaria incompleta` — BK-02

`get_pk_columns` y `build_update_plan` (`bulk/_support/validation.py:155-176`) lanzan `InvalidArgumentError` con código nuevo `BULK_INCOMPLETE_PRIMARY_KEY` y las columnas que faltan. `preview` ya lo marcaba como problema.

### Commit 3. `fix(bulk): no perder la carga si falla la búsqueda de huérfanas` — BK-03

En `bulk/_execution/maintenance.py:388-391`, cada consulta va en un SAVEPOINT. Si falla, la FK sale como `unverified`, con el motivo y un aviso en el log.

Probado con `statement_timeout`: hoy quedan 0 filas y ningún error; con SAVEPOINT quedan las 2.

### Commit 4. `fix(dump): no tocar tablas fuera del volcado ni vaciar el origen` — DP-1, DP-2, DP-3, DP-5

| Id | Cambio | Dónde |
|---|---|---|
| DP-1 | Antes de un `DELETE` de vaciado, si una tabla ajena al volcado tiene filas y su FK es `CASCADE`, `SET NULL` o `SET DEFAULT`, la tabla no se vacía ni se carga: queda en `error` con el nombre de la hija | `dump/_cleanup.py:83,129,146` |
| DP-1 | Consulta nueva con la regla de borrado para SQL Server, Oracle y SQLite, en `metadata/` (ADR-003) | `metadata/facts.py`, `metadata/<motor>/tables.py` |
| DP-1 | El aviso `TRUNCATE_OUTSIDE_CHILDREN` de `plan()` dirá lo que ocurre de verdad, en español e inglés | `dump/_planning.py:227`, `data/i18n/*/dump.json` |
| DP-2 | En el análisis, leer las columnas de los nombres de `tables` que no salgan en la lista del origen. Si no se pueden leer, `DumpError` con todos los que faltan, antes de tocar el destino | `dump/_catalog.py:22`, `dump/orchestrator.py:432` |
| DP-3 | Comparar por familia: `mysql` y `mariadb` cuentan como el mismo motor. La sonda `GET_LOCK` ya distingue bien los servidores | `dump/orchestrator.py:333`, `dump/_same_server.py:87` |
| DP-5 | Quitar repetidos de `tables` (hoy duplica filas en tablas sin PK) | `dump/_catalog.py:23` |

- SQLite: la regla se lee con `PRAGMA foreign_key_list`; el `Inspector` de SQLAlchemy no la da en las FK declaradas en la columna. Solo se comprueba con `PRAGMA foreign_keys` activo: sin él no hay cascada.
- Si la regla no se puede leer, la tabla no se vacía con `DELETE`.
- Si SQL Server (4712) u Oracle (ORA-02266) rechazan el `TRUNCATE` por una FK y el catálogo no enseña ninguna hija, tampoco se pasa a `DELETE`: hay una hija que el usuario no puede ver.
- `DumpPlan.fingerprint()` no cambia: no cubre los avisos.
- `server_side_copy` no cambia: comprueba el motor por su cuenta.

### Commit 5. `fix(connection): respetar autocommit en el pool de MariaDB` — CON-6

En `connection/mariadb/pool_connection_mariadb.py:180`, fijar `autocommit` con el valor configurado en cada préstamo, junto a `init_command`. Si falla, la conexión vuelve al pool y se propaga el error.

Probado: con `conn.autocommit = False` tras el préstamo, el servidor responde `@@autocommit = 0` en los tres usos seguidos, y `rollback()` deshace. El pool async ya responde 0.

## 3. Pruebas

Cada corrección empieza por el test que falla.

| Nivel | Qué cubre |
|---|---|
| Unitarias (SQLite y conexiones simuladas) | SQL de PostgreSQL por tipo; clave × tipo de PK × motor; PK incompleta; SAVEPOINT y `unverified`; vaciado con CASCADE, SET NULL y SET DEFAULT, hija vacía y hija dentro del volcado; tabla inexistente, vista, otra caja y repetida; familia MySQL; `autocommit` en cada préstamo |
| Integración (`@pytest.mark.integration`) | Las matrices de [scripts/](scripts/) sobre los cinco motores, y Oracle 11 para DP-1 y BK-04 |
| Tests que cambian | `test_delete_postgresql.py:73` fija el SQL con `VARCHAR(10)[]`. Los que fijen el texto del aviso de `plan()` |

BK-02: con un prototipo de la validación pasan las 1.639 pruebas unitarias de `bulk`.

**Rendimiento**: medir antes y después el DELETE y el UPDATE de 1 millón de filas con PK entera, de texto y decimal. Con PK entera no debe haber ninguna pasada nueva por fila. Si algo empeora más de un 2 %, lo consulto antes de seguir.

**Cierre**: `ruff check`, `ruff format`, `mypy`, suite completa, `gen_error_codes.py`, `gen_arquitectura_capas.py` y `zensical build --strict`.

## 4. Documentación

- `CHANGELOG.md`: un apartado «Cambios de comportamiento» con BK-02, BK-16, DP-1 y CON-6.
- `docs/api/bulk_crud.md`, `docs/api/dump.md`, `docs/guides/dump_guide.md`, `docs/guides/connection_guide.md` y `docs/guides/troubleshooting.md`.
- `docs/api/error_codes.md`: se regenera.

## 5. Fuera de alcance

- BK-05 (UUID en PK binaria), BK-10 (propietario sin superusuario) y DP-4 (nombres que solo difieren en la caja): bloque 6.
- CON-1 y el resto de conexiones y seguridad: bloque 2.
- util_bbdd_web: solo subiría la versión fijada, en un cambio aparte y con tu autorización.
