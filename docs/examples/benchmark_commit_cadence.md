# Ejemplo: Benchmark — Impacto de `commit_every_n_chunks`

## 1. Contexto del Ejemplo

Mide el impacto de la cadencia de commits en una carga masiva. En MySQL/MariaDB, sin commits intermedios toda la carga es una transacción: el undo log crece con cada fila sin confirmar y un rollback puede tardar segundos.

Sirve para decidir la cadencia en procesos ETL de alto volumen: `commit_every_n_chunks` acota el undo log y permite reanudar tras un fallo, pero no acelera la carga (ver el resultado con servidores reales en §4).

## 2. Implementación de Referencia

```python
--8<-- "examples/benchmark_commit_cadence.py"
```

## 3. Explicación del Código

**Causa raíz de la degradación**: en MySQL/MariaDB con InnoDB, sin commits intermedios toda la carga corre en una única transacción `BEGIN...COMMIT`. El undo log crece linealmente con el número de filas sin commitear. Cuando el buffer pool (128–256 MB por default) se satura, InnoDB empieza a hacer flush de páginas sucias al disco, incrementando la latencia de cada nueva inserción.

**Solución**: `commit_every_n_chunks=N` emite `COMMIT` cada N lotes, liberando el undo log periódicamente y acotando lo que habría que deshacer tras un fallo.

| InnoDB buffer pool | `commit_every_n_chunks` recomendado | Filas/commit aprox. |
|---|---|---|
| 256 MB | 10 | 50K |
| 1 GB | 20 | 100K |
| 4 GB+ | 50 | 250K |

**Advertencia de atomicidad**: con `commit_every_n_chunks` activo, la carga de cada tabla deja de ser atómica. Un fallo a mitad deja committeados los lotes anteriores. Diseñar la carga con idempotencia o rollback manual si se requiere atomicidad.

**Nota**: el script usa SQLite en memoria para portabilidad; la diferencia entre ambas pruebas es mínima. Las cifras con servidores reales están al final de §4.

## 4. Ejecución y Pruebas

```bash
# Validación sintáctica
python -m py_compile docs/examples/benchmark_commit_cadence.py

# Test rápido (100K filas)
python docs/examples/benchmark_commit_cadence.py --size small

# Test completo (1M filas)
python docs/examples/benchmark_commit_cadence.py --size large
```

Resultado esperado con SQLite in-memory (diferencia mínima; los tiempos dependen de la máquina, con `--size small` en
la revisión de 2026-12-17 fueron 0,52 s y 0,50 s):

```text
Resultados:
  - Sin cadencia: 0.52s
  - Con cadencia: 0.50s
  - Diferencia: +0.01s (+2.3%)
  - Speedup: 1.02×
```

Con servidores reales la cadencia no acelera la carga a 1M filas: medido con el banco, commit cada 20 lotes cuesta
entre ±5 % (PostgreSQL, MySQL, SQL Server, Oracle) y +12 % (MariaDB) frente a la carga atómica (ver
[Benchmarks](../guides/benchmarks.md#checkpoints-reanudacion-y-reintentos)). Su valor es acotar el undo log de
MariaDB/MySQL y poder reanudar tras un fallo.

## 5. Referencias Relacionadas

- **Documentación funcional**: [Operaciones Bulk (CRUD)](../functional/bulk_operations.md) — reglas de negocio sobre transaccionalidad y rendimiento
- **Referencia técnica**: [CRUD Masivo (BulkCrud)](../api/bulk_crud.md) — parámetro `commit_every_n_chunks` en el contrato de entrada
- **Ejemplos relacionados**: [Bulk Insert desde CSV](bulk_insert_csv.md) — inserción básica sin optimización de cadencia
