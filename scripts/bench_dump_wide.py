#!/usr/bin/env python3
"""Banco del volcado entre motores distintos con una tabla ancha (LOB), para la ola 15 (util_bbdd 9.1.0).

Complementa a ``scripts/bench_dump.py`` (mismo servidor, tres tablas con FK): aquí el origen y el destino son motores
distintos (``--pairs oracle:postgresql,...``) y la tabla ``zz_wide`` lleva BLOB de 4 KB a 1 MB, texto largo con tildes,
JSON y un ``NUMBER`` sin precisión. El perfil ``wide_types`` añade fecha con zona y UUID nativos. Cada medición corre en un
subproceso (memoria pico propia), desglosa el tiempo por fase con la instrumentación de ``bench_dump.py`` y se verifica
con un hash SHA-256 de todas las filas (id, BLOB, texto y JSON) en origen y destino.

Tabla (``zz_wide`` en el esquema por defecto del usuario del banco, en origen y destino)::

    id      entero PK
    payload BLOB / BYTEA / LONGBLOB / VARBINARY(MAX)    4 KB, 64 KB, 256 KB y 1 MB, por turnos
    doc     CLOB / TEXT / LONGTEXT / NVARCHAR(MAX)      ~4 KB de texto con tildes y eñes
    js      JSON (texto)                                ~1 KB
    num     NUMBER sin precisión / DOUBLE / FLOAT
    ts, guid (solo ``wide_types``)                      fecha con zona y UUID nativos de cada motor

Conexiones: ``UTIL_BBDD_BENCH_<MOTOR>_URL`` (o ``UTIL_BBDD_TEST_<MOTOR>_URL``), como ``scripts/bench_bulk.py``; con el
banco, ``source scripts/bench_env.example.sh``. **Apunta siempre a bases de pruebas**: ``setup`` y cada medición borran
y recrean ``zz_wide``.

A/B entre versiones (método de la ola 13): alterna ``PYTHONPATH`` entre un worktree de la referencia y la rama; cada
línea de ``results.jsonl`` guarda ``util_bbdd_path`` y ``util_bbdd_version``.

Uso::

    python scripts/bench_dump_wide.py setup --pairs oracle:postgresql,mssql:postgresql --rows 400
    python scripts/bench_dump_wide.py run --pairs oracle:postgresql --repeat 3 --out build/logs/ola15/wide --label v9.0.1
    python scripts/bench_dump_wide.py summarize build/logs/ola15/wide/results.jsonl
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
import uuid

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter
from typing import Any

from sqlalchemy import MetaData, Table, create_engine, text
from sqlalchemy.engine import Engine

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_dump import STATS, install_instrumentation, peak_rss_mb  # noqa: E402

ENGINES = ("postgresql", "mysql", "mariadb", "mssql", "oracle")
TABLE = "zz_wide"
LOB_SIZES = (4 * 1024, 64 * 1024, 256 * 1024, 1024 * 1024)
PROFILES = ("wide", "wide_types")
DEFAULT_PAIRS = "oracle:postgresql,oracle:mssql,oracle:mariadb,mssql:postgresql,postgresql:oracle"


def make_engine(engine_key: str) -> Engine:
    """Engine del banco para ``engine_key`` (``UTIL_BBDD_BENCH_*_URL`` o ``UTIL_BBDD_TEST_*_URL``)."""
    for prefix in ("UTIL_BBDD_BENCH", "UTIL_BBDD_TEST"):
        url = os.environ.get(f"{prefix}_{engine_key.upper()}_URL")
        if url:
            return create_engine(url, pool_size=8, max_overflow=4, pool_pre_ping=True)
    raise SystemExit(f"Define UTIL_BBDD_BENCH_{engine_key.upper()}_URL (ver scripts/bench_env.example.sh)")


def _ddl(engine_key: str, profile: str) -> str:
    """``CREATE TABLE zz_wide`` con los tipos nativos de ``engine_key``."""
    cols = {
        "postgresql": ("integer", "bytea", "text", "text", "double precision", "timestamptz", "uuid"),
        "mysql": ("INT", "LONGBLOB", "LONGTEXT", "LONGTEXT", "DOUBLE", "DATETIME(6)", "CHAR(36)"),
        "mariadb": ("INT", "LONGBLOB", "LONGTEXT", "LONGTEXT", "DOUBLE", "DATETIME(6)", "CHAR(36)"),
        "mssql": ("INT", "VARBINARY(MAX)", "NVARCHAR(MAX)", "NVARCHAR(MAX)", "FLOAT", "DATETIMEOFFSET(6)",
                  "UNIQUEIDENTIFIER"),
        "oracle": ("NUMBER(10)", "BLOB", "CLOB", "CLOB", "NUMBER", "TIMESTAMP(6) WITH TIME ZONE", "RAW(16)"),
    }[engine_key]  # fmt: skip
    pk, blob, clob, js, num, ts, uid = cols
    extra = f", ts {ts}, guid {uid}" if profile == "wide_types" else ""
    return f"CREATE TABLE {TABLE} (id {pk} PRIMARY KEY, payload {blob}, doc {clob}, js {js}, num {num}{extra})"


def _drop(engine: Engine) -> None:
    with engine.begin() as conn:
        try:
            conn.execute(text(f"DROP TABLE {TABLE}"))
        except Exception:  # noqa: BLE001 — no existe
            conn.rollback()


def recreate(engine: Engine, engine_key: str, profile: str) -> None:
    _drop(engine)
    with engine.begin() as conn:
        conn.execute(text(_ddl(engine_key, profile)))


def _row(i: int, profile: str, engine_key: str) -> dict[str, Any]:
    size = LOB_SIZES[i % len(LOB_SIZES)]
    seed = hashlib.sha256(str(i).encode()).digest()
    row: dict[str, Any] = {
        "id": i,
        "payload": (seed * (size // len(seed) + 1))[:size],
        "doc": (f"Fila {i}: año, niño, acción y pingüino. " * 110)[:4000],
        "js": json.dumps({"id": i, "tags": [f"t{i % 7}", "ñ"], "txt": "x" * 900}, ensure_ascii=False),
        "num": i * 1.5 + 0.25,
    }
    if profile == "wide_types":
        ts = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=i * 37, microseconds=i)
        uid = uuid.UUID(bytes=seed[:16])
        row["ts"] = ts.replace(tzinfo=None) if engine_key in ("mysql", "mariadb") else ts
        row["guid"] = {"oracle": uid.bytes, "mysql": str(uid), "mariadb": str(uid)}.get(engine_key, uid)
    return row


def setup(source_key: str, rows: int, profile: str) -> None:
    """Crea ``zz_wide`` en el origen y la llena con ``rows`` filas (lotes de 20)."""
    engine = make_engine(source_key)
    recreate(engine, source_key, profile)
    table = Table(TABLE, MetaData(), autoload_with=engine)  # minúsculas: SQLAlchemy normaliza Oracle
    for start in range(0, rows, 20):
        with engine.begin() as conn:
            conn.execute(
                table.insert(),
                [_row(i, profile, source_key) for i in range(start, min(start + 20, rows))],
            )  # fmt: skip
    engine.dispose()
    print(f"{source_key}: {rows} filas en {TABLE} ({profile})")


def _digest(engine: Engine) -> tuple[int, str]:
    """``(filas, sha256)`` de ``id``, ``payload``, ``doc`` y ``js`` en orden de ``id``."""
    import oracledb

    oracledb.defaults.fetch_lobs = False  # CLOB/BLOB como str/bytes
    digest = hashlib.sha256()
    count = 0
    with engine.connect() as conn:
        result = conn.execution_options(yield_per=20).execute(
            text(f"SELECT id, payload, doc, js FROM {TABLE} ORDER BY id")
        )
        for row in result:
            count += 1
            digest.update(str(int(row[0])).encode())
            digest.update(bytes(row[1]) if row[1] is not None else b"\x00")
            digest.update(str(row[2]).encode())
            digest.update(json.dumps(json.loads(row[3]), sort_keys=True).encode())
    return count, digest.hexdigest()


def run_one(pair: str, profile: str, label: str) -> dict[str, Any]:
    import util_bbdd

    source_key, target_key = pair.split(":")
    install_instrumentation()
    from util_bbdd.dump import DumpConfig, DumpOrchestrator

    source, target = make_engine(source_key), make_engine(target_key)
    recreate(target, target_key, profile)
    work_dir = Path(tempfile.mkdtemp(prefix="bench_dump_wide_"))
    record: dict[str, Any] = {
        "pair": pair,
        "profile": profile,
        "label": label,
        "util_bbdd_version": getattr(util_bbdd, "__version__", "?"),
        "util_bbdd_path": str(Path(util_bbdd.__file__).parent),
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    t0 = perf_counter()
    try:
        cfg = DumpConfig(
            source_engine=source,
            target_engine=target,
            tables=[TABLE],
            output_dir=work_dir,
            truncate_target=True,
            # L2.5: tamaño de lote del volcado (por defecto el de DumpConfig) para medir memoria con lotes pequeños.
            chunk_size=int(os.environ.get("BENCH_WIDE_CHUNK_SIZE", "5000")),
            max_chunk_bytes=int(os.environ["BENCH_WIDE_MAX_CHUNK_BYTES"])
            if "BENCH_WIDE_MAX_CHUNK_BYTES" in os.environ
            else None,
        )
        result = DumpOrchestrator(cfg).run()
        record["total_s"] = round(perf_counter() - t0, 3)
        record["status"] = {r.table_name: r.status for r in result.table_results}
        record["errors"] = {r.table_name: r.error_msg[:300] for r in result.table_results if r.error_msg}
    except Exception as exc:  # noqa: BLE001 — el banco registra el fallo y sigue
        record["total_s"] = round(perf_counter() - t0, 3)
        record["exception"] = f"{type(exc).__name__}: {exc}"[:500]
        record["traceback"] = traceback.format_exc()[-1500:]
    record["phases"] = {k: round(v, 3) for k, v in sorted(STATS.items())}
    ph = STATS
    record["phases"]["prep_derived"] = round(
        ph.get("load", 0) - ph.get("read", 0) - ph.get("write", 0) - ph.get("reflect", 0) - ph.get("bulkcrud_init", 0),
        3,
    )
    record["peak_rss_mb"] = round(peak_rss_mb(), 1)
    try:
        src_rows, src_hash = _digest(source)
        dst_rows, dst_hash = _digest(target)
        # Un origen vacío no verifica: copiar 0 filas no mide nada.
        ok = src_rows > 0 and (src_rows, src_hash) == (dst_rows, dst_hash)
        record["verify"] = {"rows": [src_rows, dst_rows], "ok": ok}
    except Exception as exc:  # noqa: BLE001
        record["verify"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
    source.dispose()
    target.dispose()
    shutil.rmtree(work_dir, ignore_errors=True)
    return record


def run_matrix(pairs: list[str], profile: str, repeat: int, out: Path, label: str, rows: int) -> None:
    """Mide cada par ``repeat`` veces; antes de cada medición vuelve a llenar el origen (fuera del tiempo medido).

    ``zz_wide`` es el origen de un par y el destino de otro (``oracle:postgresql`` y ``postgresql:oracle``): sin
    repoblarlo, una medición dejaría el origen de la siguiente vacío o a medias.
    """
    out.mkdir(parents=True, exist_ok=True)
    results = out / "results.jsonl"
    for pair in pairs:
        for i in range(repeat):
            setup(pair.split(":")[0], rows, profile)
            cmd = [sys.executable, __file__, "one", "--pair", pair, "--profile", profile, "--label", label]
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=dict(os.environ))
            line = (proc.stdout.strip().splitlines() or [""])[-1]
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                record = {"pair": pair, "profile": profile, "label": label, "exception": proc.stderr[-800:]}
            with results.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
            ok = record.get("verify", {}).get("ok")
            print(f"{label} {pair} {profile} #{i + 1}: {record.get('total_s')} s, verify={ok}")


def _median_phase(rs: list[dict[str, Any]], key: str) -> str:
    values = [r["phases"].get(key, 0.0) for r in rs]
    return f"{statistics.median(values):.2f}" if values else "-"


def summarize(paths: list[Path]) -> str:
    """Tabla Markdown por par × perfil × etiqueta: mediana, rango intercuartílico y fases de las mediciones correctas."""
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                groups[(r.get("pair", "?"), r.get("profile", "?"), r.get("label", "?"))].append(r)
    out = [
        "| Par | Perfil | Etiqueta | OK/n | Total (mediana, s) | p25–p75 (s) | Preparación (s) | Escritura (s) "
        "| Lectura (s) | RSS MB |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for (pair, profile, label), rs in sorted(groups.items()):
        good = [r for r in rs if r.get("verify", {}).get("ok")]
        totals = sorted(r["total_s"] for r in good)
        if not totals:
            out.append(f"| {pair} | {profile} | {label} | 0/{len(rs)} | - | - | - | - | - | - |")
            continue
        q = statistics.quantiles(totals, n=4, method="inclusive") if len(totals) > 1 else [totals[0]] * 3
        rss = statistics.median(r.get("peak_rss_mb", 0) for r in good)
        out.append(
            f"| {pair} | {profile} | {label} | {len(good)}/{len(rs)} | {statistics.median(totals):.2f} "
            f"| {q[0]:.2f}–{q[2]:.2f} | {_median_phase(good, 'prep_derived')} | {_median_phase(good, 'write')} "
            f"| {_median_phase(good, 'read')} | {rss:.0f} |"
        )
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_setup = sub.add_parser("setup")
    p_setup.add_argument("--pairs", default=DEFAULT_PAIRS)
    p_setup.add_argument("--rows", type=int, default=400)
    p_setup.add_argument("--profile", choices=PROFILES, default="wide")
    p_run = sub.add_parser("run")
    p_run.add_argument("--pairs", default=DEFAULT_PAIRS)
    p_run.add_argument("--profile", choices=PROFILES, default="wide")
    p_run.add_argument("--repeat", type=int, default=3)
    p_run.add_argument("--out", type=Path, default=Path("build/logs/ola15/wide"))
    p_run.add_argument("--label", default="")
    p_run.add_argument("--rows", type=int, default=400, help="Filas con que se llena el origen antes de cada medición")
    p_one = sub.add_parser("one")
    p_one.add_argument("--pair", required=True)
    p_one.add_argument("--profile", choices=PROFILES, default="wide")
    p_one.add_argument("--label", default="")
    p_sum = sub.add_parser("summarize")
    p_sum.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args(argv)

    if args.cmd == "setup":
        for source_key in dict.fromkeys(p.split(":")[0] for p in args.pairs.split(",")):
            setup(source_key, args.rows, args.profile)
    elif args.cmd == "run":
        run_matrix(args.pairs.split(","), args.profile, args.repeat, args.out, args.label, args.rows)
    elif args.cmd == "one":
        print(json.dumps(run_one(args.pair, args.profile, args.label), ensure_ascii=False, default=str))
    else:
        print(summarize(args.paths))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
