"""Revenue bridge, budget to actual net revenue (GL basis), consolidated:

    budget + volume + payer mix + rate and other = actual          (ties exactly; rate is the residual)

    volume = (actual visits - budget visits) x budget net revenue per visit
    mix    = actual visits x (sum over payers of actual share x budget rate - budget share x budget rate)
    rate   = actual - budget - volume - mix

Then the economic view the GL does not show yet: the GL books a flat 6% denial reserve, while the
reconciliation engine measured what payers actually denied, underpaid, and left unpaid, by payer.
"""
from __future__ import annotations

from decimal import Decimal

RESERVE = Decimal("0.06")


def revenue_bridge(con, start: str, end: str) -> dict:
    p = [start, end]
    B = con.execute("SELECT sum(budget) FROM marts.pnl_consolidated WHERE kind = 'revenue' AND period BETWEEN ? AND ?", p).fetchone()[0]
    A = con.execute("SELECT sum(actual) FROM marts.pnl_consolidated WHERE kind = 'revenue' AND period BETWEEN ? AND ?", p).fetchone()[0]
    rows = con.execute("""
        WITH b AS (SELECT payer, sum(visits) AS vb, sum(visits * net_rev_per_visit) * (1 - ?) / sum(visits) AS rate_b
                   FROM stg.budget_drivers WHERE period BETWEEN ? AND ? GROUP BY 1),
             a AS (SELECT payer, sum(visits) AS va FROM stg.payer_visits WHERE period BETWEEN ? AND ? GROUP BY 1)
        SELECT payer, coalesce(vb, 0), coalesce(va, 0), coalesce(rate_b, 0) FROM b FULL JOIN a USING (payer) ORDER BY 1""",
                       [float(RESERVE), start, end, start, end]).fetchall()
    Vb = sum(Decimal(r[1]) for r in rows)
    Va = sum(Decimal(r[2]) for r in rows)
    avg_b = B / Vb
    mix_term = sum((Decimal(r[2]) / Va - Decimal(r[1]) / Vb) * Decimal(str(r[3])) for r in rows)
    volume = ((Va - Vb) * avg_b).quantize(Decimal("0.01"))
    mix = (Va * mix_term).quantize(Decimal("0.01"))
    rate = A - B - volume - mix
    leak = {lab: (n, v) for lab, n, v in con.execute("""
        SELECT primary_label, sum(items), sum(variance) FROM marts.payer_leakage
        WHERE service_month BETWEEN strftime(?::DATE, '%Y-%m') AND strftime(?::DATE, '%Y-%m') GROUP BY 1""", p).fetchall()}
    by_payer = con.execute("""
        SELECT payer, sum(variance) FILTER (WHERE primary_label = 'denial') AS denials,
               sum(variance) FILTER (WHERE primary_label = 'short_pay') AS underpaid,
               sum(variance) FILTER (WHERE primary_label = 'missing_actual') AS unpaid
        FROM marts.payer_leakage WHERE service_month BETWEEN strftime(?::DATE, '%Y-%m') AND strftime(?::DATE, '%Y-%m')
        GROUP BY 1 ORDER BY sum(variance)""", p).fetchall()
    reserve = -con.execute("SELECT sum(actual) FROM marts.pnl_consolidated WHERE pnl_line = 'Denials and Bad Debt' AND period BETWEEN ? AND ?", p).fetchone()[0]
    measured = -sum((v for lab, (n, v) in leak.items() if lab in ("denial", "short_pay", "missing_actual")), Decimal(0))
    return {"start": start, "end": end, "budget": B, "volume": volume, "mix": mix, "rate_and_other": rate, "actual": A,
            "visits_actual": int(Va), "visits_budget": int(Vb),
            "leakage": {k: {"items": int(n), "amount": v} for k, (n, v) in leak.items()},
            "leakage_by_payer": [{"payer": r[0], "denials": r[1] or 0, "underpaid": r[2] or 0, "unpaid": r[3] or 0} for r in by_payer],
            "reserve_booked": reserve, "leakage_measured": measured, "reserve_gap": measured - reserve}
