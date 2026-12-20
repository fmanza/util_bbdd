| Volumen | Motor | Variante | n | Total (s) | Δ vs baseline | RSS pico (MB) | read | prep_derived | write | counts | constraints_enable | cleanup | indexes_rebuild | analysis | reflect | audit_summary | report | Verificación | Identidad |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| large | postgresql | baseline | 2 | 22,6 | — | 163 | 14,46 | 6,25 | 0,00 | 0,50 | 1,12 | 0,00 | 0,00 | 0,03 | 0,11 | 0,00 | 0,04 | 2/2 | 2/2 |
| large | mysql | baseline | 2 | 61,3 | — | 139 | 34,08 | 23,26 | 0,00 | 0,81 | 2,80 | 0,00 | 0,00 | 0,04 | 0,02 | 0,00 | 0,05 | 2/2 | 2/2 |
| large | mariadb | baseline | 2 | 52,5 | — | 139 | 33,91 | 10,73 | 0,00 | 0,92 | 6,58 | 0,00 | 0,00 | 0,03 | 0,02 | 0,00 | 0,05 | 2/2 | 2/2 |
| large | mssql | baseline | 2 | 91,2 | — | 138 | 32,63 | -27,50 | 83,97 | 0,68 | 0,84 | 0,00 | 0,00 | 0,09 | 0,16 | 0,00 | 0,04 | 2/2 | 2/2 |
| large | oracle | baseline | 2 | 78,7 | — | 149 | 17,77 | -11,39 | 69,08 | 0,47 | 1,56 | 0,00 | 0,00 | 0,20 | 0,17 | 0,00 | 0,04 | 2/2 | 2/2 |

Mediana de las repeticiones sin excepción. Con hilos (solape de lectura, ranges*) las fases se
suman entre hilos: compara solo el total. Verificación = COUNT y SUM(PK) iguales y todas las tablas `success`.
