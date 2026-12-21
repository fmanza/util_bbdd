# Banco de pruebas bulk

- Fecha: 2026-12-20T20:08:41 · Python 3.15.3 · pandas 3.1.2 · SQLAlchemy 2.1.10 · chunk_size auto · repeticiones 1

| Motor | Servidor | Driver |
|---|---|---|
| oracle | 23.26.4.0.0 | oracle+oracledb |

| Motor | Operación | Filas | Variante | Mediana (s) | Filas/s | vs baseline | OK/Error | Error |
|---|---|---|---|---|---|---|---|---|
| oracle | insert | 1,000,000 | oracle-sqlalchemy | 16.249 | 61,543 |  | 1/0 |  |

`vs baseline` > 1 significa que la variante es más rápida que `baseline`.
