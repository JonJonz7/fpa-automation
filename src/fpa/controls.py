"""Detective controls. Each failure becomes an exception row with an owner, severity, evidence, and route.
Controls flag and route; they never fix the books, block a payment, or change a vendor."""
from __future__ import annotations

import json

EXC_DDL = """CREATE OR REPLACE TABLE ops.exceptions (control_id VARCHAR, severity VARCHAR, owner VARCHAR, entity VARCHAR,
             period DATE, amount DECIMAL(18,2), what VARCHAR, evidence VARCHAR, route VARCHAR, status VARCHAR)"""

CONTROLS = {
    "C01": ("Every journal balances (debits = credits)", "Controller", "high", "Accounting corrects the journal"),
    "C02": ("GL gross charges tie to the billing system by clinic and month", "Revenue Cycle Director", "high",
            "Accounting posts the missing batch; FP&A re-runs"),
    "C03": ("Payroll register ties to GL payroll accounts by entity and month", "HR and Payroll", "high", "Payroll and Accounting reconcile"),
    "C04": ("Journals entered after close are flagged; forecasts built before them get a new version", "Controller", "medium",
            "FP&A re-runs the forecast as a new version"),
    "C05": ("Intercompany management fees net to zero each month", "Controller", "high", "Accounting books the true-up"),
    "C06": ("Mapping changes are effective-dated and their restatement is shown", "Controller", "medium", "Controller approves restatement"),
    "C07": ("Operating cash reconciles to the bank every month end, with nothing unexplained", "Controller", "high",
            "Accounting books or corrects; Treasury chases old items"),
    "C09": ("Duplicate vendor bills and unverified bank-detail changes are routed, never auto-blocked", "Treasury", "high",
            "AP holds for review; Treasury verifies by callback"),
}


def _add(con, cid, entity, period, amount, what, evidence):
    name, owner, sev, route = CONTROLS[cid]
    con.execute("INSERT INTO ops.exceptions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open')",
                [cid, sev, owner, entity, period, amount, what, json.dumps(evidence), route])


def run_controls(con, cfg) -> list[dict]:
    con.execute(EXC_DDL)
    for ent, num, date, dr, cr, ev in con.execute("""
            SELECT entity, num, any_value(txn_date), sum(debit), sum(credit), list(evidence_id ORDER BY source_line)
            FROM stg.gl GROUP BY entity, num, txn_type HAVING sum(debit) <> sum(credit)""").fetchall():
        _add(con, "C01", ent, date.replace(day=1), dr - cr, f"Journal {num} out of balance by {dr - cr}", ev)
    for clinic, period, gl, ehr in con.execute("""
            WITH g AS (SELECT clinic, period, sum(amount_natural) AS gl FROM stg.gl WHERE account = '4000' GROUP BY ALL),
                 e AS (SELECT clinic, period, sum(gross_charges) AS ehr FROM stg.ehr_charges GROUP BY ALL)
            SELECT coalesce(g.clinic, e.clinic), coalesce(g.period, e.period), coalesce(gl, 0), coalesce(ehr, 0)
            FROM g FULL JOIN e ON g.clinic = e.clinic AND g.period = e.period WHERE abs(coalesce(gl, 0) - coalesce(ehr, 0)) > 1""").fetchall():
        ent = con.execute("SELECT any_value(entity) FROM stg.gl WHERE clinic = ?", [clinic]).fetchone()[0]
        days = con.execute("""SELECT list(charge_date ORDER BY charge_date) FROM stg.ehr_charges e WHERE clinic = ? AND period = ?
                              AND NOT EXISTS (SELECT 1 FROM stg.gl g WHERE g.account = '4000' AND g.clinic = e.clinic AND g.txn_date = e.charge_date)""",
                           [clinic, period]).fetchone()[0]
        _add(con, "C02", ent, period, gl - ehr, f"{clinic}: GL gross charges {gl} vs billing system {ehr}",
             {"billing_days_missing_in_gl": [str(d) for d in days or []]})
    for ent, period, reg, gl in con.execute("""
            WITH r AS (SELECT entity, period, sum(gross_pay + employer_taxes_benefits) AS reg FROM stg.payroll GROUP BY ALL),
                 g AS (SELECT entity, period, sum(amount_natural) AS gl FROM stg.gl
                       WHERE account IN ('5000','5010','5020','5050','5500') GROUP BY ALL)
            SELECT r.entity, r.period, reg, coalesce(gl, 0) FROM r LEFT JOIN g USING (entity, period) WHERE abs(reg - coalesce(gl, 0)) > 1""").fetchall():
        _add(con, "C03", ent, period, gl - reg, f"Payroll register {reg} vs GL {gl}", {})
    for ent, num, date, created, amt, ev in con.execute(f"""
            SELECT entity, num, txn_date, create_date, sum(debit), list(evidence_id)
            FROM stg.gl WHERE create_date > last_day(txn_date) + INTERVAL {int(cfg['close_days'])} DAY GROUP BY ALL""").fetchall():
        _add(con, "C04", ent, date.replace(day=1), amt, f"Journal {num} dated {date} was entered {created}, after close", ev)
    for period, recv, pay in con.execute("""
            SELECT * FROM (
              SELECT period, coalesce(sum(amount_natural) FILTER (WHERE entity = 'MGMT' AND account = '1900'), 0) AS recv,
                     coalesce(-sum(amount_natural) FILTER (WHERE entity <> 'MGMT' AND account = '2900'), 0) AS pay
              FROM stg.gl WHERE account IN ('1900', '2900') GROUP BY 1) WHERE abs(recv - pay) > 1""").fetchall():
        _add(con, "C05", "MGMT", period, recv - pay, f"Intercompany: Management Co receivable {recv} vs affiliates' payable {pay}", {})
    old, new = con.execute("SELECT min(version), max(version) FROM stg.mapping").fetchone()
    if old != new:
        for line, delta in con.execute(f"""
                WITH a AS (SELECT m.pnl_line, sum(g.amount_natural) amt FROM stg.gl g JOIN stg.mapping m ON m.account = g.account
                           AND m.version = {old} AND g.txn_date BETWEEN m.effective_from AND m.effective_to GROUP BY 1),
                     b AS (SELECT m.pnl_line, sum(g.amount_natural) amt FROM stg.gl g JOIN stg.mapping m ON m.account = g.account
                           AND m.version = {new} AND g.txn_date BETWEEN m.effective_from AND m.effective_to GROUP BY 1)
                SELECT coalesce(a.pnl_line, b.pnl_line), coalesce(b.amt, 0) - coalesce(a.amt, 0)
                FROM a FULL JOIN b USING (pnl_line) WHERE abs(coalesce(b.amt, 0) - coalesce(a.amt, 0)) > 0.005""").fetchall():
            _add(con, "C06", None, None, delta, f"Mapping v{old} -> v{new} restates '{line}' by {delta}", {"from": old, "to": new})
    for vendor, bill_no, amt, n, dates in con.execute("""
            SELECT vendor_id, bill_no, amount, count(*), list(bill_date) FROM stg.ap_bills GROUP BY ALL HAVING count(*) > 1""").fetchall():
        ent, period = con.execute("SELECT any_value(entity), min(date_trunc('month', bill_date))::DATE FROM stg.ap_bills WHERE bill_no = ?", [bill_no]).fetchone()
        _add(con, "C09", ent, period, amt * (n - 1), f"Bill {bill_no} from {vendor} entered {n} times", {"bill_dates": [str(d) for d in dates]})
    for vendor, changed, by, verified in con.execute(
            "SELECT vendor_id, changed_at, changed_by, callback_verified FROM stg.vendor_bank_changes WHERE callback_verified <> 'yes'").fetchall():
        _add(con, "C09", None, changed.replace(day=1), None,
             f"Vendor {vendor} bank account changed {changed} by {by} without callback verification: hold next payment for Treasury review",
             {"vendor_id": vendor})
    from . import bankrec
    br = bankrec.reconcile(con, cfg)
    bankrec.persist(con, br)
    for e in br["exceptions"]:
        con.execute("INSERT INTO ops.exceptions VALUES ('C07', ?, 'Controller', ?, ?, ?, ?, ?, ?, 'open')",
                    [e["severity"], e["entity"], e["period"], e["amount"], e["what"], json.dumps(e["evidence"]), e["route"]])
    con.execute("CREATE OR REPLACE TABLE ops.bank_rec_stats AS SELECT * FROM (VALUES (?, ?, ?, ?, ?)) "
                "t(bank_lines, book_lines, bank_matched, by_reference, by_amount_date)", list(br["stats"].values()))
    return [dict(zip(["control_id", "severity", "owner", "entity", "period", "amount", "what"], r))
            for r in con.execute("SELECT control_id, severity, owner, entity, period, amount, what FROM ops.exceptions ORDER BY 1, 5").fetchall()]
