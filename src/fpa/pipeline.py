"""build = ingest -> models -> controls -> data tests. Records a run in ops.runs."""
from __future__ import annotations

import datetime as dt
import hashlib
import json

from .controls import run_controls
from .models import run_models, run_tests
from .warehouse import connect, ingest


def build(cfg):
    con = connect(cfg)
    loaded = ingest(cfg, con)
    run_models(con, cfg)
    exceptions = run_controls(con, cfg)
    tests = run_tests(con, cfg)
    shas = [r[0] for r in con.execute("SELECT sha256 FROM raw.manifest ORDER BY sha256").fetchall()]
    run_id = hashlib.sha256(json.dumps({"inputs": shas, "mapping": cfg["mapping_version"]}).encode()).hexdigest()[:12]
    con.execute("CREATE TABLE IF NOT EXISTS ops.runs (run_id VARCHAR, at_utc TIMESTAMP, mapping_version INT, recon_run_id VARCHAR, tests VARCHAR)")
    con.execute("INSERT INTO ops.runs VALUES (?, ?, ?, ?, ?)", [run_id, dt.datetime.now(dt.timezone.utc).replace(tzinfo=None),
                                                                int(cfg["mapping_version"]), loaded["recon_run_id"], json.dumps(tests)])
    return con, {"run_id": run_id, "load": loaded, "exceptions": exceptions, "tests": tests}
