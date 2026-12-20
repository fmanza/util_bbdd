| Volumen | Motor | Variante | n | Total (s) | Δ vs baseline | RSS pico (MB) | read | prep_derived | write | counts | constraints_enable | cleanup | indexes_rebuild | analysis | reflect | audit_summary | report | Verificación | Identidad |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| large | postgresql | baseline | 2 | 28,3 | — | 167 | 15,74 | 7,75 | 0,00 | 1,72 | 2,52 | 0,00 | 0,00 | 0,04 | 0,13 | 0,00 | 0,10 | 2/2 | 2/2 |
| large | mysql | baseline | 2 | 83,0 | — | 142 | 51,60 | 26,97 | 0,00 | 0,82 | 3,00 | 0,00 | 0,00 | 0,06 | 0,03 | 0,00 | 0,06 | 2/2 | 2/2 |
| large | mariadb | baseline | 2 | 59,9 | — | 142 | 36,78 | 14,70 | 0,00 | 1,03 | 6,92 | 0,00 | 0,00 | 0,04 | 0,03 | 0,00 | 0,05 | 2/2 | 2/2 |
| large | mssql | baseline | 2 | 101,0 | — | 139 | 35,57 | -29,71 | 92,59 | 0,77 | 1,09 | 0,00 | 0,00 | 0,12 | 0,17 | 0,00 | 0,05 | 2/2 | 2/2 |
| large | oracle | baseline | 2 | 79,0 | — | 146 | 14,08 | 59,02 | 0,00 | 0,71 | 2,09 | 0,00 | 0,00 | 0,60 | 0,16 | 0,00 | 0,05 | 2/2 | 2/2 |

Mediana de las repeticiones sin excepción. Con hilos (solape de lectura, ranges*) las fases se
suman entre hilos: compara solo el total. Verificación = COUNT y SUM(PK) iguales y todas las tablas `success`.
