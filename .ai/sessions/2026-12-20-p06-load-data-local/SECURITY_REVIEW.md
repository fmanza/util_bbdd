# /security-review — B-5 (P-06): `LOAD DATA LOCAL INFILE` en MySQL/MariaDB

Modo lectura: no se ha tocado `src/`. Puerta de entrada de B-5 según `2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md`
(«`/security-review` aprobado (`local_infile` solo con opción explícita)»).

## PLAN

- **Áreas**: conexión MySQL/MariaDB (`connection/config.py`, `connection/mysql/`, `connection/mariadb/`,
  `connection/_aiomysql.py`), estrategia de INSERT de MySQL (`bulk/_execution/insert_strategies.py`) y los drivers
  instalados (PyMySQL 2.2.8, aiomysql 0.3.2, MariaDB Connector/Python 1.1.15).
- **Foco**: lectura de ficheros del cliente por el servidor (`local_infile`), inyección en la sentencia `LOAD DATA` y
  en el flujo de datos, y estado actual de la capacidad `CLIENT_LOCAL_FILES`.
- **Método**: lectura del código y pruebas reales:
  - banco de pruebas: MariaDB 11.4.14 y MySQL 8.4.13;
  - servidor MySQL falso, solo en `127.0.0.1`, que contesta a una consulta con una petición de fichero LOCAL y solo lee
    un fichero señuelo (`scripts/rogue_server.py` y los clientes `scripts/rogue_client*.py`).

## AUDIT_PLAN — hipótesis

| # | Hipótesis | Prioridad |
|---|---|---|
| H1 | Algún driver ya anuncia `CLIENT_LOCAL_FILES` con la configuración actual | alta |
| H2 | Con `local_infile` activo, el servidor puede pedir cualquier fichero en cualquier consulta | alta |
| H3 | Aunque el cliente nombre un fichero, el servidor puede pedir otro | alta |
| H4 | `LOAD DATA` con nombres de tabla o columna, o con datos sin escapar, permite inyección | media |
| H5 | El servidor admite `LOAD DATA LOCAL` por defecto | media (viabilidad) |

## AUDIT_CODE — hallazgos

Solo se incluyen hallazgos confirmados con prueba. Los supuestos van aparte.

| ID | Severidad | Estado | Hallazgo |
|---|---|---|---|
| S-1 | **media** | confirmado, existe hoy | La conexión síncrona de MariaDB (Connector/Python) anuncia `CLIENT_LOCAL_FILES`: la librería no lo desactiva |
| S-2 | **alta** (requisito de diseño) | confirmado | PyMySQL/aiomysql con `local_infile=True`: el servidor lee cualquier fichero en cualquier consulta |
| S-3 | **alta** (requisito de diseño) | confirmado | En un `LOAD DATA LOCAL` del cliente, el servidor puede cambiar el fichero (PyMySQL y Connector/C) |
| S-4 | **media** (requisito de diseño) | por análisis | Inyección por el flujo de datos: separadores, saltos de línea, `\` y `\N` sin escapar parten o crean filas |
| S-5 | informativo | confirmado | MySQL 8.4 trae `local_infile=OFF` en el servidor; MariaDB 11.4 lo trae activado |
| S-6 | baja (documentación) | confirmado | `docs/guides/benchmarks.md:383` dice que la carga a MariaDB va por «LOAD DATA»; en `src/` no hay ningún `LOAD DATA` |

### S-1 · MariaDB: `CLIENT_LOCAL_FILES` activo por defecto (media)

- **Evidencia**:
  - `connection/mariadb/connection_mariadb.py:93-107` (`_driver_params`) y el pool
    (`pool_connection_mariadb.py:102-138`) pasan a `mariadb.connect` / `mariadb.ConnectionPool` la lista blanca de
    `MariaDBConnectionConfig.to_driver_kwargs` (`config.py:296-315`), que no incluye `local_infile`. MariaDB
    Connector/Python 1.1.15 lo deja activo por defecto.
  - `config.py:355` documenta la lista blanca solo para MySQL («PyMySQL los deja desactivados»). Para MariaDB no hay
    garantía equivalente.
- **Prueba**:
  - `MariaDBConnection.connect(params)` da `client_capabilities & LOCAL_FILES = True`.
  - `LOAD DATA LOCAL INFILE '<fichero>'` contra MariaDB 11.4 sube el fichero (2 filas).
  - Con `local_infile=False`, la capacidad desaparece y la sentencia se rechaza («disabled the local infile
    capability»).
- **Explotabilidad**:
  - Connector/C rechaza una petición de fichero en una consulta que no sea `LOAD DATA LOCAL` («Load data local infile
    forbidden»; probado con el servidor falso). Así que hace falta que el usuario ejecute un `LOAD DATA LOCAL`.
  - En ese caso, un servidor hostil, o un atacante en la red, puede llevarse **otro** fichero (S-3).
  - El `tls_mode` por defecto de MariaDB es `disable` (`config.py:210`), así que el ataque en la red no exige
    comprometer el servidor.
- **Remediación**:
  - Añadir `local_infile=False` a los kwargs de `mariadb.connect` y de `mariadb.ConnectionPool`, sin admitirlo desde
    `conn_params`.
  - Test unitario de `_driver_params` y del pool.
  - Test de integración que compruebe `client_capabilities` sin `LOCAL_FILES`.
  - Extender la nota de `config.py:355` a MariaDB.
  - Commit `security(connection): …`.
  - aiomysql (MariaDB async) ya lo deja en `False` (firma: `local_infile=False`).

### S-2 · PyMySQL/aiomysql: `local_infile=True` expone cualquier fichero (alta, diseño)

- **Evidencia**: `pymysql/connections.py:1345-1355` (`_read_load_local_packet`) abre `load_packet.filename`, el nombre
  **que envía el servidor**, en la respuesta a cualquier consulta, con solo tener `_local_infile` activo.
- **Prueba**: con `pymysql.connect(..., local_infile=True)` y `SELECT 1`, el servidor falso recibió el fichero señuelo
  completo.
- **Consecuencia para B-5**: no se puede activar `local_infile` en las conexiones del pool ni en la del manager. Solo en
  una conexión dedicada, que ejecute únicamente la sentencia de carga y se cierre al acabar.

### S-3 · Cambio de fichero durante un `LOAD DATA LOCAL` legítimo (alta, diseño)

- **Prueba**: el cliente ejecuta `LOAD DATA LOCAL INFILE '<legit.csv>'` y el servidor falso pide `decoy.txt`.
  - Connector/C (`mariadb`) envía `decoy.txt`: solo comprueba que la sentencia sea un `LOAD DATA LOCAL`, no el nombre.
  - PyMySQL hace lo mismo, por S-2.
- **Consecuencia para B-5**: ni una conexión dedicada basta si el cliente lee ficheros por la ruta que le da el servidor.
  Diseños seguros, de mejor a peor:
  1. **Sin fichero**: conexión PyMySQL dedicada cuyo manejador de LOCAL envía solo el búfer en memoria que preparó la
     librería e ignora el nombre del servidor. Con esto desaparecen también el fichero temporal en disco y su limpieza.
     Exige sustituir `MySQLResult._read_load_local_packet`, que es API interna de PyMySQL: hay que fijar versiones y
     añadir un test que falle si cambia.
  2. **Fichero temporal propio + confianza en el servidor**: solo con `tls_mode="verify-full"` o `verify-ca`, y
     documentando que el servidor puede leer otros ficheros del cliente. No se recomienda.
- No se recomienda usar Connector/C para B-5: no permite enviar un búfer propio (**sin verificar** en 1.1.15; no hay
  ninguna opción documentada).

### S-4 · Inyección por el flujo de datos (media, diseño; por análisis)

- `LOAD DATA` interpreta separadores, `ENCLOSED BY`, `ESCAPED BY` y `\N`. Un valor de texto con tabulador, salto de
  línea o `\` sin escapar desplaza columnas o crea filas nuevas: es un riesgo de integridad de datos, no de ejecución
  de SQL.
- **Remediación de diseño**:
  - Un único serializador probado con valores hostiles: separadores, `\N`, `\`, CR/LF, NUL, BLOB, `NaN`, zona horaria.
  - `CHARACTER SET utf8mb4` explícito en la sentencia.
  - Nombres de tabla y columna citados con el `identifier_preparer` del dialecto, nunca interpolados.
  - `SHOW WARNINGS` tras la carga, para que no haya truncados silenciosos (con `LOCAL`, los errores de datos pasan a
    avisos).

### S-5 · Viabilidad: el servidor manda (informativo)

- **Prueba**: `SELECT @@local_infile` devuelve **0** en MySQL 8.4.13 y **1** en MariaDB 11.4.14.
- En MySQL, B-5 solo funciona si el administrador del servidor cambia esa variable global. La opción debe detectar el
  valor y volver a la vía actual sin error, como ya preveía P-06.

### S-6 · Documentación inexacta (baja)

- `docs/guides/benchmarks.md:383`: «con destino PostgreSQL o MariaDB … la carga va por la vía nativa (COPY o LOAD
  DATA)». En `src/` no hay `LOAD DATA` (solo el docstring de `insert_strategies.py:370-371`, que explica por qué se
  descartó).
- Remediación: corregir el texto. Falta **verificar** en `scripts/bench_dump.py` qué cuenta `prep_derived` para
  MariaDB.

### Supuestos y datos que faltan

- La ganancia de `LOAD DATA LOCAL` frente al `executemany` multi-fila actual está **sin medir**. El objetivo del plan
  es −30 % en un INSERT de 1M filas.
- Se ha comprobado que Connector/C rechaza peticiones de fichero fuera de un `LOAD DATA LOCAL` con 1.1.15 / Connector/C
  incluido. No se ha comprobado con otras versiones.
- H4 (identificadores) no aplica hoy, porque no hay código de B-5.

## Veredicto

- **S-1 existe hoy**, independiente de B-5. Su severidad es media: hace falta que el usuario ejecute `LOAD DATA LOCAL`
  y un servidor hostil o un atacante en la red sin TLS. No bloquea el merge, pero se recomienda corregirlo en 9.3.0 con
  `security:`.
- **B-5: aprobado solo con condiciones**:
  1. opción explícita, desactivada por defecto;
  2. conexión PyMySQL dedicada y de corta vida; nunca `local_infile` en el pool ni en el manager;
  3. envío desde un búfer en memoria, ignorando el nombre que pida el servidor (S-3, diseño 1);
  4. detección de `@@local_infile` y vuelta a la vía actual;
  5. serializador con pruebas hostiles y `SHOW WARNINGS` (S-4);
  6. identificadores citados por el dialecto.
- Sin esas condiciones, el veredicto es **RECHAZADO** para B-5.

## VERSION

- Si se aprueba la remediación de S-1:
  `security(connection): desactivar local_infile en las conexiones de MariaDB Connector/Python`.
- **Checklist tras la remediación**:
  - [ ] `client_capabilities & LOCAL_FILES == 0` con `connect` y con el pool (integración, MariaDB 11.4).
  - [ ] Un `LOAD DATA LOCAL` desde el manager se rechaza.
  - [ ] Tests unitarios de `_driver_params` y del pool; `conn_params={"local_infile": True}` se sigue ignorando.
  - [ ] CHANGELOG «Seguridad» y nota en `docs/guides/connection_guide.md`.
  - [ ] S-6 corregido en `benchmarks.md`.
