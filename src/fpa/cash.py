"""13-week cash forecast (FP&A view; Treasury owns cash and every payment decision).

Opening cash is the BANK balance at the as-of date (money actually available), not the book balance.
The bank reconciliation supplies the bridge between the two:
  deposits in transit     booked but not yet on the bank: inflow in week 1, except deposits older than the
                          clearing limit, which are an open exception (possibly lost) and are NOT counted
  outstanding checks      written but not yet cleared: outflow in week 1, stale ones included (conservative;
                          the payee can still cash them until Treasury voids them)
  bank items not booked   already in the bank balance; nothing to add
  book keying errors      the bank amount is the true one; nothing to add

Collections
  existing AR   net revenue of the last 4 service months x the share of each payer-lag bucket not yet
                elapsed at the as-of date (lag shares from the reconciliation engine's payment_lag contract)
  new services  forecast weekly net revenue x the same lag shares
Disbursements
  payroll       average of the last 3 pay runs, every 14 days after the last pay date
  open AP       unpaid bills on their due dates
  recurring AP  each vendor's trailing monthly bills, billed on the same day next month, due 30 days later
ASSUMPTIONS are labeled in the output: buckets pay at their midpoint; elapsed buckets are assumed collected.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from decimal import Decimal

D = Decimal
MID = {"0-14": 7, "15-30": 22, "31-45": 38, "46-60": 53, "61-90": 75, "91+": 120}


def lag_shares(con) -> dict:
    """Paid-share by days bucket, all payers, weighted by dollars (last 6 service months with full history)."""
    rows = con.execute("""SELECT days_bucket, sum(paid_amount) FROM stg.recon_payment_lag
                          WHERE service_month BETWEEN '2025-07' AND '2025-12' GROUP BY 1""").fetchall()
    total = sum(r[1] for r in rows)
    return {b: (amt / total) for b, amt in rows if b in MID}


def thirteen_weeks(con, as_of: str, forecast_lines: list[dict], deposit_clear_days: int = 7) -> dict:
    asof = dt.date.fromisoformat(as_of)
    weeks = [asof + dt.timedelta(days=1 + 7 * i) for i in range(13)]
    horizon_end = weeks[-1] + dt.timedelta(days=6)

    def week_of(d):
        i = (d - weeks[0]).days // 7
        return i if 0 <= i < 13 else None

    shares = lag_shares(con)
    flows = defaultdict(lambda: defaultdict(D))
    book = con.execute("SELECT sum(debit - credit) FROM stg.gl WHERE account = '1000' AND txn_date <= ?", [asof]).fetchone()[0]
    rec = con.execute("""SELECT sum(bank_balance), sum(deposits_in_transit), sum(outstanding_payments), sum(bank_items_not_in_books),
                                sum(book_errors), sum(book_balance) FROM marts.bank_rec WHERE month_end = ?""", [asof]).fetchone()
    if rec[0] is None:
        raise ValueError(f"no bank reconciliation at {as_of}: the cash forecast starts from a reconciled bank balance")
    opening = rec[0]
    items = con.execute("""SELECT entity, kind, ref, item_date, amount, age_days FROM marts.bank_rec_items
                           WHERE month_end = ? AND kind IN ('deposit_in_transit', 'outstanding_payment')""", [asof]).fetchall()
    held_out = [{"entity": e, "ref": ref, "date": str(d), "amount": a} for e, k, ref, d, a, age in items
                if k == "deposit_in_transit" and age > deposit_clear_days]
    for e, k, ref, d, a, age in items:
        if k == "outstanding_payment":
            flows[0]["outstanding_checks"] += a
        elif age <= deposit_clear_days:
            flows[0]["deposits_in_transit"] += a
    opening_bridge = {"book_cash": book, "bank_cash": opening, "deposits_in_transit": rec[1], "outstanding_payments": rec[2],
                      "bank_items_not_in_books": rec[3], "book_errors": rec[4],
                      "deposits_not_counted": sum((x["amount"] for x in held_out), D(0))}
    rev = dict(con.execute("SELECT period, net_revenue FROM marts.kpis_monthly").fetchall())
    for period in sorted(rev)[-4:]:
        mid = period + dt.timedelta(days=14)
        for b, s in shares.items():
            pay = mid + dt.timedelta(days=MID[b])
            if pay > asof:
                w = week_of(pay)
                if w is not None:
                    flows[w]["collections_existing_ar"] += rev[period] * s
    new_rev_total = D(0)
    for line in forecast_lines:
        m = dt.date.fromisoformat(line["period"])
        days = ((m.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - m).days
        daily = D(line["Net Revenue"]) / days
        for i in range(days):
            d = m + dt.timedelta(days=i)
            if asof < d <= horizon_end:
                new_rev_total += daily
                for b, s in shares.items():
                    w = week_of(d + dt.timedelta(days=MID[b]))
                    if w is not None:
                        flows[w]["collections_new_services"] += daily * s
    runs = con.execute("SELECT pay_date, sum(gross_pay + employer_taxes_benefits) FROM stg.payroll GROUP BY 1 ORDER BY 1").fetchall()
    avg_run = sum(r[1] for r in runs[-3:]) / 3
    d = runs[-1][0] + dt.timedelta(days=14)
    while d <= horizon_end:
        if (w := week_of(d)) is not None:
            flows[w]["payroll"] -= avg_run
        d += dt.timedelta(days=14)
    for due, amt in con.execute("SELECT due_date, amount FROM stg.ap_bills WHERE paid_date IS NULL").fetchall():
        w = week_of(max(due, weeks[0]))
        if w is not None:
            flows[w]["accounts_payable_open"] -= amt
    last_month = con.execute("SELECT max(date_trunc('month', bill_date)) FROM stg.ap_bills").fetchone()[0]
    for vendor, bill_date, amt in con.execute("""SELECT vendor_id, bill_date, amount FROM stg.ap_bills
                                                 WHERE date_trunc('month', bill_date) = ?""", [last_month]).fetchall():
        for k in (1, 2, 3):
            nb = (bill_date.replace(day=1) + dt.timedelta(days=32 * k)).replace(day=min(bill_date.day, 28))
            if (w := week_of(nb + dt.timedelta(days=30))) is not None:
                flows[w]["accounts_payable_recurring"] -= amt
    out, bal = [], opening
    cats = ["deposits_in_transit", "outstanding_checks", "collections_existing_ar", "collections_new_services", "payroll", "accounts_payable_open", "accounts_payable_recurring"]
    for i, ws in enumerate(weeks):
        row = {"week_start": ws.isoformat(), "opening": bal.quantize(D("0.01"))}
        for c in cats:
            row[c] = flows[i][c].quantize(D("0.01"))
        bal = bal + sum(flows[i][c] for c in cats)
        row["closing"] = bal.quantize(D("0.01"))
        out.append(row)
    low = min(out, key=lambda r: r["closing"])
    new_collected = sum(r["collections_new_services"] for r in out)
    return {"as_of": as_of, "opening_cash": opening, "opening_basis": "bank", "opening_bridge": opening_bridge,
            "deposits_held_out": held_out, "weeks": out, "minimum_week": low["week_start"], "minimum_closing": low["closing"],
            "new_service_revenue_in_horizon": new_rev_total.quantize(D("0.01")), "new_service_collections_in_horizon": new_collected,
            "assumptions": ["Opening cash is the reconciled bank balance; deposits in transit and outstanding checks settle in week 1",
                            f"Deposits not on the bank after {deposit_clear_days} days are not counted (open exception)",
                            "Lag buckets pay at their midpoint", "Elapsed lag buckets are assumed already collected",
                            "Recurring vendor bills repeat at last month's amounts", "Payroll repeats the average of the last 3 runs",
                            "No owner distributions, debt service, or capital spending are modeled"]}
