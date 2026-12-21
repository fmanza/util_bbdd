| Volumen | Motor | Variante | n | Total (s) | Δ vs baseline | RSS pico (MB) | read | prep_derived | write | counts | constraints_enable | cleanup | indexes_rebuild | analysis | reflect | audit_summary | report | Verificación | Identidad |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| large | postgresql | baseline | 2 | 33,8 | — | 151 | 29,95 | 1,82 | 0,00 | 0,49 | 1,18 | 0,00 | 0,00 | 0,03 | 0,10 | 0,00 | 0,04 | 2/2 | 2/2 |
| large | mysql | baseline | 2 | 67,6 | — | 137 | 50,71 | 12,88 | 0,00 | 0,81 | 2,80 | 0,00 | 0,00 | 0,03 | 0,03 | 0,00 | 0,04 | 2/2 | 2/2 |
| large | mariadb | baseline | 2 | 65,6 | — | 136 | 54,58 | 3,17 | 0,00 | 0,95 | 6,55 | 0,00 | 0,00 | 0,02 | 0,02 | 0,00 | 0,05 | 2/2 | 2/2 |
| large | mssql | baseline | 2 | 91,8 | — | 136 | 47,99 | -42,77 | 84,61 | 0,67 | 0,87 | 0,00 | 0,00 | 0,04 | 0,14 | 0,00 | 0,05 | 2/2 | 2/2 |
| large | oracle | baseline | 2 | 93,6 | — | 147 | 33,23 | -26,78 | 83,83 | 0,44 | 1,65 | 0,00 | 0,00 | 0,15 | 0,11 | 0,00 | 0,05 | 2/2 | 2/2 |

Mediana de las repeticiones sin excepción. Con hilos (solape de lectura, ranges*) las fases se
suman entre hilos: compara solo el total. Verificación = COUNT y SUM(PK) iguales y todas las tablas `success`.
