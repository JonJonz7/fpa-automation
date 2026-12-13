"""The monthly cycle in one call: build, bridge, forecasts (with the late-journal version), accuracy,
scenarios, sensitivity, 13-week cash, commentary. Returns one dict the pack and the CLI both use."""
from __future__ import annotations

from decimal import Decimal

from . import bridge, cash, commentary, forecast, governance
from .pipeline import build


def run(cfg, actor="analyst.a", role="analyst"):
    con, s = build(cfg)
    start, end = "2025-07-01", cfg["as_of"]
    br = bridge.revenue_bridge(con, start, end)
    k = con.execute("""SELECT sum(visits), sum(net_revenue), sum(budget_net_revenue), sum(ebitda), sum(budget_ebitda)
                       FROM marts.kpis_monthly WHERE period BETWEEN ? AND ?""", [start, end]).fetchone()
    kpi = dict(zip(["visits", "net_revenue", "budget_net_revenue", "ebitda", "budget_ebitda"], k))
    versions = {}
    # forecasts as they were known at the time, then again after the late journal arrived
    for name, cutoff, horizon, known in (("December", "2025-12", 6, "2026-01-08"), ("March as first run", "2026-03", 3, "2026-04-08"),
                                         ("March after late journal", "2026-03", 3, None)):
        f = forecast.build(con, cutoff, "base", horizon, known_as_of=known)
        if f["new"]:
            governance.record_creation(con, f["version_id"], actor, role)
        versions[name] = f
    acc = {n: forecast.accuracy(con, f["version_id"]) for n, f in versions.items()}
    forward = {}
    for sc in forecast.SCENARIOS:
        f = forecast.build(con, cfg["as_of"][:7], sc, 9)
        if f["new"]:
            governance.record_creation(con, f["version_id"], actor, role)
        forward[sc] = f
    sens = forecast.sensitivity(con, cfg["as_of"][:7])
    cf = cash.thirteen_weeks(con, cfg["as_of"], forward["base"]["lines"], int(cfg["bank_rec"]["deposit_clear_days"]))
    owners = cfg["owners"]
    top = con.execute("""SELECT pnl_line, sum(favorable_variance) v FROM marts.pnl_consolidated WHERE period BETWEEN ? AND ?
                         AND kind IN ('expense') GROUP BY 1 ORDER BY abs(v) DESC LIMIT 3""", [start, end]).fetchall()
    top_lines = [(l, v, owners.get(l, "Controller")) for l, v in top]
    acc_named = {"December": acc["December"], "March": acc["March after late journal"]}
    text = commentary.write(br, kpi, cf, acc_named, top_lines, s["exceptions"])
    return con, {"summary": s, "bridge": br, "kpi": kpi, "versions": versions, "accuracy": acc, "forward": forward,
                 "sensitivity": sens, "cash": cf, "commentary": text}
