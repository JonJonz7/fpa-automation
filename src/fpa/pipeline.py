"""build = ingest -> models -> controls -> data tests, recorded in ops.run_history."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import time

from .controls import run_controls
from .models import run_models, run_tests
from .warehouse import connect, ingest


def build(cfg):
    t0 = time.time()
    con = connect(cfg)
    loaded = ingest(cfg, con)
    run_models(con, cfg)
    exceptions = run_controls(con, cfg)
    tests = run_tests(con, cfg)
    shas = [r[0] for r in con.execute("SELECT sha256 FROM raw.manifest ORDER BY sha256").fetchall()]
    locks = [r[0] for r in con.execute("SELECT rows_hash FROM ops.budget_lock ORDER BY version").fetchall()]
    run_id = hashlib.sha256(json.dumps({"inputs": shas, "mapping": cfg["mapping_version"], "bank_source": cfg.get("bank_source", "csv"),
                                        "budget_locks": locks}).encode()).hexdigest()[:12]
    counts = dict(con.execute("SELECT severity = 'review', count(*) FROM ops.exceptions GROUP BY 1").fetchall())
    con.execute("""CREATE TABLE IF NOT EXISTS ops.run_history (run_id VARCHAR, started_utc TIMESTAMP, seconds DOUBLE, mapping_version INT,
                   bank_source VARCHAR, recon_run_id VARCHAR, files_loaded INT, files_skipped INT, load_warnings INT, gl_rows BIGINT,
                   bank_lines BIGINT, control_exceptions INT, review_items INT, tests_passed INT, tests_total INT, tests VARCHAR)""")
    row = [run_id, dt.datetime.fromtimestamp(t0, dt.timezone.utc).replace(tzinfo=None), round(time.time() - t0, 1), int(cfg["mapping_version"]),
           cfg.get("bank_source", "csv"), loaded["recon_run_id"], len(loaded["loaded"]), len(loaded["skipped_same_bytes"]), len(loaded["warnings"]),
           con.execute("SELECT count(*) FROM stg.gl").fetchone()[0], con.execute("SELECT count(*) FROM stg.bank").fetchone()[0],
           counts.get(False, 0), counts.get(True, 0), sum(v == "pass" for v in tests.values()), len(tests), json.dumps(tests)]
    con.execute("INSERT INTO ops.run_history VALUES (" + ", ".join("?" * len(row)) + ")", row)
    return con, {"run_id": run_id, "load": loaded, "exceptions": exceptions, "tests": tests}
