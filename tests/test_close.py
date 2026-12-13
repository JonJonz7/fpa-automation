from decimal import Decimal

import openpyxl
import pytest

from fpa import commentary, forecast, governance
from fpa.warehouse import connect, ingest


def exc(con, cid):
    return con.execute("SELECT entity, strftime(period, '%Y-%m'), amount, what FROM ops.exceptions WHERE control_id = ?", [cid]).fetchall()


def test_data_tests_pass_and_no_adapter_warnings(closed):
    _, r = closed
    assert set(r["summary"]["tests"].values()) == {"pass"}
    assert r["summary"]["load"]["warnings"] == []


def test_same_bytes_load_once(closed, cfg):
    con, _ = closed
    rep = ingest(cfg, con)
    assert rep["loaded"] == [] and len(rep["skipped_same_bytes"]) == 18 + 265


@pytest.mark.parametrize("key,cid", [("missing_charge_batch", "C02"), ("intercompany_mismatch", "C05"), ("duplicate_bill", "C09"),
                                     ("unbalanced_journal", "C01"), ("late_journal", "C04")])
def test_every_planted_problem_is_caught_with_its_amount(closed, answer_key, key, cid):
    con, _ = closed
    k = answer_key[key]
    hits = [e for e in exc(con, cid) if e[1] == k["period"] and abs(abs(e[2]) - Decimal(k["amount"])) < Decimal("0.01")]
    assert len(hits) == 1, exc(con, cid)


def test_controls_raise_nothing_unplanted(closed):
    con, _ = closed
    assert {c for (c,) in con.execute("SELECT DISTINCT control_id FROM ops.exceptions").fetchall()} == {"C01", "C02", "C04", "C05", "C06", "C07", "C08", "C09", "C10"}
    assert len(exc(con, "C01")) == 1 and len(exc(con, "C02")) == 1 and len(exc(con, "C05")) == 1


def test_bank_change_is_routed_not_blocked(closed):
    con, _ = closed
    hits = [e for e in exc(con, "C09") if "V100" in e[3] and "callback" in e[3]]
    assert len(hits) == 1 and "hold next payment for Treasury review" in hits[0][3]


def test_mapping_restatement_moves_exactly_account_6300(closed):
    con, _ = closed
    total_6300 = con.execute("SELECT sum(amount_natural) FROM stg.gl WHERE account = '6300'").fetchone()[0]
    moves = {e[3].split("'")[1]: e[2] for e in exc(con, "C06")}
    assert moves["Revenue Cycle Cost"] == total_6300 and moves["General and Admin"] == -total_6300


def test_revenue_bridge_ties(closed):
    _, r = closed
    b = r["bridge"]
    assert b["budget"] + b["volume"] + b["mix"] + b["rate_and_other"] == b["actual"]
    assert b["reserve_gap"] == b["leakage_measured"] - b["reserve_booked"]


def test_forecast_versions_are_immutable_and_late_journal_makes_a_new_one(closed):
    con, r = closed
    first, after = r["versions"]["March as first run"], r["versions"]["March after late journal"]
    assert first["version_id"] != after["version_id"] and first["inputs_hash"] != after["inputs_hash"]
    again = forecast.build(con, "2026-03", "base", 3, known_as_of="2026-04-08")
    assert again["version_id"] == first["version_id"] and again["new"] is False
    assert forecast.load_version(con, first["version_id"])["lines"] == first["lines"]


def test_accuracy_uses_wape_and_known_values(closed):
    _, r = closed
    a = r["accuracy"]["December"]["Net Revenue"]
    assert a["months"] == 6 and 0 < a["wape"] < 0.15


def test_scenarios_order(closed):
    _, r = closed
    e = {k: sum(Decimal(l["EBITDA"]) for l in f["lines"]) for k, f in r["forward"].items()}
    assert e["downside"] < e["base"] < e["upside"]


def test_cash_weeks_roll(closed):
    _, r = closed
    w = r["cash"]["weeks"]
    assert len(w) == 13 and w[0]["opening"] == r["cash"]["opening_cash"].quantize(Decimal("0.01"))
    for a, b in zip(w, w[1:]):
        assert a["closing"] == b["opening"]
    flows = [k for k in w[0] if k not in ("week_start", "opening", "closing")]
    for x in w:
        assert abs(x["opening"] + sum(x[k] for k in flows) - x["closing"]) <= Decimal("0.05")


def test_number_guard_blocks_an_invented_figure(closed):
    _, r = closed
    assert r["commentary"]["dropped"] == [] and len(r["commentary"]["text"]) >= 8
    assert len(r["commentary"]["evidence"]) == len(r["commentary"]["text"]) and all(r["commentary"]["evidence"])
    assert commentary.guard("Revenue was $2.50M.", {"rev": Decimal("2500000")}) == []
    assert commentary.guard("Revenue was $2.60M, up 12.0%.", {"rev": Decimal("2500000")}) == ["$2.60M", "12.0%"]


def test_preparer_reviewer_approver_are_three_people_and_audit_chain(closed):
    con, r = closed
    vid = r["forward"]["upside"]["version_id"]                              # prepared by analyst.a in the close
    for actor, role, msg in (("manager.m", "manager", "not reviewed yet"), ("analyst.a", "senior_analyst", "preparer cannot review"),
                             ("auditor.x", "auditor", "auditor cannot review"), ("admin.x", "admin", "admin cannot review")):
        with pytest.raises(governance.Denied, match=msg):
            (governance.approve if "reviewed" in msg else governance.review)(con, vid, actor, role)
    governance.review(con, vid, "senior.s", "senior_analyst", "drivers checked")
    for actor, role, msg in (("analyst.a", "manager", "built a forecast"), ("senior.s", "manager", "reviewer cannot also approve"),
                             ("budget.b", "budget_owner", "cannot approve"), ("auditor.x", "auditor", "cannot approve")):
        with pytest.raises(governance.Denied, match=msg):
            governance.approve(con, vid, actor, role)
    governance.approve(con, vid, "controller.c", "controller")
    row = con.execute("SELECT preparer, reviewer, approver FROM ops.approvals WHERE object_id = ?", [vid]).fetchone()
    assert row == ("analyst.a", "senior.s", "controller.c") and forecast.load_version(con, vid)["status"] == "approved"
    assert con.execute("SELECT count(*) FROM ops.audit WHERE object_id = ? AND action LIKE '%denied'", [vid]).fetchone()[0] == 8
    assert governance.verify_chain(con) == (True, None)
    con.execute("UPDATE ops.audit SET actor = 'someone.else' WHERE action = 'approve' AND object_id = ?", [vid])
    ok, seq = governance.verify_chain(con)
    assert not ok and seq is not None
    con.execute("UPDATE ops.audit SET actor = 'controller.c' WHERE action = 'approve' AND object_id = ?", [vid])
    assert set(governance.ROLES) == {"analyst", "senior_analyst", "manager", "budget_owner", "controller", "hr_payroll", "treasury",
                                     "auditor", "admin"}


def test_masking_by_role():
    row = {"employee_id": "E1", "employee_name": "Pat Doe", "bank_last4": "1234", "bank_account": "9928832852"}
    a = governance.masked_rows([row], "analyst")[0]
    assert a["employee_name"].startswith("Employee ") and "bank_last4" not in a and a["bank_account"] == "****2852"
    assert governance.masked_rows([row], "controller")[0]["employee_name"] == "Pat Doe"
    assert governance.masked_rows([row], "treasury")[0]["bank_account"] == "9928832852"


def test_pack_sheets_formulas_sources_and_masking(closed):
    _, r = closed
    wb = openpyxl.load_workbook(r["pack"])
    assert {"Summary", "P&L vs Budget", "Revenue Bridge", "13-Week Cash", "Bank Rec", "Exceptions", "Sources", "Evidence Index", "Lineage",
            "Clinic P&L Loaded", "Approvals", "Run History"} <= set(wb.sheetnames)
    assert str(wb["P&L vs Budget"]["D2"].value).startswith("=B2-C2")
    assert wb["Sources"].max_row > 20
    assert all(str(c.value).startswith("****") for c in wb["Vendors"]["C"][1:])


@pytest.mark.parametrize("key", ["bank_fee_unbooked", "check_transposed", "deposit_never_banked", "stale_check", "nsf_unrecorded"])
def test_bank_rec_finds_each_planted_problem(closed, answer_key, key):
    con, _ = closed
    k = answer_key[key]
    hits = [e for e in exc(con, "C07") if e[0] == k["entity"] and e[1] == k["period"] and abs(abs(e[2]) - Decimal(k["amount"])) < Decimal("0.01")]
    assert len(hits) == 1, exc(con, "C07")


def test_bank_rec_raises_nothing_unplanted_and_every_month_proves(closed, answer_key):
    con, _ = closed
    assert len(exc(con, "C07")) == sum(1 for k in answer_key.values() if k["control"] == "C07")
    assert con.execute("SELECT count(*) FROM marts.bank_rec WHERE unexplained <> 0").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM marts.bank_rec").fetchone()[0] == 5 * 12
    assert "transposition" in next(e[3] for e in exc(con, "C07") if e[0] == "MGMT")


def test_bank_rec_proof_catches_a_broken_statement(closed, cfg):
    from fpa import bankrec
    con, _ = closed
    con.execute("CREATE TEMP TABLE bank_backup AS SELECT * FROM stg.bank")
    try:
        con.execute("DELETE FROM stg.bank WHERE rowid = (SELECT min(rowid) FROM stg.bank WHERE entity = 'WEST' AND description LIKE 'DEPOSIT%' AND post_date > '2026-02-01')")
        r = bankrec.reconcile(con, cfg)
        assert any("does not foot" in e["what"] for e in r["exceptions"])
    finally:
        con.execute("DELETE FROM stg.bank")
        con.execute("INSERT INTO stg.bank SELECT * FROM bank_backup")


def test_cash_opens_on_the_bank_balance_and_bridges_to_book(closed):
    con, r = closed
    c = r["cash"]
    bank = con.execute("""SELECT sum(last_bal) FROM (SELECT entity, arg_max(balance, seq) AS last_bal FROM stg.bank
                          WHERE post_date <= '2026-06-30' GROUP BY 1)""").fetchone()[0]
    assert c["opening_basis"] == "bank" and c["opening_cash"] == bank
    b = c["opening_bridge"]
    assert b["bank_cash"] + b["deposits_in_transit"] + b["outstanding_payments"] - b["bank_items_not_in_books"] + b["book_errors"] == b["book_cash"]
    assert [x["ref"] for x in c["deposits_held_out"]] == ["PT-19-20260515"] and b["deposits_not_counted"] == Decimal("8245.55")
    week1 = c["weeks"][0]
    assert week1["deposits_in_transit"] == (b["deposits_in_transit"] - b["deposits_not_counted"]).quantize(Decimal("0.01"))
    assert week1["outstanding_checks"] == b["outstanding_payments"].quantize(Decimal("0.01"))
