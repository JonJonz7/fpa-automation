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
    "C08": ("AP subledger ties to the GL accounts payable control account at every month end", "Controller", "high",
            "Accounting moves accruals out of AP control or corrects the payment"),
    "C10": ("Month-over-month changes past materiality are explained by the line owner", "FP&A Manager", "review",
            "Owner explains in the pack before it is issued"),
    "C11": ("Locked budget versions never change", "Controller", "high", "Controller decides: re-baseline as a new version or reject the file"),
    "C12": ("Allocations never divide by a zero driver", "FP&A Manager", "high", "FP&A fixes the driver; the cost stays unallocated and visible"),
    "S01": ("Source files match their column contract", "Data owner of the source", "high",
            "Source owner re-exports in the agreed layout; the last good load is used meanwhile"),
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
    # C08: AP subledger (open bills) vs GL 2000, each entity and month end; report each change in the difference once
    for ent in [e for (e,) in con.execute("SELECT DISTINCT entity FROM stg.ap_bills ORDER BY 1").fetchall()]:
        prev = 0
        for (me,) in con.execute("SELECT DISTINCT last_day(period) FROM stg.gl ORDER BY 1").fetchall():
            sub_bal = con.execute("""SELECT coalesce(sum(amount) FILTER (WHERE bill_date <= ?), 0)
                                            - coalesce(sum(amount) FILTER (WHERE paid_date <= ?), 0) FROM stg.ap_bills WHERE entity = ?""",
                                  [me, me, ent]).fetchone()[0]
            gl_bal = con.execute("SELECT coalesce(sum(credit - debit), 0) FROM stg.gl WHERE entity = ? AND account = '2000' AND txn_date <= ?",
                                 [ent, me]).fetchone()[0]
            diff = gl_bal - sub_bal
            if diff != prev:
                start = me.replace(day=1)
                causes = con.execute("""SELECT num, sum(credit - debit), list(evidence_id) FROM stg.gl WHERE entity = ? AND account = '2000'
                                        AND period = ? AND txn_type = 'Journal Entry' GROUP BY 1""", [ent, start]).fetchall()
                causes += con.execute("""SELECT g.num, -(g.debit - b.amount), list(g.evidence_id) FROM stg.gl g JOIN stg.ap_bills b
                                         ON g.entity = b.entity AND g.memo = 'Payment ' || b.bill_no AND g.account = '2000'
                                         WHERE g.entity = ? AND g.period = ? AND g.debit <> b.amount GROUP BY ALL""", [ent, start]).fetchall()
                why = "; ".join(f"{n} ({'journal posted straight to AP control' if not str(n).isdigit() and not str(n).startswith('PAY') else 'payment differs from the bill'}: {a})"
                                for n, a, _ in causes) or "no journal or payment difference found; investigate"
                _add(con, "C08", ent, start, diff - prev, f"AP subledger {sub_bal} vs GL accounts payable {gl_bal} at {me}: {why}",
                     [e for *_, ev in causes for e in ev])
                prev = diff
    # C10: flux review queue
    owners = cfg["owners"]
    for ent, acct, line, period, amt, prior, chg, pct_ in con.execute("""SELECT entity, account, pnl_line, period, amount, prior, change, change_pct
                                                                         FROM marts.flux WHERE needs_explanation ORDER BY period, entity, account""").fetchall():
        name, _, sev, route = CONTROLS["C10"]
        con.execute("INSERT INTO ops.exceptions VALUES ('C10', ?, ?, ?, ?, ?, ?, ?, ?, 'open')",
                    [sev, owners.get(line, "Controller"), ent, period, chg,
                     f"{line} ({acct}) moved {chg} ({'n/a' if pct_ is None else f'{float(pct_) * 100:.0f}%'}) from {prior} to {amt}",
                     json.dumps({"drill": f"fpa drill --line '{line}' --period {str(period)[:7]} --entity {ent}"}), route])
    # C11: locked budget changed
    for version, old, new, n in con.execute("SELECT * FROM ops.lock_issues").fetchall():
        _add(con, "C11", None, None, None, f"Budget '{version}' is locked but the new budget file changes {n} rows; the locked version is still used",
             {"locked_hash": old, "incoming_hash": new})
    for period, amt, problem in con.execute("SELECT * FROM ops.allocation_issues").fetchall():
        _add(con, "C12", None, period, amt, f"Shared cost allocation for {period}: {problem}", {})
    for source, f, problem, using in con.execute("SELECT * FROM ops.load_issues").fetchall():
        _add(con, "S01", None, None, None, f"{f} not loaded ({problem}); {source} is served from load {using}, which may be stale",
             {"file": f, "using_load": using})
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
