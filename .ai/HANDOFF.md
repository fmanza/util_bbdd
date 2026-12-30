# Traspaso — util_bbdd y util_bbdd_web (2026-12-30)

Estado de los dos proyectos al traspasarlos y qué queda pendiente. Detalle de cada trabajo: su sesión en
`.ai/sessions/` (índice en `.ai/sessions/INDEX.md`). Este documento no contiene credenciales.

## 1. Estado

| | util_bbdd (librería) | util_bbdd_web (web) |
|---|---|---|
| Ruta local | `c:\Desarrollo\python\libs\util_bbdd` | `c:\Desarrollo\python\libs\util_bbdd_web` |
| Última versión | **11.3.0** (2026-12-30): tag `v11.3.0`; release de GitHub con wheel, `.sha256` y ZIP de documentación | **4.2.0** (2026-12-30): tag `v4.2.0` y release con las notas; fija util_bbdd 11.3.0 |
| Ramas | `main` y `develop` = 11.3.0 | `main` y `develop` = 4.2.0 |
| Trabajo a medias | Ninguno | Ninguno |

**Equipo con el puerto 8080** (dato del 2026-12-25, sin comprobar después): 3.18.2 con `docker-compose.yml` del propio repositorio (`UBW_TAG=3.18.2` en `.env`,
contenedores `util_bbdd_web-web-1` y `util_bbdd_web-worker-1`), en `http://127.0.0.1:8080`, con Oracle thick y la BD en
la revisión `0023`. Topes de memoria: `web` 2 GB y `worker` 4 GB.

Copia previa, de la 3.18.1 (revisión `0023`): `/data/backups/ubw-backup-20261224T141324Z` (volumen `data`), verificada.
Vuelta atrás: de la 3.13.1 a la 3.18.2 no hay migraciones, así que basta `UBW_TAG=3.18.1` y
`docker compose up -d --no-build`; se conservan las imágenes 3.18.1, 3.18.0, 3.17.0 y 3.13.1. Si solo falla `forkserver`:
`UBW_WORKER_START_METHOD=spawn` (jobs) o `UBW_ISOLATED_START_METHOD=spawn` (tareas de la API).

`/data/backups` guarda 3 copias (de la 3.17.0, la 3.18.0 y la 3.18.1) y ocupa 13G (2026-12-24): no se borran solas; revísalas antes de borrar.

**Equipo con el puerto 8081**: desplegada la 4.2.0 (2026-12-30), revisión `0023`, Oracle thick, en `http://127.0.0.1:8081`. Copia previa, de la
4.1.4: `/data/backups/ubw-backup-20261230T133048Z`, verificada. Vuelta atrás: entre la 4.0.0 y la 4.2.0 no hay migraciones, así que basta
`UBW_TAG=4.1.4` en `.env` y `docker compose up -d --no-build`; solo se conserva la imagen 4.1.4 (las anteriores se reconstruyen desde su tag).
`/data/backups` guarda 2 copias (de la 4.1.3 y la 4.1.4) y ocupa 263 MB: el 2026-12-30 se borraron las 8 anteriores.

## 2. Por dónde empezar

1. `.github/SHARED_INSTRUCTIONS.md` y `CLAUDE.md` de cada repositorio: arquitectura, comandos, Conventional Commits y
   el flujo **PLAN → AUDIT_PLAN → aprobación → IMPLEMENT → AUDIT_CODE → VERSION**.
2. `docs/guides/onboarding_dev.md` de cada repositorio (entorno, pruebas, E2E de la web).
3. `.ai/CURRENT_STATE.md` y `.ai/sessions/INDEX.md` de la librería; `.ai/sessions/INDEX.md` de la web.
4. La sección «Directrices para Futuras IAs» de los `TRACEABILITY.md` recientes: recoge lo aprendido en cada sesión.
5. Publicar y desplegar la web: `docs/guides/publicar_version.md` y `docs/guides/deployment.md` (web).

## 3. Pendientes, en orden sugerido

| # | Qué | Repositorio | Estado | Dónde |
|---|---|---|---|---|
| 1 | Etiquetas antiguas: `v0.35.3`, `v1.2.0`, `v2.0.0` y `v2.1.0` solo están en local (sus commits sí están en `develop`) | librería | Decidido el 2026-12-24: se quedan en local, sin publicar. Subirlas de una en una crearía releases. La `v0.18.1` local ya coincide con la de GitHub (`3468c104`) | — |
| 2 | Actualizar a la 4.2.0 el equipo con el puerto 8080, si sigue en uso | web | Sin comprobar desde el 2026-12-25. Lee antes el CHANGELOG desde la 3.18.2: la 4.0.0 es MAJOR | `docs/guides/publicar_version.md`, § 8 (web) |
| 3 | Probar la web con un lector de pantalla real, Firefox, Safari y Oracle 11g | web | Sin probar en la 4.2.0. En Oracle 11g solo se ha probado la conexión (2026-12-30, thick), no las operaciones. axe (`e2e/a11y.spec.ts`) solo cubre lo que se puede automatizar, y en Chromium | — |
| 4 | Revisar lo cargado antes de la 11.2.5 (web 4.1.2), o repetir la carga: columnas de texto de SQL Server desde decimales o `FLOAT`, y columnas de MariaDB con enteros de más de 64 bits | datos | A cargo del responsable: los arreglos no corrigen lo ya guardado | `CHANGELOG.md`, secciones 11.2.3 y 11.2.5 |
| 5 | Revisar las cargas hechas con código propio que capturó un error dentro de `bulk_session()` antes de la 11.2.6: lo cargado antes del error pudo perderse sin aviso | datos | A cargo del responsable. La web no abre sesiones propias y no está afectada | `CHANGELOG.md`, sección 11.2.6 |
| 6 | Revisar las columnas enteras cargadas ejecutando un script de `dry_run=True` anterior a la 11.2.6, si los números tenían decimales | datos | A cargo del responsable. Los scripts de la web no estaban afectados | `CHANGELOG.md`, sección 11.2.6 |
| 7 | Revisar las columnas de texto de SQL Server cargadas ejecutando un script de `dry_run=True` generado con `pyodbc` antes de la 11.2.7, si recibieron números muy grandes o muy pequeños: pudieron quedar en seis cifras | datos | A cargo del responsable. La carga normal y la web no estaban afectadas | `CHANGELOG.md`, sección 11.2.7 |
| 8 | Ver *Administración → Imagen del servidor* en un navegador y su detección en imágenes con ODBC o HSQLDB | web | Solo tiene pruebas automáticas; en la imagen de Oracle thick, comprobada | `backend/app/core/image_variants.py` (web) |

**Límite conocido, sin trabajo previsto**: en Oracle RAC, si origen y destino entran por nodos distintos, la protección
del volcado sobre la misma tabla (`dump/_same_server.py`) no actuaría. Deducido del código, sin probar. El responsable
indicó el 2026-12-23 que RAC no se usará por el momento.

**Probado el 2026-12-24** (antes, sin probar): Oracle por TCPS; el driver `mssql_python` 1.19.0 en volcado y carga masiva; y
DDL, documentación y comparación en Oracle 11 con la imagen `gvenzl/oracle-xe:11.2.0.2-full` (la reducida da
`ORA-39212`). También el ejemplo `migrate_oracle_mariadb.py` en Oracle 11 (imagen reducida), en modo thick desde la URL.

**Cerrados desde el traspaso anterior**:

- Driver sin instalar o Instant Client que no carga (sin `libaio`), que se veían como «servidor inaccesible»: `category` `driver` y código
  `ORACLE_CLIENT_INIT_FAILED` en la librería 11.3.0 (PR 114 y 115 de `util_bbdd`), y mensaje propio (`oracle_client_failed`) y página *Imagen del
  servidor* en la web 4.2.0 (PR 110 y 111 de `util_bbdd_web`). Con ello, limpieza de código interno sin uso y de `noqa` sin efecto.
- Números y lógicos hacia columnas de texto: los que no caben en un `NUMBER` de Oracle, y el script de `dry_run=True` con `pyodbc` y `psycopg2`:
  librería 11.2.7 (PR 111 de `util_bbdd`) y web 4.1.4 (PR 109 de `util_bbdd_web`). La integración de `bulk` pasa con los nueve drivers.
- Sesiones de carga que perdían filas sin aviso al capturar un error (`BULK_SESSION_TRANSACTION_LOST`), decimales que `bulk` y `dump` no cargaban en
  SQLite, PostgreSQL y SQL Server, y decimales que quitaba el script de `dry_run=True`: librería 11.2.6 (PR 108 de `util_bbdd`) y web 4.1.3 (PR 108
  de `util_bbdd_web`).
- Números que se guardaban con otro valor, sin error: enteros de más de 64 bits con el conector de MariaDB (como clave, un DELETE podía borrar otra
  fila) y `FLOAT` hacia texto en SQL Server. También decimales hacia texto en SQLite, que daba error. Librería 11.2.5 y web 4.1.2 (PR 107 de
  `util_bbdd_web`).
- Decimales hacia columnas de texto de SQL Server: librería 11.2.3 y 11.2.4, y web 4.1.1 (PR 106 de `util_bbdd_web`). **No uses la 11.2.3**: con
  `pymssql` no cargaba un `NUMBER` de Oracle con enteros y decimales en una columna de texto.
- Integración de la web 4.1.1 con los cinco motores y la 11.2.4 (2026-12-29), sin fallos. Hazla con el banco recién creado: la migración copia el
  esquema entero, y las tablas que dejan otras pruebas la hacen fallar.
- CI nocturno «Integration» de la librería: en verde el 2026-12-29, primera ejecución programada con la corrección.
- Subir la web a la 11.2.2, con los textos de `AUTO_INCREMENT_LOST` y `CONSTRAINT_DISABLED_IN_SOURCE`, el SQL libre más estricto y la accesibilidad
  WCAG 2.2 AA: web 4.1.0 (PR 105 de `util_bbdd_web`).
- Rodeos de G104 y G105 en la web: retirado `_csv_fields`; `_texts` se conserva solo para los decimales, para que `28001.0` se guarde como `28001`
  en todos los motores. Las cabeceras repetidas las numera la web (`nombre.1`) y avisa: web 4.1.0.
- Integración de la web 4.1.0 con los cinco motores y la 11.2.2 (2026-12-29): 181 superadas y 10 omitidas, que no se aplican a ese motor.
- `validate_read_only`, comentarios con un retorno de carro suelto: librería 11.2.2.
- Huecos G109 (`validate_read_only`), G110 y G111 (valores hacia columnas de texto) y G112 (contraste del informe HTML): librería 11.2.1.
- Huecos G104 (números hacia columnas de texto) y G105 (CSV con más campos que la cabecera) que pedía la web: librería 11.2.0.
- Subir la web a la 11.0.2 (web 4.0.2) y revisar G106 a G108: se retiró el rodeo de G108; los otros dos siguen como segunda comprobación.
- Cancelar en SQL Server async, `INSERT … RETURNING` repetido en MariaDB, claves foráneas tras `dump` y código de `tls_mode`: librería 11.0.1.
- Nombres de rutina con paréntesis en el script de `comparar`, llaves en su informe Markdown e INSERT repetido tras un COMMIT perdido: librería 11.0.2.
- Escrituras de `execute_*`, claves de SQLite, ficheros TLS, huella de `dump` y `PoolOpeningError`: librería 11.0.0 (PR #90).
- Catálogo, ejecutores y managers, cargas y volcados que fallan a medias, `comparar`, grafos, documentación, y tablas y vistas de `migrate`:
  librería 10.8.0 (PR #83 a #88).
- Script y comparación, vistas y claves de `migrate`, y columnas de Oracle que solo difieren en mayúsculas: librería 10.7.0.
  `.ai/sessions/2026-12-25-plan-script-comparar/`, `.ai/sessions/2026-12-25-plan-vistas-fk-migrate/` y
  `.ai/sessions/2026-12-26-columnas-mayusculas-oracle/`.
- Datos perdidos sin aviso en `dump` y `bulk`, y managers y pool: librería 10.6.0. `.ai/sessions/2026-12-25-plan-hallazgos-medios/` y
  `.ai/sessions/2026-12-25-plan-managers-pool/`.
- Objetos que el usuario no ve en `comparar`: librería 10.5.0. `.ai/sessions/2026-12-25-plan-objetos-no-visibles/`.
- Resultados falsos sin aviso (consultas, documentación, `comparar`): librería 10.4.0. `.ai/sessions/2026-12-25-plan-resultados-falsos/`.
- Huecos G106 a G108 que pedía la web: librería 10.3.0. `.ai/sessions/2026-12-25-huecos-web-g106-g108/`.
- Conexiones y seguridad: librería 10.2.0. `.ai/sessions/2026-12-25-plan-conexiones-seguridad/`.
- Subir la web a la librería 10.1.0: web 3.18.5.
- Casos de pérdida de datos en `bulk`, `dump` y el pool de MariaDB, y columnas `CHAR`: librería 10.1.0.
  `.ai/sessions/2026-12-25-plan-perdida-de-datos/`.
- Prueba inestable de la web en Windows (`safe_path`), tabla «Primeras filas» en el móvil, código sin uso del Excel y
  ejemplo `migrate_oracle_mariadb` en Oracle 11: librería 10.0.2 y web 3.18.1. Las demás tablas que se cortaban en el
  móvil: web 3.18.2. `util_bbdd_web/.ai/sessions/2026-12-24-plan-resto-pendientes/`.
- Dependencias de la web con el corte 2026-12-10 (incidencia 24 de `util_bbdd_web`): web 3.18.1.
- Texto demasiado largo en SQL Server con `on_error="isolate"`: librería 10.0.1 y web 3.17.1.
- Plan de ficheros grandes, lectura consistente, listados y Excel: librería 9.9.2, 9.10.0 y 10.0.0; web 3.14.0 (lectura
  consistente), 3.16.0 (listados) y 3.17.0 (Excel). `.ai/sessions/2026-12-23-plan-ficheros-consistencia-listados-excel/`.
- Aplicar migraciones (base de destino, deshacer, borrar lo creado): librería 10.0.0 y web 3.15.0.
  `.ai/sessions/2026-12-23-plan-migrate-destino-fallos/`.
- Avisos de la migración y del volcado en el idioma de la interfaz: web 3.18.0.
- Plan de correcciones por módulo (bulk, dump, migrate, comparar, doc): librería 9.5.0 a 9.9.0 y web 3.9.0 a 3.13.0.
  `.ai/sessions/2026-12-22-plan-correcciones-modulos/`.
- Volcado en Oracle 11 sobre el mismo schema, que vaciaba el origen (9.6.0 a 9.9.0): corregido en la 9.9.1 y en la web
  3.13.1. `.ai/sessions/2026-12-23-hotfix-dump-oracle11/`.
- Correcciones de la web (`94ea5ba`), publicadas en la 3.8.1: altas y cambios simultáneos (409 en vez de 500, también si
  los nombres solo difieren en mayúsculas), P-1 y P-2 de `SECURITY_REVIEW_M4.md` y `memory_warning` en el INSERT
  paralelo.
- M4, tokens de API personales (`46ea0c0`), publicada en la 3.8.0. Informes: `AUDIT_CODE_M4.md` y
  `SECURITY_REVIEW_M4.md`, en `.ai/sessions/2026-12-22-mejoras-opcionales/` (web). Con ella acaban las mejoras opcionales
  planificadas.
- M3, ejecuciones programadas (`731241d`), y util_bbdd 9.4.0 en la web (`11f1f23`): publicadas en la 3.7.0. Informe:
  `AUDIT_CODE_M3.md` en `.ai/sessions/2026-12-22-mejoras-opcionales/` (web).
- «Versión actual» de `.ai/product.md` de la web (`f852660`): la actualiza cada cierre de versión.
- R-5 de TY-11 (`25833656`, `3d759bce`) y util_bbdd 9.4.0 (PR #49): `.ai/sessions/2026-12-21-r5-retirar-v1/` y
  `.ai/sessions/2026-12-22-release-940/`. La web la fija desde `11f1f23`, lo que sustituye a la D-1 de esa sesión.
- Parquet manipulado en la carga bulk (`aa64f83`, `5c40a6e`, `34b4b69`) y tareas aisladas con `forkserver`
  (`18a98d3`), en la web 3.6.0.
- El trabajo del 2026-12-22 en la web se unificó en `.ai/sessions/2026-12-22-unificacion/` (web): contenido de la
  3.6.0, AUDIT_CODE y directrices.

## 4. Reglas que no son obvias

- **Publicar** (push a `main`, PR, tag, release, despliegue) solo con confirmación expresa del responsable, en cada
  publicación.
- **La web nunca modifica util_bbdd**, y solo `backend/app/integrations/util_bbdd/` la importa.
- **ADR-006**: la web solo fija versiones publicadas de util_bbdd: URL del wheel de la release en
  `backend/pyproject.toml` y su hash en `uv.lock`, que se compara con el `.sha256` publicado.
- **`type_choices`**: nunca se quitan claves ni alternativas (solo se añaden), no cambian los códigos de aviso y no se
  reordenan las `proposals`. La web depende de ellas.
- **Tokens de API de la web**: una ruta solo los admite con `@allow_token` (`backend/app/api/deps.py`); marcar una nueva es
  una decisión de seguridad (ADR-003 de la web).
- **Release de la librería**: rama `release/X.Y.Z` → PR a `main` (merge commit) → tag. El workflow `docs-release.yml`
  crea la release de GitHub al subir el tag; el wheel y su `.sha256` se añaden después con `gh release upload`.
- **Release de la web**: commit `release: vX.Y.Z` en `develop` con los ficheros de versión (ver el de 3.8.1,
  `d64695a`); con la CI de `develop` en verde, `main` avanza en rápido hasta ese commit; tag y release con las notas
  (`docs/guides/publicar_version.md` de la web).
- Logs de pruebas y medidas (`.txt`) en `build/logs/`.

## 5. Entorno: problemas ya resueltos

- **Python**: 3.15. Librería con `venv/Scripts/python`; backend de la web con `backend/.venv/Scripts/python`.
  `uv sync --frozen` quita los extras instalados a mano: usa `uv sync --frozen --extra odbc`.
- **Integración de cargas y volcados**: con MySQL y MariaDB usa `root`, como el CI, y da `DBA` al usuario de Oracle; con el usuario `bench` fallan por
  permisos. No lances a la vez varios drivers de SQL Server contra la misma base: las pruebas se bloquean entre sí.
- **Banco de motores**: `docker-compose.bench.yml` (PostgreSQL, MariaDB, MySQL, Oracle 23, SQL Server, Oracle 11;
  `oracle_ext` con `MAX_STRING_SIZE=EXTENDED`, parado). Las pruebas de integración leen `UTIL_BBDD_TEST_POSTGRESQL_URL`,
  `_MYSQL_`, `_MARIADB_`, `_MSSQL_`, `_ORACLE_` y `_ORACLE_EXTENDED_URL`, y se saltan sin ellas. Lanza la integración
  con `-rs` para ver por qué se omite cada prueba.
- **Oracle 11**: ejecutor `bash .ai/sessions/2026-12-20-p09-oracle-tuplas/scripts/oracle11/run.sh <args de pytest>`
  (contenedor Linux con Instant Client 19c).
- **Docker**: la VM tiene unos 23 GB y el banco ocupa unos 5,7. Construye la imagen de la web con un solo servicio
  (`UBW_TAG=X.Y.Z docker compose build web`; `web` y `worker` comparten imagen): los dos a la vez cortaron BuildKit
  cuando la VM tenía 8 GB.
- **Suites de la web**: el backend se reparte en procesos simultáneos de pytest (`tests/unit`, `tests/integration`
  entera y `tests/api` en cuatro partes): 4,5 min en vez de 21. Nunca dos integraciones a la vez contra el mismo banco,
  ni Vitest a la vez que otra cosa pesada. Las del banco de la web leen `UTIL_BBDD_BENCH_PASSWORD`: 14 *skipped* con
  banco, 114 sin él.
- **E2E de la web**: pásala en local antes de subir cambios de pestañas, menús o textos; Vitest no detecta los
  selectores ambiguos (el primer CI de la 3.6.0 falló por eso). El navegador del CI está en UTC: fija `timezoneId` en
  las pruebas que dependan de la zona (el primer CI de la 3.7.0 falló por eso).
- **Git Bash**: `MSYS_NO_PATHCONV=1` antes de `docker compose exec ... /data/...`, o convierte la ruta. Comprueba
  el código de salida: `| tail` oculta los fallos.
- **Frontend**: `npx vitest run --maxWorkers=4` (con más hilos, las pruebas caducan a los 5 s); antes del E2E,
  `npx playwright install chromium`. E2E local en una instancia aparte (`COMPOSE_PROJECT_NAME=ubw-e2e UBW_PORT=8082`)
  con **una sola** contraseña de admin por instancia (ver `onboarding_dev.md` de la web).
- **Imágenes locales**: las de medición ya se borraron; `util_bbdd_web:backend-dev` se conserva (se reconstruye con
  `docker build --target backend-dev`). Las de Oracle se borraron el 2026-12-30: `util_bbdd_oracle11_thick:local`
  (Oracle 11) se reconstruye con
  `docker build -t util_bbdd_oracle11_thick:local .ai/sessions/2026-12-20-p09-oracle-tuplas/scripts/oracle11`, y
  `gvenzl/oracle-xe:11.2.0.2-slim-faststart` y `gvenzl/oracle-free:23-slim-faststart` se vuelven a descargar.

## 6. Credenciales

No están en ningún repositorio ni en este documento. Pide al responsable, por un canal seguro, las del banco (para las
`UTIL_BBDD_TEST_*_URL`), el acceso a GitHub (`gh`) y los secretos de la instancia local de la web (`secrets/*.txt`,
que tampoco van en las copias de seguridad). Defínelas solo en tu entorno.
