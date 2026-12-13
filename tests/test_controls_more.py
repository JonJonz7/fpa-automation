import hashlib
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from fpa import governance
from fpa.adapters import qbo_gl
from fpa.cli import main as cli
from fpa.controls import run_controls
from fpa.models import allocate, run_models
from fpa.pipeline import build
from fpa.warehouse import Config, ingest_csv

ROOT = Path(__file__).resolve().parents[1]
RECON = ROOT.parent / "recon-engine"           # sibling clone


def exc(con, cid):
    return con.execute("SELECT entity, strftime(period, '%Y-%m'), amount, what, owner FROM ops.exceptions WHERE control_id = ?", [cid]).fetchall()


def test_ap_subledger_tie_out_finds_exactly_the_expected_breaks(closed, answer_key):
    con, _ = closed
    want = sorted((k["entity"], k["period"], Decimal(k["also_detected_by"]["C08"])) for k in answer_key.values() if "also_detected_by" in k)
    got = sorted((e, p, a) for e, p, a, *_ in exc(con, "C08"))
    assert got == want and len(got) == 3
    assert all(("straight to AP control" in w) or ("payment differs" in w) for *_, w, _ in exc(con, "C08"))


def test_every_material_flux_is_queued_with_its_owner(closed, cfg):
    con, _ = closed
    n = con.execute("SELECT count(*) FROM marts.flux WHERE needs_explanation").fetchone()[0]
    rows = exc(con, "C10")
    assert len(rows) == n > 0
    assert all(owner in set(cfg["owners"].values()) | {"Controller"} for *_, owner in rows)


def test_locked_budget_ignores_a_changed_file_and_raises_c11(closed, cfg):
    con, _ = closed
    before = con.execute("SELECT sum(budget) FROM marts.bva").fetchone()[0]
    governance.lock_budget(con, "FY2026 Budget", "controller.c", "controller")
    with pytest.raises(governance.Denied):
        governance.lock_budget(con, "FY2026 Budget", "analyst.a", "analyst")
    lid = con.execute("SELECT max(load_id) FROM raw.budget_fy2026").fetchone()[0]
    try:
        con.execute("UPDATE raw.budget_fy2026 SET amount = (amount::DECIMAL(18,2) + 1000)::VARCHAR WHERE load_id = ? AND account = '6000'", [lid])
        run_models(con, cfg)
        run_controls(con, cfg)
        assert con.execute("SELECT sum(budget) FROM marts.bva").fetchone()[0] == before
        c11 = exc(con, "C11")
        n = con.execute("SELECT count(*) FROM raw.budget_fy2026 WHERE load_id = ? AND account = '6000'", [lid]).fetchone()[0]
        assert len(c11) == 1 and f"changes {n} rows" in c11[0][3]
        assert con.execute("SELECT ties, note FROM ops.lineage WHERE source = 'budget_fy2026'").fetchone()[0]
    finally:
        con.execute("UPDATE raw.budget_fy2026 SET amount = (amount::DECIMAL(18,2) - 1000)::VARCHAR WHERE load_id = ? AND account = '6000'", [lid])
        con.execute("DELETE FROM ops.budget_lock")
        con.execute("DELETE FROM ops.budget_locked_rows")
        run_models(con, cfg)
        run_controls(con, cfg)
    assert exc(con, "C11") == []


def test_schema_break_keeps_last_good_load_or_stops(closed, tmp_path):
    con, _ = closed
    good = con.execute("SELECT max(load_id) FROM raw.vendors").fetchone()[0]
    f = tmp_path / "vendors.csv"
    f.write_text((ROOT / "data/sources/vendors.csv").read_text().replace("bank_account", "acct_no", 1))
    rep = {"loaded": [], "skipped_same_bytes": [], "warnings": [], "issues": []}
    ingest_csv(con, f, "vendors", rep)
    assert rep["loaded"] == [] and rep["issues"][0]["using_load"] == good and "bank_account" in rep["issues"][0]["problem"]
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    with pytest.raises(ValueError, match="no earlier good load"):
        import duckdb
        fresh = duckdb.connect()
        for s in ("raw", "ops"):
            fresh.execute(f"CREATE SCHEMA {s}")
        fresh.execute("CREATE TABLE raw.manifest (source VARCHAR, file VARCHAR, sha256 VARCHAR, rows BIGINT, loaded_at_utc TIMESTAMP, load_id INTEGER)")
        ingest_csv(fresh, f, "vendors", {"loaded": [], "skipped_same_bytes": [], "warnings": [], "issues": []})
    g = tmp_path / "x_general_ledger.csv"
    g.write_text((ROOT / "data/sources/gl/west_general_ledger.csv").read_text().replace("Create Date", "Created", 1))
    with pytest.raises(qbo_gl.SchemaError, match="Create Date"):
        qbo_gl.parse(g)


def test_schema_break_becomes_an_s01_exception(closed, cfg):
    con, _ = closed
    con.execute("INSERT INTO ops.load_issues VALUES ('vendors', 'vendors.csv', 'missing columns [x]', 1)")
    try:
        run_controls(con, cfg)
        assert len(exc(con, "S01")) == 1 and "may be stale" in exc(con, "S01")[0][3]
    finally:
        con.execute("DELETE FROM ops.load_issues")
        run_controls(con, cfg)


def test_allocation_never_divides_by_zero():
    out, issue = allocate(Decimal("100.00"), {"a": 1, "b": 2})
    assert out == {"a": Decimal("33.33"), "b": Decimal("66.67")} and issue is None
    out, issue = allocate(Decimal("100.00"), {"a": 0, "b": 0})
    assert out == {} and "unallocated" in issue
    assert allocate(Decimal("100.00"), {})[0] == {}


def test_lineage_and_evidence_data_tests(closed):
    con, r = closed
    for t in ("raw_to_staging_ties_or_is_explained", "evidence_ranges_are_contiguous", "evidence_index_ties_to_pnl", "allocation_ties_to_shared_cost"):
        assert r["summary"]["tests"][t] == "pass"
    bank = con.execute("SELECT superseded_rows FROM ops.lineage WHERE source LIKE 'bank%'").fetchone()[0]
    assert bank == con.execute("SELECT count(*) FROM raw.bank_statement_lines WHERE as_of_date = '2026-02-17'").fetchone()[0] // 2


def test_drill_reaches_source_lines(closed, cfg, capsys):
    cli(["--config", str(cfg["_base"] / "fpa.yaml"), "drill", "--line", "Occupancy", "--period", "2026-03", "--entity", "NORTH", "--rows", "3"])
    out = capsys.readouterr().out
    assert "north_general_ledger.csv:" in out and "ACR-2026-03-RENT" in out


def test_run_history_records_each_build(closed):
    con, _ = closed
    row = con.execute("SELECT files_loaded, gl_rows, tests_passed, tests_total FROM ops.run_history ORDER BY started_utc LIMIT 1").fetchone()
    assert row[0] > 0 and row[1] == 33236 and row[2] == row[3]


def _digest(con):
    h = hashlib.sha256()
    for q in ("SELECT * FROM marts.bva ORDER BY ALL", "SELECT * FROM marts.bank_rec ORDER BY ALL",
              "SELECT control_id, entity, period, amount, what FROM ops.exceptions ORDER BY ALL", "SELECT * FROM marts.clinic_pnl_loaded ORDER BY ALL"):
        h.update(repr(con.execute(q).fetchall()).encode())
    return h.hexdigest()


def test_same_inputs_give_identical_results(closed, cfg, tmp_path):
    con, r = closed
    c = {k: v for k, v in cfg.items() if k != "_base"}
    c["warehouse"] = str(tmp_path / "again.duckdb")
    p = tmp_path / "again.yaml"
    p.write_text(yaml.safe_dump(c))
    con2, s2 = build(Config.load(p))
    assert s2["run_id"] == r["summary"]["run_id"]
    run_controls(con, cfg)                         # earlier tests touched the session warehouse; restore its exceptions
    assert _digest(con2) == _digest(con)


def test_same_seed_gives_identical_files(tmp_path):
    def gen(out):
        subprocess.run([sys.executable, str(ROOT / "data/generators/company.py"), "--recon-data", str(RECON / "data/healthcare"),
                        "--recon-src", str(RECON / "src"), "--out", str(out)], check=True, capture_output=True)
        return {str(f.relative_to(out)): hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(out.rglob("*")) if f.is_file()}
    a = gen(tmp_path / "a")
    assert a == gen(tmp_path / "b") and len(a) > 500
