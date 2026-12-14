# TRACEABILITY — 2026-12-12-ola14-parametros-readiness

## Estado

| Fase | Estado | Commit |
|---|---|---|
| PLAN + AUDIT_PLAN | Aprobado («Aprobar y empezar», D14-1…D14-8 con las recomendaciones) | — (sin commit) |
| U-14.1 catálogo tipado | Hecho | `3a58cc3c` |
| U-14.2 vocabulario + `migrate_conn_params` | Hecho | `a2cda661` |
| U-14.3 readiness con `locale` + `error_code` | Hecho | `397e77db` |
| U-14.4 categorías, propósitos, comprobaciones | Hecho | `4ca2b204` |
| U-14.5 `readiness_catalog` | Hecho | `85c1911b` |
| U-14.6 documentación | Hecho | ver `git log` |
| VERSION 8.0.0 | Pendiente | — |

## Verificaciones hechas en PLAN (2026-12-12)

- `timeout` de SQL Server = tiempo de consulta de pymssql; pyodbc no lo aplica; pymssql descarta `login_timeout`
  (`connection/sqlserver/connection_sqlserver.py:90-108, 205-208`; docstring de `pymssql.connect` 2.4.7).
- python-oracledb 26.2.0: TCPS siempre valida (almacén del sistema o `wallet_location`), `ssl_server_dn_match=True`
  por defecto; sin validar solo con `ssl_context` (Thin).
- `max_allowed_packet` por defecto: MySQL 8.4 = 64 MiB, MariaDB 11.4 = 16 MiB (`mysqld --verbose --help` en las
  imágenes del banco). `innodb_buffer_pool_size` = 128 MiB en los dos.
- ~~PyMySQL con `ssl_ca` sin `ssl_verify_cert` cifra sin validar~~: falso para 7.x, que pasaba los `ssl_*` en el dict
  `ssl` (valida CA y host). Corregido en U-14.2 (ver abajo).
- Regla #6: `connection` (capa 4) no puede importar `metadata` (capa 5).

## Verificado en IMPLEMENT U-14.2 (banco local, 2026-12-12; `build/logs/ola14_u142_bench.txt`)

- MariaDB: `tls_mode` `disable`/`require` decide `Ssl_cipher` en sync y async; `verify-full` sync →
  `CONNECTION_TLS_MODE_UNSUPPORTED`.
- MySQL 8.4 + PyMySQL 2.2.8: sin opciones TLS, PyMySQL negocia TLS (PREFERRED) → por defecto `tls_mode="prefer"` y
  `disable` envía `ssl_disabled=True`. 7.x: `ssl` dict con CA valida CA y host (`CERT_VERIFY_FAILED` con una CA ajena).
- PostgreSQL: `query_timeout` corta `pg_sleep` (sync directo, pool y async); `lock_timeout` llega (`SHOW` = `5s`).
- SQL Server: `encrypt_option` sigue a `tls_mode` con pyodbc, pymssql y aioodbc; `verify-full` con pyodbc y cert
  autofirmado falla; `query_timeout=1` corta `WAITFOR` en los tres drivers; `connect_timeout` respeta 2 s.
- Oracle 23 Free: `call_timeout` (DPY-4024) en sync directo, pool y async.
- Hallazgo: `SyncDatabaseManager(use_pool=False)` traducía dos veces los parámetros y perdía `options` y el TLS de
  MariaDB; también el pool de SQL Server. Corregido.
- Sin verificar: TCPS de Oracle (el banco no lo expone): `tls_ca` de Oracle queda fuera (D14-8).

## Decisiones de IMPLEMENT U-14.3/U-14.4

- `EngineReadinessReport.error` es una propiedad derivada de `error_code`/`error_params`/`locale` (no un campo): no
  puede desincronizarse del código. Los informes se crean en español y `in_locale()` los traduce al final.
- Clasificación: en lugar de un `finding(check_id, …)` en cada uno de los ~80 hallazgos, `EngineReadinessAdvisor.check`
  aplica `classify()` a todos con el registro `connection/_readiness_checks.py` (clave `(familia, param)`). Mismo
  resultado (una sola fuente de `category`/`purposes`) con menos cambios; un hallazgo sin comprobación registrada lanza
  `KeyError`, y la caracterización (216 casos) lo ejercita.
- Hechos del catálogo: los evalúa `connection/_readiness_facts_checks.py`; `LogSpace`/`TablespaceQuota` son Protocols
  en `connection` y dataclasses en `metadata/readiness_facts.py` para no crear el import `metadata → connection`
  (`gen_arquitectura_capas.py` lo detectó).

## Verificado en IMPLEMENT U-14.4 (banco local, 2026-12-15; `build/logs/ola14_u144_bench.txt`)

- `get_engine_readiness()` con hechos del catálogo en los cinco motores: 0,01–0,04 s por informe con el engine ya
  creado (objetivo < 1 s). Valores reales: MySQL `log_bin=ON` (INFO), PostgreSQL `max_wal_size=1GB` (INFO), SQL Server
  RCSI OFF y log con crecimiento en % (INFO), compatibilidad 160, Oracle `NLS_DATE_FORMAT=DD-MON-RR` (WARNING),
  `MAX_STRING_SIZE=STANDARD` (INFO), cuota ilimitada.
- Oracle: el usuario `bench` lee `v$parameter` pero no `v$database`: `open_mode` no sale (sin hallazgo, no INFO).

## Decisiones de IMPLEMENT U-14.5

- Textos del catálogo en `advisor.json` como claves planas `check_<id>_what`/`_why` (id en minúsculas, `.` → `_`),
  igual que el resto del catálogo, en lugar de `check.<id>.what` del PLAN; `readiness_catalog._key` es el único sitio
  que las construye y `test_advisor_locale` las cuenta desde el registro.

## Pendiente de verificar (en IMPLEMENT)
- Umbrales de SQL Server y Oracle (log, `NLS_*`, `MAX_STRING_SIZE`, cuota) con el banco levantado (U-14.4).

## Directrices para Futuras IAs

<!-- Se puebla en VERSION. -->
