| Volumen | Motor | Variante | n | Total (s) | Δ vs baseline | RSS pico (MB) | read | prep_derived | write | counts | constraints_enable | cleanup | indexes_rebuild | analysis | reflect | audit_summary | report | Verificación | Identidad |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| large | postgresql | baseline | 2 | 35,7 | — | 157 | 32,00 | 1,86 | 0,00 | 0,65 | 0,84 | 0,00 | 0,00 | 0,03 | 0,12 | 0,00 | 0,05 | 2/2 | 2/2 |
| large | mysql | baseline | 2 | 68,3 | — | 138 | 51,76 | 12,30 | 0,00 | 0,92 | 2,91 | 0,00 | 0,00 | 0,03 | 0,02 | 0,00 | 0,04 | 2/2 | 2/2 |
| large | mariadb | baseline | 2 | 63,7 | — | 138 | 52,02 | 3,85 | 0,00 | 0,88 | 6,60 | 0,00 | 0,00 | 0,03 | 0,02 | 0,00 | 0,06 | 2/2 | 2/2 |
| large | mssql | baseline | 2 | 93,8 | — | 138 | 48,29 | -43,04 | 86,58 | 0,71 | 0,82 | 0,00 | 0,00 | 0,05 | 0,13 | 0,00 | 0,04 | 2/2 | 2/2 |
| large | oracle | baseline | 2 | 93,9 | — | 149 | 33,38 | -27,02 | 84,31 | 0,47 | 1,72 | 0,00 | 0,00 | 0,13 | 0,10 | 0,00 | 0,06 | 2/2 | 2/2 |

Mediana de las repeticiones sin excepción. Con hilos (solape de lectura, ranges*) las fases se
suman entre hilos: compara solo el total. Verificación = COUNT y SUM(PK) iguales y todas las tablas `success`.
