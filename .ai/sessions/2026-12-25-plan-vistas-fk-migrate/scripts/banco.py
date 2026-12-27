"""Banco del bloque 5. ``src <motor>``: crea el origen, guarda filas nativas y lo leído por el planificador.
``plan [etiqueta]``: genera los planes sin motor. ``dst <motor> [etiqueta]``: crea los planes en el destino y guarda filas.
``cmp [etiqueta]``: compara. Un solo motor arrancado cada vez; contraseña en PLAN_B5_PW."""
import collections, datetime as dt, json, logging, os, pickle, re, sys, time
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
logging.disable(logging.CRITICAL)
from sqlalchemy import URL, create_engine
from sqlalchemy.pool import NullPool
from corpus import COLS, FK_NAMES, ROWS, T, VIEWS, fk_tables
OUT = Path("build/logs/b5"); OUT.mkdir(parents=True, exist_ok=True)
PW = os.environ.get("PLAN_B5_PW", "")
PORT = {"mysql": 23306, "mariadb": 23307, "postgresql": 25432, "sqlserver": 21433, "oracle": 21521}
ENG = list(VIEWS)
def engine(e, db=None):
    drv, user = {"mysql": ("mysql+pymysql", "root"), "mariadb": ("mysql+pymysql", "root"), "postgresql": ("postgresql+psycopg", "postgres"),
        "sqlserver": ("mssql+pymssql", "sa"), "oracle": ("oracle+oracledb", db or "system")}[e]
    q = {"service_name": "FREEPDB1"} if e == "oracle" else {}
    base = None if e == "oracle" else (db or {"postgresql": "postgres", "sqlserver": "master"}.get(e))
    return create_engine(URL.create(drv, user, PW, "127.0.0.1", PORT[e], base, q), isolation_level="AUTOCOMMIT", poolclass=NullPool)
def run(eng, sqls, stop=True):
    errs = []
    c = eng.raw_connection()
    try:
        c.dbapi_connection.autocommit(True) if hasattr(c.dbapi_connection.autocommit, "__call__") else setattr(c.dbapi_connection, "autocommit", True)
        for s in sqls:
            k = c.cursor()
            try: k.execute(s); errs.append(None)
            except Exception as x:
                if stop: raise RuntimeError(f"{s[:200]} -> {x}") from x
                errs.append(" ".join(str(x).split())[:260])
            finally: k.close()
    finally: c.close()
    return errs
def fresh(e, name):
    if e == "oracle":
        run(engine(e), [f"BEGIN EXECUTE IMMEDIATE 'DROP USER {name} CASCADE'; EXCEPTION WHEN OTHERS THEN NULL; END;", f'CREATE USER {name} IDENTIFIED BY "{PW}" QUOTA UNLIMITED ON USERS', f"GRANT CONNECT, RESOURCE, CREATE VIEW, SELECT ANY DICTIONARY TO {name}"])
    else:
        run(engine(e), [f"DROP DATABASE IF EXISTS {name}", f"CREATE DATABASE {name}"])
    return engine(e, name)
def lit(e, kind, v):
    if v is None: return "NULL"
    if kind in ("id", "dept", "sal"): return str(v)
    if e == "oracle" and kind in ("alta", "ini", "fin", "ts"):
        return f"TIMESTAMP '{v if ' ' in v else v + ' 00:00:00'}'"
    if e == "sqlserver" and kind in ("alta", "ini", "fin", "ts"): return f"CAST('{v.replace(' ', 'T')}' AS {'DATE' if kind == 'alta' else 'DATETIME2(6)'})"
    return f"'{v}'"
def inserts(e, table, cols): return [f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(lit(e, k, v) for k, v in zip(COLS, r))})" for r in ROWS]
def norm(v):
    if v is None: return None
    if isinstance(v, bool): return str(int(v))
    if isinstance(v, (int, float, Decimal)): return format(Decimal(str(v)).quantize(Decimal("0.0001"), ROUND_HALF_UP).normalize() + 0, "f")
    if isinstance(v, dt.timedelta): return f"{v.total_seconds():.0f}s"
    if isinstance(v, dt.datetime): return v.date().isoformat() if v.time() == dt.time(0) else v.isoformat(sep=" ")
    if isinstance(v, dt.date): return v.isoformat()
    s = str(v).rstrip()
    try: return format(Decimal(s).quantize(Decimal("0.0001")).normalize() + 0, "f")
    except Exception: return s
def rows(eng, sql):
    c = eng.raw_connection(); k = c.cursor()
    try:
        k.execute(sql); nom = [str(d[0]).lower() for d in k.description]
        i = [nom.index("id"), nom.index("r")] if "r" in nom else range(len(nom))
        return sorted([[norm(r[j]) for j in i] for r in k.fetchall()], key=str)
    except Exception as x: return "ERROR " + " ".join(str(x).split())[:260]
    finally: k.close(); c.close()
def src(e):
    from util_bbdd import SyncDatabaseManager
    from util_bbdd.migrate import MigrationPlanner
    from util_bbdd.migrate.planner import MigrationPlanner as MP
    eng, t = fresh(e, "b5src"), T[e]
    ddl = [f"CREATE TABLE e (id {t['i']} NOT NULL PRIMARY KEY, nombre {t['v']}, dept {t['i']}, alta {t['d']}, ini {t['dt']}, fin {t['dt']}, ts {t['ts']}, sal {t['n']})", *inserts(e, "e", COLS), *fk_tables(e)]
    run(eng, ddl)
    names = list(VIEWS[e]); errs = run(eng, [f"CREATE VIEW v_{n} AS {VIEWS[e][n]}" for n in names], stop=False)
    for n, x in zip(names, errs):
        if x: print("no se crea en origen:", e, n, x[:150])
    native = {n: rows(eng, f"SELECT * FROM v_{n}") for n, x in zip(names, errs) if not x}
    p = {"host": "127.0.0.1", "port": PORT[e], "user": {"postgresql": "postgres", "sqlserver": "sa", "oracle": "b5src"}.get(e, "root"), "password": PW}
    p |= {"service_name": "FREEPDB1"} if e == "oracle" else {"database": "b5src"}
    captured, orig = {}, MP._build_plan
    def spy(self, *a, **k): captured[self._target_engine] = (a, k); return orig(self, *a, **k)
    MP._build_plan = spy
    schema = {"postgresql": "public", "sqlserver": "dbo", "oracle": "B5SRC"}.get(e, "b5src")
    for tgt in ENG:
        if tgt == e: continue
        m = SyncDatabaseManager(e, p, use_pool=False)
        try: MigrationPlanner(source_engine=e, target_engine=tgt, view_strategy="transpile").plan(m, schema)
        finally: m.close()
    (OUT / f"src_{e}.pkl").write_bytes(pickle.dumps(captured)); (OUT / f"native_{e}.json").write_text(json.dumps(native, ensure_ascii=False, indent=0), encoding="utf-8")
    print(e, len(native), "vistas nativas")
def plan(tag="actual"):
    from util_bbdd.migrate import MigrationPlanner
    res = {}
    for e in ENG:
        f = OUT / f"src_{e}.pkl"
        if not f.exists(): continue
        for tgt, (a, k) in pickle.loads(f.read_bytes()).items():
            pl = MigrationPlanner(source_engine=e, target_engine=tgt, view_strategy="transpile")._build_plan(*a, **k)
            cols = next([c.name for c in t.columns] for t in pl.tables if t.original_name.lower() == "e")
            res[f"{e}>{tgt}"] = {"tables": pl.emitter.emit_statements(pl.tables, [], []), "cols": cols, "e": next(t.name for t in pl.tables if t.original_name.lower() == "e"),
                "views": {v.original_name.lower()[2:]: {"sql": pl.emitter.emit_statements([], [v], [])[0], "q": v.query, "codes": [w.code for w in v.warnings], "why": [w.message for w in v.warnings if w.code == "VIEW_NOT_REWRITTEN"]} for v in pl.views}}
    (OUT / f"plan_{tag}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8"); print({k: len(v["views"]) for k, v in res.items()})
def dst(tgt, tag="actual"):
    plans = json.loads((OUT / f"plan_{tag}.json").read_text(encoding="utf-8")); res = {}
    for key, pl in plans.items():
        s, d = key.split(">")
        if d != tgt: continue
        eng = fresh(tgt, "b5dst"); q = {"mysql": "`%s`", "mariadb": "`%s`", "sqlserver": "[%s]"}.get(tgt, '"%s"')
        up = (lambda n: n.upper()) if tgt == "oracle" else (lambda n: n)
        stm = [x for x in pl["tables"] if any(l.strip() and not l.strip().startswith("--") for l in x.splitlines())]
        r = {"ddl": [[" ".join(x.split())[:200], er] for x, er in zip(stm, run(eng, stm, stop=False)) if er], "views": {}}
        idn = [f"IF OBJECTPROPERTY(OBJECT_ID('{pl['e']}'), 'TableHasIdentity') = 1 SET IDENTITY_INSERT {q % pl['e']} ON"] if tgt == "sqlserver" else []
        ie = run(eng, idn + inserts(tgt, q % up(pl["e"]), [q % up(c) for c in pl["cols"]]), stop=False)
        if any(ie): print(key, "INSERT", [x for x in ie if x][:1])
        for n, v in pl["views"].items():
            er = run(eng, [v["sql"]], stop=False)[0]
            if "VIEW_NOT_REWRITTEN" in v["codes"] and er: r["views"][n] = "SIN REESCRIBIR"; continue
            m = re.search(r"VIEW\s+(`[^`]+`|\[[^\]]+\]|\"[^\"]+\")", v["sql"])
            r["views"][n] = f"NO CREA {er}" if er else rows(eng, f"SELECT * FROM {m.group(1)}")
            if "VIEW_NOT_REWRITTEN" in v["codes"]: r["views"][n] = {"copiada": r["views"][n]}
        eng.dispose(); res[key] = r
    (OUT / f"dst_{tgt}_{tag}.json").write_text(json.dumps(res, ensure_ascii=False, indent=0), encoding="utf-8"); print(tgt, list(res))
def cmp(tag="actual", verbose="1"):
    plans = json.loads((OUT / f"plan_{tag}.json").read_text(encoding="utf-8")); tot = collections.Counter()
    for tgt in ENG:
        f = OUT / f"dst_{tgt}_{tag}.json"
        if not f.exists(): continue
        for key, r in json.loads(f.read_text(encoding="utf-8")).items():
            s = key.split(">")[0]; nat = json.loads((OUT / f"native_{s}.json").read_text(encoding="utf-8")); c = collections.Counter(); det = []
            for n, got in r["views"].items():
                if isinstance(got, dict):
                    k = "copiada: igual" if got["copiada"] == nat[n] else "copiada: distinta con aviso"; c[k] += 1
                    if "distinta" in k: det.append(f"   copiada   {n:12} {str(got['copiada'])[:120]}")
                    continue
                st = "sin reescribir" if got == "SIN REESCRIBIR" else "no crea" if isinstance(got, str) and got.startswith("NO CREA") else "error al leer" if isinstance(got, str) else "igual" if got == nat[n] else "DISTINTO"
                c[st] += 1
                if st not in ("igual", "sin reescribir"):
                    q = plans[key]["views"][n]["q"].replace("\n", " "); d = got if isinstance(got, str) else next(([a, b] for a, b in zip(nat[n], got) if a != b), [len(nat[n]), len(got)])
                    det.append(f"   {st:9} {n:12} {str(d)[:170]}\n        {q[:230]}")
            tot.update(c); print("##", key, dict(c), "| FK/DDL con error:", len(r["ddl"]))
            if verbose == "1": print("\n".join(det)); print("\n".join("   DDL " + str(x)[:330] for x in r["ddl"]))
    print("TOTAL", dict(tot))
def wait(e):
    for _ in range(100):
        try: c = engine(e).raw_connection(); c.close(); return
        except Exception as x: last = x; time.sleep(1)
    raise last
if __name__ == "__main__":
    if sys.argv[1] in ("src", "dst"): wait(sys.argv[2])
    t0 = time.time(); {"src": src, "plan": plan, "dst": dst, "cmp": cmp}[sys.argv[1]](*sys.argv[2:]); print(f"{time.time()-t0:.0f}s", file=sys.stderr)
