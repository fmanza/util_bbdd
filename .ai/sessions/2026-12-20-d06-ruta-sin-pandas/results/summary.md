| Volumen | Motor | Variante | n | Total (s) | Δ vs baseline | RSS pico (MB) | read | prep_derived | write | counts | constraints_enable | cleanup | indexes_rebuild | analysis | reflect | audit_summary | report | Verificación | Identidad |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| large | postgresql | baseline | 2 | 36,4 | — | 155 | 32,27 | 2,00 | 0,00 | 0,67 | 1,04 | 0,00 | 0,00 | 0,04 | 0,12 | 0,00 | 0,08 | 2/2 | 2/2 |
| large | mysql | baseline | 2 | 72,5 | — | 139 | 55,48 | 12,70 | 0,00 | 0,93 | 2,88 | 0,00 | 0,00 | 0,04 | 0,03 | 0,00 | 0,05 | 2/2 | 2/2 |
| large | mariadb | baseline | 2 | 76,9 | — | 138 | 63,41 | 4,84 | 0,00 | 1,00 | 7,23 | 0,00 | 0,00 | 0,03 | 0,03 | 0,00 | 0,06 | 2/2 | 2/2 |
| large | mssql | baseline | 2 | 112,7 | — | 138 | 51,25 | -45,34 | 104,50 | 0,64 | 0,92 | 0,00 | 0,00 | 0,15 | 0,26 | 0,00 | 0,05 | 2/2 | 2/2 |
| large | oracle | baseline | 2 | 96,0 | — | 149 | 35,75 | -28,79 | 81,34 | 1,20 | 2,05 | 0,00 | 0,00 | 1,36 | 0,20 | 0,00 | 0,05 | 2/2 | 2/2 |

Mediana de las repeticiones sin excepción. Con hilos (solape de lectura, ranges*) las fases se
suman entre hilos: compara solo el total. Verificación = COUNT y SUM(PK) iguales y todas las tablas `success`.
