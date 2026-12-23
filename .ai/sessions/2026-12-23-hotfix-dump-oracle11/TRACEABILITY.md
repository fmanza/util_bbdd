# TRACEABILITY — hotfix del volcado en Oracle 11 (9.9.1)

- id: 2026-12-23-hotfix-dump-oracle11
- fase: VERSION de 9.9.1
- severidad: P1 (pérdida de datos)

## RCA

- **Síntoma**: en Oracle 11.2, volcar un schema sobre sí mismo con `truncate_target=True` termina como `success` y deja
  las tablas vacías (medido: 3 filas antes, 0 después).
- **Causa**: `dump/_same_server.py` pedía `SYS_CONTEXT('USERENV', 'CON_NAME')`, que en Oracle 11 da `ORA-02003`. El error se
  capturaba en `INFO` y los servidores se daban por distintos. Desde 9.6.0, cuando se añadió la protección.
- **Hallazgo asociado**: la muestra de `max_chunk_bytes` usaba `FETCH FIRST` (`ORA-00933` en Oracle 11) y el tope se ignoraba.

## Cambio

- `CON_NAME` solo desde Oracle 12, según `server_version_info`; sin versión, se sigue pidiendo.
- El fallo de la comprobación se registra en `WARNING`.
- La muestra de Oracle usa `ROWNUM`, válido en todas las versiones.

## Verificación

- Unitarias: 9153 passed, 7 skipped, 0 failed; ruff, mypy y `zensical build --strict` limpios.
- Oracle 11.2 (thick) y Oracle 23: pruebas de volcado sin fallos; dos servidores distintos no se confunden.
- Integración de 9.9.0 en Oracle 23 `EXTENDED`: solo difieren dos dorados, por el `COLLATE` que añade el motor al DDL.
- Sin probar: Oracle RAC; DDL y `doc` en Oracle 11 (`ORA-39212` en la imagen del banco).

## Directrices para Futuras IAs

- **[dump/_same_server]**: compara también equipo e instancia; en RAC, dos nodos de la misma base salen como distintos.
- **[banco/Oracle 11]**: su tablespace por defecto es `SYSTEM`; las pruebas que crean usuarios fallan con `ORA-01950` si no se
  pone `USERS` mientras duran (`ALTER DATABASE DEFAULT TABLESPACE`), y hay que devolverlo después.
- **[banco/dorados de Oracle]**: necesitan un usuario llamado `BENCH`, y otro distinto en `UTIL_BBDD_TEST_ORACLE_ADMIN_URL`.
