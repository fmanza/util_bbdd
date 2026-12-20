# TRAZABILIDAD

## Metadatos de la sesión

- id: 2026-12-20-d06-ruta-sin-pandas
- fecha: 2026-12-20
- rama: develop (código de `v9.2.0`; medido antes y después de publicar `v9.2.1`, que no toca la ruta medida)
- skill: spike `perf:` (Fase B, B-2)
- fase: medición, sin cambios en `src/` ni `tests/`

## Solicitud recibida

Ver `00_REQUEST.md`: volver a medir D-06 (ruta del volcado sin pandas) con el método de Q8 y compararlo con Q8.

## Contexto aportado

- `../2026-12-20-ola16-pendientes/PLAN_AUDIT_PLAN.md` § 4 (B-2, condiciones de entrada y salida).
- `../2026-09-26z-q8-medicion/NOTAS.md` y `q8_pandas_cost.py` (método y cifras de Q8).
- Banco Docker de `docker-compose.bench.yml`; URLs compuestas en tiempo de ejecución desde las variables de los
  contenedores (D-1 = b; la clave no se escribe ni se muestra).

## Resumen de lo ejecutado por la IA

- `scripts/b2_run.sh`: preparación `large` de los 5 motores (SQL Server dio el error 802 de memoria en un primer
  intento con todos los motores a la vez; se repitió solo SQL Server y Oracle), `bench_dump.py run --variants baseline
  --repeat 2`, `summarize` y `q8_pandas_cost.py` de Q8 sin cambios.
- El paso `df` salió 16–19 veces más lento que en Q8; repetido en reposo en PostgreSQL con el mismo resultado.
- `scripts/df_micro.py` y `scripts/df_row.py`: la causa es construir el DataFrame desde filas `Row` de SQLAlchemy 2.1
  (9,57 s por 2M filas) en lugar de tuplas (0,58 s), con el mismo resultado.
- `scripts/b2_tuplas.sh` + `scripts/bench_tuplas.py`: el banco completo con `_read_chunks` parcheado en el proceso para
  usar tuplas: −17 % en MariaDB y SQL Server; PostgreSQL, MySQL y Oracle dentro del ruido.
- Informe y comparación con Q8 en `NOTAS.md`.

## Artefactos generados

| Artefacto | Ruta | Estado |
|---|---|---|
| Informe y comparación con Q8 | `NOTAS.md` | completado |
| Scripts de la medición | `scripts/` | completado |
| Resultados (hoy) | `results/` (`summary.md`, `results.jsonl`, `run.log`, `q8_pandas_cost*.txt`, `df_*.txt`) | completado |
| Resultados (con tuplas) | `results/tuplas/` | completado |

## Directrices para Futuras IAs

- **[dump/lectura]**: `pd.DataFrame(rows, dtype=object)` con filas `Row` de SQLAlchemy 2.1 y pandas 3.1 cuesta
  ≈ 4,8 µs por fila (16 veces lo que cuesta desde tuplas); el único sitio es `dump/_source_reader.py:_read_chunks`.
- **[dump/rendimiento]**: con el GIL, la CPU del hilo lector no siempre está en el camino crítico: en PostgreSQL quitar
  17 s de CPU de `df` no cambió el total; en MariaDB y SQL Server lo bajó un 17 %. Mide el total, no sumes fases.
- **[banco]**: 5 motores con datos `large` más Oracle 11 y la web en una VM de Docker de 7,6 GiB dejan a SQL Server
  sin memoria (error 802) al preparar; prepara los motores en tandas y para los contenedores que no se usen.
- **[banco/pandas 3]**: `pd.DataFrame({col: np.array(..., dtype=object)})` sin `dtype=object` infiere `str` en las
  columnas de texto; compara siempre `dtypes` al probar construcciones alternativas.
- **[Q8/D-06]**: las cifras absolutas de Q8 (2026-09, Python 3.12) no son comparables con las de hoy; compara solo
  dentro de la misma tanda.

## Veredicto final

Veredicto: D-06 CERRADA (la cota de la ruta sin pandas, ≈ 10 % en PostgreSQL y 3–5 % en el resto, no supera la
condición de salida). Hallazgo H-1 (tuplas antes del DataFrame, −17 % en MariaDB y SQL Server) y pregunta abierta
H-2 (totales 2–3× Q8) pendientes de decisión del usuario.
