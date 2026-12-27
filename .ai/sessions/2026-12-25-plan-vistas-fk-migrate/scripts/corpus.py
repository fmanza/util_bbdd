"""Corpus de vistas por motor origen: cada expresión es una vista ``SELECT id, <expr> AS r FROM e`` o una consulta."""

T = {
    "mysql": dict(i="INT", v="VARCHAR(50)", d="DATE", dt="DATETIME", ts="DATETIME(6)", n="DECIMAL(10,2)"),
    "postgresql": dict(i="INT", v="VARCHAR(50)", d="DATE", dt="TIMESTAMP(0)", ts="TIMESTAMP(6)", n="NUMERIC(10,2)"),
    "sqlserver": dict(i="INT", v="VARCHAR(50)", d="DATE", dt="DATETIME", ts="DATETIME2(6)", n="DECIMAL(10,2)"),
    "oracle": dict(i="NUMBER(10)", v="VARCHAR2(50)", d="DATE", dt="DATE", ts="TIMESTAMP(6)", n="NUMBER(10,2)"),
}
T["mariadb"] = T["mysql"]
# id, nombre, dept, alta (día), ini, fin (fecha y hora), ts, sal
ROWS = [
    (1, "Ana", 10, "2024-01-31", "2024-01-01 23:00:00", "2024-01-02 01:00:00", "2024-01-01 23:00:00.250000", "12.34"),
    (2, "Luis", 10, "2024-02-29", "2024-02-29 08:15:30", "2024-03-31 10:45:00", "2024-02-29 08:15:30.500000", "1.55"),
    (3, "Eva", 20, "2023-12-31", "2023-12-31 23:59:59", "2024-01-01 00:00:01", "2023-12-31 23:59:59.900000", "250.00"),
    (4, "Juan", 20, "2024-03-05", "2024-03-05 00:00:00", "2024-03-15 12:00:00", "2024-03-05 00:00:00.000000", "-20.25"),
    (5, "Rosa", 30, "2024-05-15", "2024-05-15 13:30:00", "2025-05-14 13:30:00", "2024-05-15 13:30:00.123456", "250.00"),
]
COLS = ["id", "nombre", "dept", "alta", "ini", "fin", "ts", "sal"]

_my = {
    "h2": "ini + INTERVAL 2 HOUR", "m30": "ini - INTERVAL 30 MINUTE", "s90": "ini + INTERVAL 90 SECOND",
    "sem1": "ini + INTERVAL 1 WEEK", "tri1": "ini + INTERVAL 1 QUARTER", "mes1": "ini + INTERVAL 1 MONTH",
    "mes1_dia": "alta + INTERVAL 1 MONTH", "anio1": "alta + INTERVAL 1 YEAR", "dia1": "ini + INTERVAL 1 DAY",
    "dia1_dia": "alta + INTERVAL 1 DAY", "h2_dia": "alta + INTERVAL 2 HOUR", "compuesto": "ini + INTERVAL '1:30' HOUR_MINUTE",
    "cadena": "ini - INTERVAL 1 DAY + INTERVAL 2 HOUR", "ts_dia": "ts + INTERVAL 1 DAY",
    "dd": "DATEDIFF(fin, ini)", "td_hora": "TIMESTAMPDIFF(HOUR, ini, fin)", "td_mes": "TIMESTAMPDIFF(MONTH, ini, fin)",
    "td_dia": "TIMESTAMPDIFF(DAY, ini, fin)", "fmt": "DATE_FORMAT(ini, '%Y-%m')", "fmt_hora": "DATE_FORMAT(ini, '%H:%i')",
    "dec_sin": "CAST(sal * 1.21 AS DECIMAL)", "dec_1": "CAST(sal AS DECIMAL(10,1))", "entero": "CAST(sal AS SIGNED)",
    "char3": "CAST(nombre AS CHAR(3))", "solo_dia": "DATE(ini)", "hora": "HOUR(ini)", "anio": "YEAR(ini)",
    "fin_mes": "LAST_DAY(alta)", "division": "sal / 3", "semana": "WEEK(ini)", "dia_sem": "DAYOFWEEK(ini)",
}
_pg = {
    "h2": "ini + INTERVAL '2 hours'", "compuesto": "ini + INTERVAL '1 day 2 hours'", "mes1": "ini + INTERVAL '1 month'",
    "mes1_dia": "alta + INTERVAL '1 month'", "dia1_dia": "alta + 1", "cadena_dia": "alta - 1 + 1", "h2_dia": "alta + INTERVAL '2 hours'",
    "resta_dia": "fin::date - ini::date", "epoch_h": "EXTRACT(EPOCH FROM fin - ini) / 3600", "resta_ts": "fin - ini",
    "fmt": "to_char(ini, 'YYYY-MM')", "fmt_hora": "to_char(ini, 'YYYY-MM-DD HH24:MI')", "fmt_num": "to_char(sal, 'FM999990.00')",
    "fmt_dia": "to_char(alta, 'DD/MM/YYYY')", "num_sin": "(sal * 1.21)::numeric", "num_col": "sal::numeric", "num_1": "sal::numeric(8,1)",
    "entero": "sal::int", "division": "sal / 3", "trunc_mes": "date_trunc('month', ini)", "trunc_dia": "date_trunc('day', ini)",
    "hora": "date_part('hour', ini)", "a_fecha": "to_date(to_char(ini,'YYYY-MM-DD'), 'YYYY-MM-DD')", "solo_dia": "ini::date",
    "texto_num": "sal::text", "vc2": "nombre::varchar(2)", "dow": "EXTRACT(dow FROM ini)", "semana": "EXTRACT(week FROM ini)",
}
_ss = {f"dd_{u}": f"DATEDIFF({u}, ini, fin)" for u in ("second", "minute", "hour", "day", "week", "month", "quarter", "year")}
_ss |= {f"da_{u}": f"DATEADD({u}, 2, ini)" for u in ("second", "minute", "hour", "day", "week", "month", "quarter", "year")}
_ss |= {
    "da_neg": "DATEADD(MINUTE, -30, ini)", "da_mes_dia": "DATEADD(month, 1, alta)", "mas1": "ini + 1", "medio": "ini + 0.5", "cadena": "ini - 1 + 1",
    "dec_sin": "CAST(sal * 1.21 AS DECIMAL)", "num_sin": "CAST(sal AS NUMERIC)", "dec_1": "CAST(sal AS DECIMAL(10,1))",
    "conv120": "CONVERT(VARCHAR(10), ini, 120)", "conv126": "CONVERT(VARCHAR(7), ini, 126)", "conv103": "CONVERT(VARCHAR(10), ini, 103)",
    "conv112": "CONVERT(CHAR(8), ini, 112)", "fmt": "FORMAT(ini, 'yyyy-MM')", "solo_dia": "CAST(ini AS DATE)", "trunc_viejo": "DATEADD(day, DATEDIFF(day, 0, ini), 0)",
    "hora": "DATEPART(HOUR, ini)", "fin_mes": "EOMONTH(alta)", "vc2": "CAST(nombre AS VARCHAR(2))", "entero": "CAST(sal AS INT)", "division": "sal / 3",
    "anio": "YEAR(ini)", "dw": "DATEPART(weekday, ini)",
}
_ora = {
    "mas1": "ini + 1", "hora1": "ini + 1/24", "min30": "ini + INTERVAL '30' MINUTE", "h2": "ini + INTERVAL '2' HOUR", "medio": "ini + 0.5",
    "resta": "fin - ini", "horas": "(fin - ini) * 24", "resta_trunc": "TRUNC(fin) - TRUNC(ini)", "redondeo": "ROUND((fin - ini) * 24, 2)",
    "trunc": "TRUNC(ini)", "trunc_mes": "TRUNC(ini, 'MM')", "cadena": "ini - 1 + 1", "fin_dia": "TRUNC(ini) + 1 - 1/86400",
    "addm": "ADD_MONTHS(ini, 1)", "addm_dia": "ADD_MONTHS(alta, 1)", "mb": "ROUND(MONTHS_BETWEEN(fin, ini), 4)", "ultimo": "LAST_DAY(alta)",
    "numtods": "ini + NUMTODSINTERVAL(2, 'HOUR')", "ts1": "ts + 1", "ts_int": "ts + INTERVAL '1' DAY", "fmt": "TO_CHAR(ini, 'YYYY-MM')",
    "fmt_hora": "TO_CHAR(ini, 'YYYY-MM-DD HH24:MI')", "fmt_num": "TO_CHAR(sal, 'FM999990.00')", "num_sin": "CAST(sal * 1.21 AS NUMBER)",
    "num_1": "CAST(sal AS NUMBER(8,1))", "division": "sal / 3", "a_num": "TO_NUMBER('12.5') + sal", "hora": "EXTRACT(HOUR FROM ts)", "anio": "EXTRACT(YEAR FROM ini)",
    "a_fecha": "TO_DATE('2024-01-15 10:30', 'YYYY-MM-DD HH24:MI')", "dias_vida": "CASE WHEN fin - ini > 0.5 THEN 1 ELSE 0 END", "mes1": "ini + INTERVAL '1' MONTH", "col_n": "ini + id / 24",
}
_q_ora = {
    "rn_count": "SELECT 1 AS id, COUNT(*) AS r FROM e WHERE ROWNUM <= 1", "rn_sum": "SELECT 1 AS id, SUM(dept) AS r FROM e WHERE ROWNUM < 4",
    "rn_group": "SELECT 1 AS id, COUNT(*) AS r FROM e WHERE ROWNUM <= 2 GROUP BY 1.0 + 0", "rn_distinct": "SELECT DISTINCT 1 AS id, sal * 0 AS r FROM e WHERE ROWNUM <= 1 AND id < 3",
    "rn_window": "SELECT id, COUNT(*) OVER () AS r FROM e WHERE ROWNUM <= 2", "rn_having": "SELECT 1 AS id, COUNT(*) AS r FROM e WHERE ROWNUM <= 2 HAVING COUNT(*) > 2",
    "rn_top": "SELECT * FROM (SELECT id, sal AS r FROM e ORDER BY id) WHERE ROWNUM <= 2", "rn_top_count": "SELECT 1 AS id, COUNT(*) AS r FROM (SELECT id FROM e ORDER BY id) WHERE ROWNUM <= 2",
    "rn_escalar": "SELECT id, (SELECT COUNT(*) FROM e x WHERE x.dept = e.dept AND ROWNUM <= 1) AS r FROM e", "rn_exists": "SELECT id, sal AS r FROM e WHERE EXISTS (SELECT 1 FROM e x WHERE x.dept = e.dept AND x.id <> e.id AND ROWNUM <= 1)",
    "rn_simple": "SELECT id, sal AS r FROM e WHERE id = 1 AND ROWNUM <= 5",
    "ff_pct": "SELECT id, sal AS r FROM e ORDER BY id FETCH FIRST 40 PERCENT ROWS ONLY", "ff_ties": "SELECT id, sal AS r FROM e ORDER BY sal DESC FETCH FIRST 1 ROWS WITH TIES",
    "ff": "SELECT id, sal AS r FROM e ORDER BY id FETCH FIRST 2 ROWS ONLY", "ff_off": "SELECT id, sal AS r FROM e ORDER BY id OFFSET 1 ROWS FETCH NEXT 2 ROWS ONLY",
    "sysdate": "SELECT id, CASE WHEN SYSDATE - 1 < SYSDATE THEN 1 ELSE 0 END AS r FROM e",
}
_q_ss = {
    "top100pct": "SELECT TOP 100 PERCENT id, sal AS r FROM e ORDER BY id", "top40pct": "SELECT TOP 40 PERCENT id, sal AS r FROM e ORDER BY id",
    "ties": "SELECT TOP 1 WITH TIES id, sal AS r FROM e ORDER BY sal DESC", "top2": "SELECT TOP 2 id, sal AS r FROM e ORDER BY id",
    "off": "SELECT id, sal AS r FROM e ORDER BY id OFFSET 1 ROWS FETCH NEXT 2 ROWS ONLY", "top_sub": "SELECT id, r FROM (SELECT TOP 100 PERCENT id, sal AS r FROM e ORDER BY id) x",
    "hoy": "SELECT id, CASE WHEN GETDATE() - 1 < GETDATE() THEN 1 ELSE 0 END AS r FROM e", "top_count": "SELECT TOP 1 1 AS id, COUNT(*) AS r FROM e",
    "concat": "SELECT id, RIGHT(nombre, 2) + LEFT(nombre, 1) AS r FROM e",
}
_q_pg = {
    "limit": "SELECT id, sal AS r FROM e ORDER BY id LIMIT 2", "ties": "SELECT id, sal AS r FROM e ORDER BY sal DESC FETCH FIRST 1 ROWS WITH TIES",
    "dist_on": "SELECT DISTINCT ON (dept) id, sal AS r FROM e ORDER BY dept, id DESC", "filtro": "SELECT dept AS id, COUNT(*) FILTER (WHERE sal > 5) AS r FROM e GROUP BY dept",
    "hoy": "SELECT id, CASE WHEN CURRENT_DATE - 1 < CURRENT_DATE THEN 1 ELSE 0 END AS r FROM e",
}
_q_my = {
    "limit": "SELECT id, sal AS r FROM e ORDER BY id LIMIT 2", "limit_off": "SELECT id, sal AS r FROM e ORDER BY id LIMIT 1, 2",
    "hoy": "SELECT id, CASE WHEN NOW() - INTERVAL 1 DAY < NOW() THEN 1 ELSE 0 END AS r FROM e",
}
for _d in (_my, _pg, _ss, _ora): _d |= {"div_ent": "id / 2", "div_cte": "7 / 2"}
_ora |= {"div_dia": "ini + id / 24"}
# Vistas sobre vistas (``aa_base`` se crea la primera), subconsultas, CTE, agregados y tipos mezclados.
_base = {"aa_base": "SELECT id, ini, fin, alta, sal AS r FROM e"}
_q_my |= _base | {"vv_dia": "SELECT id, ini + INTERVAL 1 DAY AS r FROM v_aa_base", "vv_hora_dia": "SELECT id, alta + INTERVAL 2 HOUR AS r FROM v_aa_base", "vv_dd": "SELECT id, DATEDIFF(fin, ini) AS r FROM v_aa_base",
    "sub_h": "SELECT id, i + INTERVAL 2 HOUR AS r FROM (SELECT id, ini AS i FROM e) x", "maxi": "SELECT dept AS id, MAX(ini) + INTERVAL 1 DAY AS r FROM e GROUP BY dept", "dd_lit": "SELECT id, DATEDIFF(ini, '2024-01-15') AS r FROM e"}
_q_ss |= _base | {"vv_h": "SELECT id, DATEADD(HOUR, 1, ini) AS r FROM v_aa_base", "vv_dd": "SELECT id, DATEDIFF(DAY, ini, fin) AS r FROM v_aa_base", "dd_lit": "SELECT id, DATEDIFF(DAY, '2024-01-01', ini) AS r FROM e",
    "dd_isnull": "SELECT id, DATEDIFF(HOUR, ISNULL(ini, fin), fin) AS r FROM e", "cte": "WITH c AS (SELECT id, ini AS i FROM e) SELECT id, DATEADD(DAY, 1, i) AS r FROM c",
    "maxi": "SELECT dept AS id, DATEDIFF(DAY, MIN(ini), MAX(fin)) AS r FROM e GROUP BY dept", "da_col": "SELECT id, DATEADD(DAY, dept, ini) AS r FROM e",
    "top100_125": "SELECT TOP 100 PERCENT a.id * 100 + b.id * 10 + c.id AS id, a.sal AS r FROM e a CROSS JOIN e b CROSS JOIN e c ORDER BY a.id"}
_q_ora |= _base | {"vv_h": "SELECT id, ini + 1/24 AS r FROM v_aa_base", "vv_resta": "SELECT id, (fin - ini) * 24 AS r FROM v_aa_base", "nvl_sys": "SELECT id, NVL(fin, SYSDATE) - ini AS r FROM e",
    "maxi": "SELECT dept AS id, MAX(fin) - MIN(ini) AS r FROM e GROUP BY dept", "mas_col": "SELECT id, ini + dept AS r FROM e", "lit_d": "SELECT id, ini - DATE '2024-01-01' AS r FROM e",
    "dec_ent": "SELECT id, CAST(sal AS INTEGER) AS r FROM e", "donde": "SELECT id, sal AS r FROM e WHERE fin - ini > 0.5"}
_q_pg |= _base | {"vv_dia": "SELECT id, alta + 1 AS r FROM v_aa_base", "vv_h": "SELECT id, ini + INTERVAL '3 hours' AS r FROM v_aa_base", "maxi": "SELECT dept AS id, MAX(alta) - MIN(alta) AS r FROM e GROUP BY dept", "mas_col": "SELECT id, alta + dept AS r FROM e",
    "vv_vista": "SELECT id, ini - INTERVAL '1 day' AS r FROM v_vv_h0", "vv_h0": "SELECT id, ini + INTERVAL '3 hours' AS ini FROM v_aa_base"}
_q_my |= {"lit_fecha": "SELECT id, sal AS r FROM e WHERE ini >= CAST('2024-01-15' AS DATE)", "lit_hora": "SELECT id, sal AS r FROM e WHERE ini >= CAST('2024-01-15 10:30:00' AS DATETIME)"}
_q_pg |= {"lit_fecha": "SELECT id, sal AS r FROM e WHERE alta >= '2024-01-15'::date", "lit_hora": "SELECT id, sal AS r FROM e WHERE ini >= '2024-01-15 10:30:00'::timestamp"}
_q_ss |= {"lit_fecha": "SELECT id, sal AS r FROM e WHERE ini >= CAST('2024-01-15' AS DATE)", "lit_hora": "SELECT id, sal AS r FROM e WHERE ini >= CAST('2024-01-15T10:30:00' AS DATETIME2)", "izq": "SELECT id, LEFT(nombre, 2) AS r FROM e"}
# Casos de la revisión independiente (2026-12-26)
_my |= {"hoy_dias": "DATEDIFF(CURDATE(), alta)", "segundo": "SECOND(ts)", "conc": "CONCAT('10', id)", "conc_dia": "CONCAT(nombre, alta)"}
_q_my |= {"cmp": "SELECT id, sal AS r FROM e WHERE ini > '2024-01-01'", "cmp_hora": "SELECT id, sal AS r FROM e WHERE ini BETWEEN '2024-01-01' AND '2024-03-05 00:00:00'", "hoy_filtro": "SELECT id, sal AS r FROM e WHERE alta + INTERVAL 0 DAY <= CURDATE() - INTERVAL 7 DAY"}
_pg |= {"tercio": "1::numeric / 3::numeric", "hoy_dias": "CURRENT_DATE - alta", "segundo": "EXTRACT(second FROM ts)", "conc": "'10' || id", "trunc_anio": "date_trunc('year', alta)", "fmt_seg": "to_char(ini, 'DD-MM-YYYY HH24:MI:SS')", "fmt_mes": "to_char(ini, 'TMMonth')"}
_q_pg |= {"media": "SELECT dept AS id, AVG(CASE WHEN id > 1 THEN 1::numeric ELSE 0::numeric END) AS r FROM e GROUP BY dept", "cmp": "SELECT id, sal AS r FROM e WHERE ini > '2024-01-01'"}
_ss |= {"conv_dia": "CONVERT(DATE, ini)", "conv_ent": "CONVERT(INT, sal)", "flotante": "CAST(123456789 + id AS FLOAT) / 3", "segundo": "DATEPART(second, ts)", "hoy_dias": "DATEDIFF(day, alta, GETDATE())", "conc": "'10' + CAST(id AS VARCHAR(5))"}
_q_ss |= {"cmp": "SELECT id, sal AS r FROM e WHERE ini >= '20240115'"}
_ora |= {"trunc_num": "TRUNC(sal)", "trunc_div": "TRUNC(id / 2) + 1", "nvl2_mas": "NVL2(ini, fin, ini) + 1", "deco_mas": "DECODE(id, 1, ini, fin) + 1", "txt_ent": "TO_CHAR(id)", "conc": "'10' || id", "fmt_min": "TO_CHAR(ini, 'dd/mm/yyyy')", "txt_dec": "TO_CHAR(sal)"}
# Casos de la segunda revisión
_my |= {"conc_ent": "CONCAT('10', CAST(sal AS SIGNED))", "conc_dec": "CONCAT(sal, 'x')", "conc_red": "CONCAT(ROUND(sal, 1), '%')", "conc_div": "CONCAT(ROUND(sal / 3, 2), '%')"}
_q_my |= {"caso_fecha": "SELECT id, CASE alta WHEN '2024-01-31' THEN 1 ELSE 0 END AS r FROM e"}
_pg |= {"conc_ent": "'10' || id::bigint", "conc_red": "round(sal, 1) || '%'", "coal_fecha": "COALESCE(alta, '2024-01-01')"}
_ss |= {"bit": "CAST(1 AS BIT)", "conv_max": "CONVERT(NVARCHAR(MAX), nombre)", "conv_30": "CONVERT(VARCHAR, nombre)", "techo": "ISNULL(CEILING(sal), 0) - 1", "conv_dt": "CONVERT(DATETIME, alta)", "medio": "FLOOR(id) / 2"}
_q_ss |= {"recur": "WITH t AS (SELECT id, 0 AS n FROM e UNION ALL SELECT t.id, n + 1 FROM t WHERE n < 3) SELECT id * 10 + n AS id, n AS r FROM t"}
_ora |= {"conc_ent": "'10' || CAST(sal AS NUMBER(10, 0))", "trunc_nvl": "NVL(TRUNC(sal, 1), 0) + 1"}
_q_ora |= {"tiene": "SELECT dept AS id, SUM(sal) AS r FROM e GROUP BY dept HAVING SUM(sal) - SUM(id) > 0"}
# Casos de la tercera revisión
_my |= {"red_techo": "ROUND(CEIL(id / 3) / 2, 2)", "conc_piso": "CONCAT(FLOOR(id / 3), 'h')", "dt0": "CAST(ini AS DATETIME)"}
_pg |= {"periodo": "(EXTRACT(year FROM ini))::text || '-'::text || lpad((EXTRACT(month FROM ini))::text, 2, '0')", "piso": "floor(id::double precision) / 2"}
_ss |= {"bit_caso": "CAST(CASE WHEN id = 1 THEN 1 ELSE 0 END AS BIT)", "dt2": "CAST(ini AS DATETIME2(0))", "nv": "CONVERT(NVARCHAR(50), id)"}
_ora |= {"cuenta": "REGEXP_COUNT(nombre, 'a') / 2", "red_piso": "ROUND(FLOOR(id / 3) / 2, 2)"}
_q_ora |= {"tiene_cte": "WITH t AS (SELECT dept, sal FROM e) SELECT dept AS id, SUM(sal) AS r FROM t GROUP BY dept HAVING SUM(sal) - 1 > 1"}
_rec = "WITH RECURSIVE t AS (SELECT id, 0 AS n FROM e UNION ALL SELECT id, n + 1 FROM t WHERE n < 3) SELECT id * 10 + n AS id, n AS r FROM t"
_q_my |= {"recur": _rec}
_q_pg |= {"recur": _rec}
_q_ora |= {"recur": "WITH t (id, n) AS (SELECT id, 0 FROM e UNION ALL SELECT id, n + 1 FROM t WHERE n < 3) SELECT id * 10 + n AS id, n AS r FROM t"}
# Casos de la cuarta revisión
_ss |= {"bit_int": "CAST(CASE WHEN CAST(sal AS INT) = 1 THEN 1 ELSE 0 END AS BIT)", "edad": "CAST(FLOOR(DATEDIFF(day, alta, fin) / 365.25) AS VARCHAR(5))"}
_my |= {"dt_dia": "CAST(CAST(ini AS DATETIME) AS DATE)"}
_cte = "WITH e AS (SELECT id, sal FROM e WHERE id > 1) SELECT id, sal AS r FROM e"
_q_my |= {"cte_e": _cte}
_q_pg |= {"cte_e": _cte}
_q_ora |= {"cte_e": _cte}
_q_pg = {k: _q_pg[k] for k in sorted(_q_pg, key=lambda n: (n != "aa_base", n != "vv_h0"))}
_q_my, _q_ss, _q_ora = ({k: q[k] for k in sorted(q, key=lambda n: n != "aa_base")} for q in (_q_my, _q_ss, _q_ora))
def _v(expr, extra): return extra | {k: f"SELECT id, {x} AS r FROM e" for k, x in expr.items()}
VIEWS = {"mysql": _v(_my, _q_my), "mariadb": _v(_my, _q_my), "postgresql": _v(_pg, _q_pg), "sqlserver": _v(_ss, _q_ss), "oracle": _v(_ora, _q_ora)}

# FK hacia UNIQUE (MA-1): restricción, índice único, autorreferencia y compuesta. (tabla, DDL)
OTRAS = {
    # FK hacia un índice único con columnas INCLUDE
    "sqlserver": ["CREATE TABLE px (id INT NOT NULL PRIMARY KEY, cod VARCHAR(50) NOT NULL, otra INT)", "CREATE UNIQUE INDEX px_cod ON px (cod) INCLUDE (otra)",
        "CREATE TABLE hx (id INT NOT NULL PRIMARY KEY, cod VARCHAR(50), CONSTRAINT fk_hx FOREIGN KEY (cod) REFERENCES px (cod))"],
    # la FK nombra las columnas en otro orden que la clave UNIQUE
    "postgresql": ["CREATE TABLE ho (id INT NOT NULL PRIMARY KEY, a INT, b INT, CONSTRAINT fk_ho FOREIGN KEY (b, a) REFERENCES pc (b, a))",
        "CREATE TABLE px (id INT NOT NULL PRIMARY KEY, cod VARCHAR(50) NOT NULL, otra INT)", "CREATE UNIQUE INDEX px_cod ON px (cod) INCLUDE (otra)",
        "CREATE TABLE hx (id INT NOT NULL PRIMARY KEY, cod VARCHAR(50), CONSTRAINT fk_hx FOREIGN KEY (cod) REFERENCES px (cod))"],
    # InnoDB de MariaDB admite una FK hacia un índice no único
    "mysql": ["CREATE TABLE ai (tenant INT NOT NULL, id INT NOT NULL AUTO_INCREMENT, PRIMARY KEY (tenant, id), KEY ix_id (id))"],
    "mariadb": ["CREATE TABLE ai (tenant INT NOT NULL, id INT NOT NULL AUTO_INCREMENT, PRIMARY KEY (tenant, id), KEY ix_id (id))", "CREATE TABLE pn (id INT NOT NULL PRIMARY KEY, cod VARCHAR(50) NOT NULL, KEY pn_cod (cod))",
        "CREATE TABLE hn (id INT NOT NULL PRIMARY KEY, cod VARCHAR(50), CONSTRAINT fk_hn FOREIGN KEY (cod) REFERENCES pn (cod))"],
}
def fk_tables(eng):
    t = T[eng]
    i, v = t["i"], t["v"]
    ix = [] if eng == "oracle" else [f"CREATE TABLE pi_ (id {i} NOT NULL PRIMARY KEY, cod {v} NOT NULL)", "CREATE UNIQUE INDEX pi_cod ON pi_ (cod)",
         f"CREATE TABLE hi_ (id {i} NOT NULL PRIMARY KEY, cod {v} NOT NULL, CONSTRAINT fk_hi FOREIGN KEY (cod) REFERENCES pi_ (cod))"]
    return [f"CREATE TABLE pu (id {i} NOT NULL PRIMARY KEY, cod {v} NOT NULL, CONSTRAINT uq_pu UNIQUE (cod))",
        f"CREATE TABLE hu (id {i} NOT NULL PRIMARY KEY, cod {v} NOT NULL, CONSTRAINT fk_hu FOREIGN KEY (cod) REFERENCES pu (cod))",
        f"CREATE TABLE au (id {i} NOT NULL PRIMARY KEY, cod {v} NOT NULL, sup {v}, CONSTRAINT uq_au UNIQUE (cod), CONSTRAINT fk_au FOREIGN KEY (sup) REFERENCES au (cod))",
        f"CREATE TABLE pc (id {i} NOT NULL PRIMARY KEY, a {i} NOT NULL, b {i} NOT NULL, CONSTRAINT uq_pc UNIQUE (a, b))",
        f"CREATE TABLE hc (id {i} NOT NULL PRIMARY KEY, a {i}, b {i}, CONSTRAINT fk_hc FOREIGN KEY (a, b) REFERENCES pc (a, b))", *ix, *OTRAS.get(eng, [])]
FK_NAMES = {"fk_hu", "fk_au", "fk_hc", "fk_hi"}
