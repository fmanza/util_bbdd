import logging, sys, tempfile, time
from pathlib import Path
logging.disable(logging.CRITICAL)
import pandas as pd
from sqlalchemy import create_engine, text, URL
PW=(Path(__file__).parent/"pw.txt").read_text()
def wait(e):
    for _ in range(50):
        try:
            with e.connect() as c: c.execute(text("select 1")); return e
        except Exception as x: last=x; time.sleep(1)
    raise last
def sql(e,*s):
    with e.begin() as c:
        for x in s: c.exec_driver_sql(x)
def q(e,s):
    with e.connect() as c: return [tuple(r) for r in c.execute(text(s))]
def t(name,f):
    try: r=f(); print(f"[{name}]", r if r is not None else "ok (sin error)")
    except Exception as x: print(f"[{name}] EXC {type(x).__name__}: {str(x)[:260]!r}")
def dump(src,dst,tables,**k):
    from util_bbdd import DumpOrchestrator
    from util_bbdd.dump import DumpConfig
    r=DumpOrchestrator(DumpConfig(source_engine=src,target_engine=dst,tables=tables,output_dir=Path(tempfile.mkdtemp(dir=Path(__file__).parent)),**k)).run()
    return [(x.table_name,x.status,x.source_rows,x.target_rows_after,x.error_msg[:120]) for x in r.table_results]
