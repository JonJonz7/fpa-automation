import datetime as dt
import shutil
from decimal import Decimal

import duckdb
import yaml

from fpa import bankrec
from fpa.adapters import bai2
from fpa.models import run_models
from fpa.warehouse import Config, _ingest_statements, connect, ingest

GOOD = """01,999999999,UCGTREAS,260318,0600,26031701,,,2/
02,UCGTREAS,999999999,1,260317,2400,USD,2/
03,4410028811,USD,010,100000,,,015,-50,,/
88,100,30150,2,,400,130200,3,/
16,301,10000,S,5000,5000,0,R1,,BRANCH 12
16,165,20150,V,260317,0800,R2,,CO ID:1 ENTRY DESC:HCCLAIMPMT, INC TRN*1*ABC123*1
88,999/X\\
16,475,100000,D,2,0,60000,1,40000,R3,1049,/
16,661,200,0,R4,,
16,555,30000,Z,R5,,RETURN, R01
49,420650,9/
98,420650,1,11/
99,420650,1,13/
"""


def test_parses_continuations_funds_types_and_free_text():
    h, t, d, err = bai2.parse(GOOD)
    assert err == [] and h["file_id"] == "26031701"
    assert [x["amount"] for x in t] == [Decimal("100.00"), Decimal("201.50"), Decimal("-1000.00"), Decimal("-2.00"), Decimal("-300.00")]
    assert t[1]["text"].endswith("ABC123*1999/X\\") and "HCCLAIMPMT, INC" in t[1]["text"]   # comma and slash kept, 88 joined exactly
    assert t[2]["description"] == "CHECK 1049" and t[2]["bank_ref"] == "R3"                 # D funds: 2 pairs skipped correctly
    assert t[4]["description"] == "RETURNED DEPOSITED ITEM RETURN, R01"
    assert d == [{"account": "4410028811", "as_of_date": dt.date(2026, 3, 17), "opening": Decimal("1000.00"), "closing": Decimal("-0.50"),
                  "line": 3}]
    assert t[-1]["balance"] == Decimal("-0.50")                                              # running balance lands on closing ledger


def test_control_totals_counts_and_truncation_are_errors():
    assert any("account" in e for e in bai2.parse(GOOD.replace("16,661,200,", "16,661,300,"))[3])
    assert any("file trailer" in e for e in bai2.parse(GOOD.replace("99,420650,1,13/", "99,420650,1,12/"))[3])
    assert any("truncated" in e for e in bai2.parse(GOOD.rsplit("98,", 1)[0])[3])
    assert any("neither a credit nor a debit" in e for e in bai2.parse(GOOD.replace("16,661,", "16,901,"))[3])


def test_a_file_failing_its_totals_is_not_loaded(tmp_path):
    (tmp_path / "bank_bai2").mkdir()
    (tmp_path / "bank_bai2" / "bad.txt").write_text(GOOD.replace("49,420650", "49,420651"))
    (tmp_path / "bank_bai2" / "good.txt").write_text(GOOD)
    con = duckdb.connect()
    con.execute("CREATE SCHEMA raw")
    con.execute("CREATE TABLE raw.manifest (source VARCHAR, file VARCHAR, sha256 VARCHAR, rows BIGINT, loaded_at_utc TIMESTAMP, load_id INTEGER)")
    rep = {"loaded": [], "skipped_same_bytes": [], "warnings": []}
    _ingest_statements({"bank_accounts": {"4410028811": "NORTH"}}, con, tmp_path, rep, "bai2")
    assert rep["loaded"] == ["good.txt"] and rep["warnings"][0].startswith("bad.txt NOT LOADED")


def test_resent_day_is_loaded_once_into_staging(closed):
    con, _ = closed
    raw = con.execute("SELECT count(DISTINCT load_id) FROM raw.bank_statement_lines WHERE as_of_date = '2026-02-17'").fetchone()[0]
    stg = con.execute("SELECT count(DISTINCT source_file) FROM stg.bank WHERE post_date = '2026-02-17'").fetchone()[0]
    assert raw == 2 and stg == 1
    assert con.execute("SELECT count(*) FROM stg.bank").fetchone()[0] == 5552


def test_missing_statement_day_is_an_exception(closed, cfg):
    con, _ = closed
    con.execute("CREATE TEMP TABLE days_backup AS SELECT * FROM raw.bank_statement_days")
    try:
        con.execute("DELETE FROM raw.bank_statement_days WHERE account = '4410028837' AND as_of_date = '2026-04-14'")
        r = bankrec.reconcile(con, cfg)
        assert [e["what"] for e in r["exceptions"] if "No bank statement" in e["what"]] == ["No bank statement received for 2026-04-14"]
    finally:
        con.execute("DELETE FROM raw.bank_statement_days")
        con.execute("INSERT INTO raw.bank_statement_days SELECT * FROM days_backup")


def test_bai2_and_csv_exports_give_the_same_bank_rec(closed, cfg, tmp_path):
    con, _ = closed
    c = {k: v for k, v in cfg.items() if k != "_base"}
    c.update(bank_source="csv", warehouse=str(tmp_path / "csv.duckdb"))
    p = tmp_path / "csv.yaml"
    p.write_text(yaml.safe_dump(c))
    csv_cfg = Config.load(p)
    con2 = connect(csv_cfg)
    ingest(csv_cfg, con2)
    run_models(con2, csv_cfg)
    a = bankrec.reconcile(con, cfg)
    b = bankrec.reconcile(con2, csv_cfg)
    assert a["recs"] == b["recs"] and a["stats"] == b["stats"]
    assert sorted((e["entity"], e["amount"]) for e in a["exceptions"]) == sorted((e["entity"], e["amount"]) for e in b["exceptions"])
