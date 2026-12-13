"""Driver-based rolling forecast with immutable versions, scenarios, sensitivities, and accuracy.

Drivers (consolidated, intercompany eliminated):
  visits           = budget visits for the month x run-rate ratio (actual / budget visits, trailing 3 months)
  net revenue      = visits x net revenue per visit (trailing 3 months, GL basis)
  payroll lines    = trailing cost per pay run x pay runs in the month (biweekly: some months have 3)
  supplies, lab    = visits x trailing cost per visit
  revenue cycle    = 4% of net revenue (contract term)
  insurance        = trailing 12-month average (premiums are quarterly)
  other fixed      = trailing 3-month average
Months after June 2026 reuse FY2026 budget seasonality (ASSUMPTION: next year's budget is not loaded).

A version is identified by cutoff, scenario, and a hash of every input. Same inputs: the existing version
is returned. Different inputs (a late journal, a new assumption): a new version number. Nothing is overwritten.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from decimal import Decimal

SCENARIOS = {
    "base": {"visits": "1.00", "rate": "1.00", "why": "Run-rate continues"},
    "upside": {"visits": "1.05", "rate": "1.01", "why": "Stronger season; Summit back on contract rates"},
    "downside": {"visits": "0.92", "rate": "0.97", "why": "Softer volume; underpayments persist and denials rise 2 points"},
}
PAYROLL_LINES = ("Provider Compensation", "Clinical Staff Compensation", "Support Staff Compensation", "Corporate Compensation",
                 "Benefits and Payroll Taxes")
PER_VISIT = ("Medical Supplies", "Lab Costs")
D = Decimal


def _months(start: dt.date, n: int):
    m = start
    for _ in range(n):
        m = (m.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        yield m


def _pay_runs(con, month: dt.date) -> int:
    first = con.execute("SELECT min(pay_date) FROM stg.payroll").fetchone()[0]
    end = (month.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    d, n = first, 0
    while d < end:
        if d >= month:
            n += 1
        d += dt.timedelta(days=14)
    return n


def _actuals(con, cutoff: dt.date, known_as_of: dt.date | None):
    """Consolidated actuals by month and line, using only journals entered by known_as_of."""
    cond = "AND g.create_date <= ?" if known_as_of else ""
    args = [cutoff] + ([known_as_of] if known_as_of else [])
    return con.execute(f"""
        SELECT g.period, g.pnl_line, sum(g.amount_natural)
        FROM int.gl_pnl g JOIN marts.pnl_lines l USING (pnl_line)
        WHERE l.kind <> 'intercompany' AND g.period <= ? {cond} GROUP BY 1, 2 ORDER BY 1, 2""", args).fetchall()


def build(con, cutoff: str, scenario: str = "base", horizon_months: int = 9, known_as_of: str | None = None,
          visits_factor: Decimal | None = None, rate_factor: Decimal | None = None, persist: bool = True) -> dict:
    cut = dt.date.fromisoformat(cutoff + "-01") if len(cutoff) == 7 else dt.date.fromisoformat(cutoff)
    known = dt.date.fromisoformat(known_as_of) if known_as_of else None
    sc = SCENARIOS[scenario]
    vf = visits_factor if visits_factor is not None else D(sc["visits"])
    rf = rate_factor if rate_factor is not None else D(sc["rate"])
    act = _actuals(con, cut, known)
    by = {}
    for period, line, amt in act:
        by.setdefault(period, {})[line] = amt
    trailing = sorted(by)[-3:]
    visits = dict(con.execute("SELECT period, sum(visits) FROM int.clinic_visits GROUP BY 1").fetchall())
    bvis = dict(con.execute("SELECT period, sum(visits) FROM stg.budget_drivers GROUP BY 1").fetchall())
    ratio = D(sum(visits[m] for m in trailing)) / D(sum(bvis[m] for m in trailing))
    t_rev = sum(sum((by[m].get(x, 0) for x in ("Gross Charges", "Contractual Adjustments", "Denials and Bad Debt")), D(0)) for m in trailing)
    nrpv = t_rev / D(sum(visits[m] for m in trailing))
    runs = {m: _pay_runs(con, m) for m in trailing}
    per_run = {line: sum((by[m].get(line, D(0)) for m in trailing), D(0)) / sum(runs.values()) for line in PAYROLL_LINES}
    per_visit = {line: sum((by[m].get(line, D(0)) for m in trailing), D(0)) / D(sum(visits[m] for m in trailing)) for line in PER_VISIT}
    last12 = sorted(by)[-12:]
    fixed = {}
    for line in ("Occupancy", "Technology", "Marketing", "General and Admin", "Depreciation"):
        fixed[line] = sum((by[m].get(line, D(0)) for m in trailing), D(0)) / 3
    fixed["Insurance"] = sum((by[m].get("Insurance", D(0)) for m in last12), D(0)) / len(last12)
    lines = []
    for m in _months(cut, horizon_months):
        season_month = m.replace(year=m.year - 1) if m not in bvis else m
        v = (D(bvis[season_month]) * ratio * vf).quantize(D("1"))
        rev = (v * nrpv * rf).quantize(D("0.01"))
        f = {"Net Revenue": rev, "Revenue Cycle Cost": (rev * D("0.04")).quantize(D("0.01"))}
        for line in PAYROLL_LINES:
            f[line] = (per_run[line] * _pay_runs(con, m)).quantize(D("0.01"))
        for line in PER_VISIT:
            f[line] = (per_visit[line] * v).quantize(D("0.01"))
        for line, amt in fixed.items():
            f[line] = amt.quantize(D("0.01"))
        opex = sum((amt for k, amt in f.items() if k not in ("Net Revenue", "Depreciation")), D(0))
        lines.append({"period": m.isoformat(), "visits": int(v), **{k: str(x) for k, x in f.items()},
                      "Opex": str(opex), "EBITDA": str(rev - opex)})
    assumptions = {"scenario": scenario, "visits_factor": str(vf), "rate_factor": str(rf), "run_rate_ratio": str(ratio.quantize(D("0.0001"))),
                   "net_revenue_per_visit": str(nrpv.quantize(D("0.01"))), "trailing_months": [m.isoformat() for m in trailing],
                   "known_as_of": known_as_of, "next_year_seasonality": "FY2026 budget (ASSUMPTION)"}
    inputs_hash = hashlib.sha256(json.dumps({"actuals": [(str(p), l, str(a)) for p, l, a in act], "assumptions": assumptions},
                                            sort_keys=True).encode()).hexdigest()[:16]
    result = {"cutoff": cut.isoformat(), "scenario": scenario, "inputs_hash": inputs_hash, "assumptions": assumptions, "lines": lines}
    if persist:
        result["version_id"], result["new"] = _save(con, result)
    return result


def _save(con, r):
    con.execute("""CREATE TABLE IF NOT EXISTS ops.forecast_versions (version_id VARCHAR PRIMARY KEY, cutoff DATE, scenario VARCHAR,
                   version_no INT, inputs_hash VARCHAR, created_utc TIMESTAMP, status VARCHAR, assumptions VARCHAR, lines VARCHAR)""")
    same = con.execute("SELECT version_id FROM ops.forecast_versions WHERE cutoff = ? AND scenario = ? AND inputs_hash = ?",
                       [r["cutoff"], r["scenario"], r["inputs_hash"]]).fetchone()
    if same:
        return same[0], False
    n = con.execute("SELECT coalesce(max(version_no), 0) + 1 FROM ops.forecast_versions WHERE cutoff = ? AND scenario = ?",
                    [r["cutoff"], r["scenario"]]).fetchone()[0]
    vid = f"FC-{r['cutoff'][:7]}-{r['scenario']}-v{n}"
    con.execute("INSERT INTO ops.forecast_versions VALUES (?, ?, ?, ?, ?, ?, 'draft', ?, ?)",
                [vid, r["cutoff"], r["scenario"], n, r["inputs_hash"], dt.datetime.now(dt.timezone.utc).replace(tzinfo=None),
                 json.dumps(r["assumptions"]), json.dumps(r["lines"])])
    return vid, True


def load_version(con, vid):
    row = con.execute("SELECT version_id, cutoff, scenario, status, inputs_hash, assumptions, lines FROM ops.forecast_versions WHERE version_id = ?",
                      [vid]).fetchone()
    if not row:
        raise KeyError(vid)
    return {"version_id": row[0], "cutoff": str(row[1]), "scenario": row[2], "status": row[3], "inputs_hash": row[4],
            "assumptions": json.loads(row[5]), "lines": json.loads(row[6])}


def accuracy(con, vid) -> dict:
    """WAPE, MAE, and bias of a version against actuals that exist now. MAPE is not used: it explodes
    when an actual is near zero (EBITDA in a three-payroll month), and it weights small months heavily."""
    v = load_version(con, vid)
    k = {r[0].isoformat(): r for r in con.execute("SELECT period, visits, net_revenue, ebitda FROM marts.kpis_monthly").fetchall()}
    out = {}
    for metric, idx in (("visits", 1), ("Net Revenue", 2), ("EBITDA", 3)):
        pairs = [(D(str(l[metric] if metric != "visits" else l["visits"])), D(str(k[l["period"]][idx])))
                 for l in v["lines"] if l["period"] in k and k[l["period"]][idx] is not None]
        if not pairs:
            continue
        err = sum(abs(f - a) for f, a in pairs)
        out[metric] = {"months": len(pairs), "wape": float((err / sum(abs(a) for _, a in pairs)).quantize(D("0.0001"))),
                       "mae": float((err / len(pairs)).quantize(D("0.01"))),
                       "bias": float((sum(f - a for f, a in pairs) / sum(abs(a) for _, a in pairs)).quantize(D("0.0001")))}
    return out


def sensitivity(con, cutoff: str, visits=(D("0.90"), D("0.95"), D("1.00"), D("1.05"), D("1.10")),
                rates=(D("0.95"), D("0.975"), D("1.00"), D("1.025"), D("1.05")), horizon_months: int = 3) -> dict:
    """Two-variable table: forecast-period EBITDA by visit factor (rows) and net-revenue-per-visit factor (columns)."""
    grid = {}
    for vf in visits:
        for rf in rates:
            r = build(con, cutoff, "base", horizon_months, visits_factor=vf, rate_factor=rf, persist=False)
            grid[(str(vf), str(rf))] = sum(D(l["EBITDA"]) for l in r["lines"])
    return {"visits": [str(x) for x in visits], "rates": [str(x) for x in rates], "ebitda": grid}
