# H-1 — DataFrame del lector del volcado desde tuplas (PLAN + AUDIT_PLAN)

- Fecha: 2026-12-20 · Rama: `develop` (base `19fe6942`) · Tipo: `perf(dump)`, sin cambio funcional
- Origen: hallazgo H-1 de B-2 (`../2026-12-20-d06-ruta-sin-pandas/NOTAS.md` § 3 y § 5)

## 0. Resumen

`_read_chunks` construye cada lote con `pd.DataFrame(rows, columns=keys, dtype=object)`, donde `rows` son `Row` de
SQLAlchemy 2.1. pandas 3.1 no las trata como tuplas y las recorre por su camino genérico: 9,57 s por 2M filas frente a
0,58 s si antes se convierten a tuplas, con el mismo DataFrame. Medido en el volcado completo (banco `large`, parche
en el proceso): −17 % en MariaDB (76,9 → 63,7 s) y SQL Server (112,7 → 93,8 s); PostgreSQL, MySQL y Oracle dentro del
ruido.

> **Corrección tras IMPLEMENT**: las cifras del volcado de este § 0 y de § 4 venían de la tanda «con tuplas» de B-2,
> que no aplicaba el parche (ver `TRACEABILITY.md`). El A/B válido da −33 % PostgreSQL, −20 % MariaDB, −16 % Oracle,
> −9 % MySQL y SQL Server sin cambio. El plan no cambia.

## 1. Contraste con el código real

| Hecho | Dónde | Consecuencia |
|---|---|---|
| Único `pd.DataFrame` construido desde filas en `src/` | `src/util_bbdd/dump/_source_reader.py:33` | Un solo punto de cambio |
| Lo usan la lectura normal y la de rangos | `src/util_bbdd/dump/orchestrator.py:1313` y `:1418` | Las dos rutas ganan sin tocarlas |
| `orchestrator` re-exporta `_read_chunks`; los tests lo parchean por ese nombre | docstring de `_source_reader.py`; `tests/unit/dump/test_prefetch.py`, `test_orchestrator.py` y otros 4 | La firma y el tipo de retorno no cambian |
| PD-05: `dtype=object` para no alterar valores del driver | docstring de `_read_chunks` | Se mantiene `dtype=object` (pandas 3 infiere `str` sin él) |

## 2. PLAN

| Paso | Cambio | Fichero |
|---|---|---|
| P1 | `pd.DataFrame(list(map(tuple, rows)), columns=keys, dtype=object)` y una línea en el docstring con la medida y la referencia a B-2 | `src/util_bbdd/dump/_source_reader.py` |
| P2 | Test: con filas `Row` reales (SQLite en memoria, tipos `INTEGER`, `TEXT`, `NUMERIC`, `BLOB`, `NULL`, nombres de columna repetidos), el DataFrame de `_read_chunks` es igual (`equals` y `dtypes` todos `object`) al de las filas tal cual, y los valores conservan su tipo de Python (`Decimal`, `bytes`, `None`) | `tests/unit/dump/test_source_reader_tuples.py` (nuevo) |
| P3 | CHANGELOG `[Unreleased]` → «Rendimiento» | `CHANGELOG.md` |
| P4 | Verificación: `ruff`, `mypy`, `pytest` completo; contra el banco, `tests/integration/test_dump_type_fidelity.py` y el banco `large` baseline `--repeat 2` de los 5 motores con el código cambiado (sin parche), comparado con `../2026-12-20-d06-ruta-sin-pandas/results/` | `build/logs/`, `build/bench/h1/` |

Fuera de alcance: la ruta sin pandas (D-06, cerrada), cambiar `_typed_chunks`, `_rebatch` o la escritura, y H-2.

## 3. Decisiones para el usuario

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-1 | Versión | a) PATCH 9.2.2 al terminar; b) dejarlo en `[Unreleased]` para la próxima versión | **b)**: cambio interno sin urgencia; la web no lo necesita para nada concreto |

## 4. Estrategia de pruebas

- Unitario nuevo (P2) sin BD externa; los tests de `dump/` existentes siguen pasando sin cambios (misma firma).
- Integración contra el banco: fidelidad de tipos del volcado (los valores llegan igual a los 5 motores).
- Rendimiento: el banco `large` con el código real debe reproducir lo medido con el parche (MariaDB y SQL Server
  ≈ −17 %; el resto sin empeorar más allá del ruido de 2 repeticiones).

## Riesgos funcionales

| Riesgo | Mitigación |
|---|---|
| `tuple(row)` cambia algún valor | `Row` es inmutable y `tuple()` solo copia referencias; P2 compara con `equals` y tipos de Python |
| Nombres de columna repetidos | `keys` no cambia; P2 lo cubre |

## Riesgos técnicos

| Riesgo | Mitigación |
|---|---|
| Memoria: una lista de tuplas más por lote | Una lista de `chunk_size` referencias, liberada al construir el DataFrame; el banco mide el RSS pico |
| Una versión futura de pandas o SQLAlchemy vuelve rápido el camino de `Row` | Sin efecto: la conversión cuesta 0,20 s por 2M filas |

## Riesgos de seguridad

Ninguno: no cambia qué se lee ni cómo se escribe.

## Simplificaciones posibles

Ninguna: es el cambio mínimo.

## Veredicto AUDIT_PLAN

GO, a falta de la aprobación del usuario y de D-1.
