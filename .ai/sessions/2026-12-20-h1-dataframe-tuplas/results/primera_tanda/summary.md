| Volumen | Motor | Variante | n | Total (s) | Δ vs baseline | RSS pico (MB) | read | prep_derived | write | counts | constraints_enable | cleanup | indexes_rebuild | analysis | reflect | audit_summary | report | Verificación | Identidad |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| large | postgresql | baseline | 2 | 22,5 | — | 164 | 14,16 | 6,26 | 0,00 | 0,95 | 0,83 | 0,00 | 0,00 | 0,02 | 0,10 | 0,00 | 0,04 | 2/2 | 2/2 |
| large | mysql | baseline | 2 | 60,5 | — | 139 | 33,86 | 22,66 | 0,00 | 0,89 | 2,73 | 0,00 | 0,00 | 0,04 | 0,02 | 0,00 | 0,05 | 2/2 | 2/2 |
| large | mariadb | baseline | 2 | 53,9 | — | 138 | 34,49 | 11,52 | 0,00 | 0,93 | 6,62 | 0,00 | 0,00 | 0,02 | 0,02 | 0,00 | 0,05 | 2/2 | 2/2 |
| large | mssql | baseline | 2 | 92,8 | — | 138 | 32,93 | -27,70 | 85,44 | 0,68 | 0,85 | 0,00 | 0,00 | 0,15 | 0,18 | 0,00 | 0,05 | 2/2 | 2/2 |
| large | oracle | baseline | 2 | 81,2 | — | 149 | 17,25 | -10,98 | 70,77 | 0,52 | 2,14 | 0,00 | 0,00 | 0,12 | 0,12 | 0,00 | 0,05 | 2/2 | 2/2 |

Mediana de las repeticiones sin excepción. Con hilos (solape de lectura, ranges*) las fases se
suman entre hilos: compara solo el total. Verificación = COUNT y SUM(PK) iguales y todas las tablas `success`.
