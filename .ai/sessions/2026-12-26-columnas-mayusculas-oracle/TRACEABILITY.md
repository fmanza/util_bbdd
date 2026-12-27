# TRAZABILIDAD

- id: 2026-12-26-columnas-mayusculas-oracle
- rama: `fix/columnas-mayusculas-10-7-0`, desde `8711c24d` (10.6.0)
- skill: hotfix
- fase: VERSION. Va en la 10.7.0, que se cierra aparte

## Causa y cambio

| Síntoma en Oracle, en la 10.6.0 | Causa | Cambio |
|---|---|---|
| Con `"Foo"` y `FOO` en la tabla, el UPDATE guarda en las dos el valor de una. El INSERT, en tablas con LOB o con `insert_via_tuples_oracle=False` | `:Foo` y `:foo` son el mismo parámetro | `sql_helpers.case_repeated_params` y `value_binds`: esos parámetros van entre comillas (`:"Foo"`) |
| Con clave `("Id", ID)`, el DELETE busca otra fila | Igual | `GenericDeleteStrategy`, con `pk_bind(..., quote=True)` |
| `preview` cuenta mal con esa clave | `:Id_1` e `:id_1`, los nombres que pone SQLAlchemy | `match_count._legacy_count`: nombres que no salen de la columna |
| `dump` con `"nombre"` y `NOMBRE` falla con el destino ya vaciado | SQLAlchemy da a las dos el nombre `nombre` | `dump/_column_match.match_columns` lo rechaza en el análisis |

## Pruebas

- Unitarias: `tests/unit/bulk/test_oracle_case_params.py` y `tests/unit/dump/test_columns_by_exact_name.py`.
- Oracle 23: `tests/integration/test_oracle_exact_column_names.py`. Falla con la 10.6.0.

## Directrices para Futuras IAs

- **[oracle]**: los nombres de parámetro no distinguen mayúsculas si no van entre comillas. Si un parámetro se llama como una columna,
  usar `case_repeated_params` con todos los de la sentencia, también los de la clave.
- **[oracle]**: SQLAlchemy refleja `FOO` y `"foo"` con el mismo nombre (`foo`) y solo cambia `quote`. Una `Table` se queda con una de las dos.
- **[bulk]**: el INSERT de Oracle va por posición, salvo en tablas con LOB, JSON o intervalos. Un caso de Oracle hay que probarlo también
  con una columna `CLOB`.
