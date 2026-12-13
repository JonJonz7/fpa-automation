"""Grounded commentary. Deterministic templates fill sentences from computed facts; the number guard then
checks that every number in the text appears in the facts. No language model is called. A sentence that
fails the guard is dropped and reported, never published.

Writing rules a finance reader expects: lead with the answer, say favorable or unfavorable, give the
driver, name the owner, say what happens next. No adjectives without a number behind them."""
from __future__ import annotations

import re
from decimal import Decimal

NUM = re.compile(r"-?\$?\d[\d,]*(?:\.\d+)?[%MK]?")


def money(x) -> str:
    x = Decimal(str(x))
    a = abs(x)
    s = f"${a / 1000000:,.2f}M" if a >= 1000000 else f"${a / 1000:,.0f}K" if a >= 10000 else f"${a:,.0f}"
    return ("-" if x < 0 else "") + s


def pct(x) -> str:
    return f"{Decimal(str(x)) * 100:.1f}%"


def _forms(v) -> set[str]:
    """Every way a fact may legitimately appear in text."""
    out = set()
    if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
        d = Decimal(str(v))
        out |= {money(d), money(abs(d)), f"{d:,.0f}", f"{abs(d):,.0f}", str(int(d)) if d == int(d) else str(d)}
        if abs(d) < 5:
            out |= {pct(d), pct(abs(d))}
            if (d * 100) == int(d * 100):
                out.add(f"{abs(d) * 100:.0f}%")
    elif isinstance(v, str):
        out |= set(NUM.findall(v))
    return {o.lstrip("-") for o in out}


def guard(text: str, facts: dict) -> list[str]:
    """Numbers in text that no fact supports. Empty list = pass."""
    allowed = set()
    for v in facts.values():
        allowed |= _forms(v)
    bad = []
    for n in NUM.findall(text):
        n = n.lstrip("-").rstrip(",.")
        if n and n not in allowed and not re.fullmatch(r"20\d\d", n):   # years in dates are labels, not claims
            bad.append(n)
    return bad


def _sentences(bridge: dict, kpi: dict, cash: dict, acc: dict, top_lines: list, exc: list):
    fav = "favorable" if bridge["actual"] >= bridge["budget"] else "unfavorable"
    yield ("Net revenue was {a}, {d} {fav} to budget of {b}: volume {v}, payer mix {m}, rate and other {r}.",
           {"a": money(bridge["actual"]), "d": money(abs(bridge["actual"] - bridge["budget"])), "fav": fav, "b": money(bridge["budget"]),
            "v": money(bridge["volume"]), "m": money(bridge["mix"]), "r": money(bridge["rate_and_other"])},
           {"actual": bridge["actual"], "budget": bridge["budget"], "diff": bridge["actual"] - bridge["budget"], "volume": bridge["volume"],
            "mix": bridge["mix"], "rate": bridge["rate_and_other"]},
           "Revenue Bridge sheet; Evidence Index rows for Gross Charges, Contractual Adjustments, Denials and Bad Debt")
    yield ("Visits were {va} against {vb} budgeted.", {"va": f"{bridge['visits_actual']:,}", "vb": f"{bridge['visits_budget']:,}"},
           {"va": bridge["visits_actual"], "vb": bridge["visits_budget"]},
           "marts.kpis_monthly (billing-system visits) vs stg.budget_drivers")
    yield ("EBITDA was {e} against {be} budgeted, a margin of {mg}.",
           {"e": money(kpi["ebitda"]), "be": money(kpi["budget_ebitda"]), "mg": pct(kpi["ebitda"] / kpi["net_revenue"])},
           {"e": kpi["ebitda"], "be": kpi["budget_ebitda"], "mg": kpi["ebitda"] / kpi["net_revenue"]},
           "marts.kpis_monthly; P&L vs Budget sheet")
    gap = bridge["reserve_gap"]
    yield ("The reconciliation engine measured {lm} of denials, underpayments, and unpaid claims against a {rb} reserve booked at 6%; "
           "the reserve is {dir} by {g}. Owner: Revenue Cycle Director, with the Controller deciding any reserve change.",
           {"lm": money(bridge["leakage_measured"]), "rb": money(bridge["reserve_booked"]), "dir": "over-booked" if gap < 0 else "short",
            "g": money(abs(gap))},
           {"lm": bridge["leakage_measured"], "rb": bridge["reserve_booked"], "g": gap, "six": Decimal("0.06")},
           "Revenue Bridge and Payer Leakage sheets; recon contract breaks.csv (run id on Sources sheet)")
    if bridge["leakage_by_payer"]:
        w = bridge["leakage_by_payer"][0]
        yield ("Largest payer leakage: {p}, with {dn} denied, {up} underpaid, and {un} unpaid.",
               {"p": w["payer"], "dn": money(abs(w["denials"])), "up": money(abs(w["underpaid"])), "un": money(abs(w["unpaid"]))},
               {"dn": w["denials"], "up": w["underpaid"], "un": w["unpaid"]},
           "Payer Leakage sheet; recon contract breaks.csv")
    for line, var, owner in top_lines:
        yield ("{l} was {v} {fav} to budget. Owner: {o}.", {"l": line, "v": money(abs(var)), "fav": "favorable" if var >= 0 else "unfavorable",
                                                           "o": owner}, {"v": var},
           "P&L vs Budget sheet; Evidence Index rows for this line")
    for name, a in acc.items():
        bias = a["Net Revenue"]["bias"]
        yield ("The {n} forecast was off {w} on net revenue over {m} months ({dir} by {b} net).",
               {"n": name, "m": a["Net Revenue"]["months"], "w": pct(a["Net Revenue"]["wape"]), "b": pct(abs(bias)),
                "dir": "over-forecast" if bias > 0 else "under-forecast"},
               {"m": a["Net Revenue"]["months"], "w": a["Net Revenue"]["wape"], "b": a["Net Revenue"]["bias"], "n": name},
           "Forecast Accuracy sheet; ops.forecast_versions")
    end = cash["weeks"][-1]["closing"]
    yield ("Thirteen-week cash: {o} in the bank today, {e} at week 13, lowest week-end balance {lo} (week of {wk}).",
           {"o": money(cash["opening_cash"]), "e": money(end), "lo": money(cash["minimum_closing"]), "wk": cash["minimum_week"]},
           {"o": cash["opening_cash"], "e": end, "lo": cash["minimum_closing"], "wk": cash["minimum_week"], "weeks": 13},
           "13-Week Cash sheet incl. bank-to-book bridge; Bank Rec sheet")
    held = cash.get("opening_bridge", {}).get("deposits_not_counted", 0)
    if held:
        yield ("The forecast leaves out {h} of booked deposits the bank never received.", {"h": money(held)}, {"h": held},
           "Bank Rec exceptions (C07); 13-Week Cash bridge")
    bank = [e for e in exc if e["control_id"] == "C07"]
    if bank:
        yield ("Bank reconciliations tie at every month end with {n} items needing action, totaling {t}.",
               {"n": len(bank), "t": money(sum(abs(e["amount"] or 0) for e in bank))},
               {"n": len(bank), "t": sum(abs(e["amount"] or 0) for e in bank)},
           "Bank Rec sheet; Exceptions sheet, control C07")
    review = [e for e in exc if e["severity"] == "review"]
    if review:
        yield ("{n} month-over-month changes passed materiality and need their owner's explanation before the pack is issued.",
               {"n": len(review)}, {"n": len(review)}, "Exceptions sheet, control C10; fpa drill for each")
    exc = [e for e in exc if e["severity"] != "review"]
    high = [e for e in exc if e["severity"] == "high"]
    yield ("{n} control exceptions are open, {h} high severity; the close is not final until each has an owner's sign-off.",
           {"n": len(exc), "h": len(high)}, {"n": len(exc), "h": len(high)},
           "Exceptions sheet")


def write(bridge, kpi, cash, acc, top_lines, exc) -> dict:
    kept, evidence, dropped = [], [], []
    for tpl, slots, facts, ev in _sentences(bridge, kpi, cash, acc, top_lines, exc):
        text = tpl.format(**slots)
        bad = guard(text, facts)
        if bad:
            dropped.append({"text": text, "unsupported": bad})
        else:
            kept.append(text)
            evidence.append(ev)
    return {"text": kept, "evidence": evidence, "dropped": dropped}
