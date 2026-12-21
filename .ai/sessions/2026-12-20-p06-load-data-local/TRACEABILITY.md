# TRAZABILIDAD

## Metadatos de la sesión

- id: 2026-12-20-p06-load-data-local
- fecha: 2026-12-20 / 2026-12-21
- rama: develop
- skill: `/security-review` (solo lectura) → remediación `security:` de S-1 → spike de B-5
- fase: VERSION (commits locales; sin push hasta que el usuario lo pida)

## Solicitud recibida

Ver `00_REQUEST.md`. Aprobación: «Sí, arregla S-1 y benchmarks.md y haz el spike», con el criterio de corte del −30 %
del plan de la ola 16.

## Resumen de lo ejecutado por la IA

- `SECURITY_REVIEW.md`: 6 hallazgos.
  - S-1 existía antes de esta sesión: MariaDB Connector/Python anuncia `CLIENT_LOCAL_FILES` y la librería no lo
    desactivaba.
  - S-2 a S-4 son condiciones de diseño de B-5.
  - S-5: MySQL 8.4 trae `local_infile=OFF`.
  - S-6: error de documentación en `benchmarks.md`.
- S-1 y S-6 remediados en `d5efa056` (`security(connection): …`). Detalle y resultados en `NOTAS.md` § 1.
- Spike (`NOTAS.md` § 2-3):
  - El diseño con búfer en memoria es seguro frente al servidor falso y fiel con valores hostiles.
  - Rendimiento con 1M filas: +30 % (más lento) con `to_csv`; −28 % en el mejor caso (serializador rápido y solape), y
    esa cota es optimista.
- Decisión: **B-5 cerrado sin código** (no llega al −30 %).

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| Revisión de seguridad | `SECURITY_REVIEW.md` | completado |
| Notas del spike | `NOTAS.md` | completado |
| Scripts | `scripts/rogue_server.py`, `rogue_client*.py`, `p06_loader.py`, `check_p06.py`, `bench_p06.py`, `pipeline_p06.py`, `ab_p06.sh` | completado |
| Resultados | `results/ab_p06_1m.jsonl`, `results/ab_p06_solape_1m.txt` | completado |
| Código (S-1) | `src/util_bbdd/connection/config.py`; tests `tests/unit/connection/mariadb/test_mariadb_local_infile.py`, `tests/integration/test_mariadb_local_infile.py` | completado (`d5efa056`) |

## Directrices para Futuras IAs

- **[seguridad/MySQL]**:
  - MariaDB Connector/Python 1.1.15 deja `local_infile` activo por defecto. PyMySQL y aiomysql lo dejan desactivado.
  - El punto canónico que lo apaga es `MariaDBConnectionConfig.to_driver_kwargs`.
  - No reenvíes `local_infile` ni `client_flag` desde `conn_params`.
- **[seguridad/MySQL]**: con `local_infile=True`, PyMySQL envía el fichero que nombre el servidor en **cualquier**
  consulta. Connector/C solo lo hace en sentencias `LOAD DATA LOCAL`, pero también acepta que el servidor cambie el
  fichero.
- **[seguridad/pruebas]**: `scripts/rogue_server.py` es un servidor MySQL falso, solo en `127.0.0.1`, que pide un
  fichero LOCAL en la primera consulta con `SELECT 1` o `LOAD`. Sirve para comprobar cualquier cambio de drivers.
- **[rendimiento/MariaDB]**: `LOAD DATA LOCAL` no compensa frente al `executemany` del conector. Serializar en Python
  cuesta más que lo que ahorra el servidor (8 s frente a 5,8 s para 1M filas). No reabras P-06 sin un serializador
  nativo.

## Veredicto final

- S-1: remediado (GO).
- B-5: cerrado sin código por el criterio de corte. La mejor cota es −28 %, frente al −30 % exigido.
