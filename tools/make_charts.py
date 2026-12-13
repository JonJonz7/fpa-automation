"""README charts as plain SVG (no chart library needed). Run after `make close`:
    PYTHONPATH=src python3 tools/make_charts.py
Light and dark mode come from the viewer's color-scheme setting. Blue = favorable, red = unfavorable
(validated blue/red pair); text stays in text colors. Each mark has a <title> for hover where SVG is inline."""
from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fpa import bridge, cash, forecast  # noqa: E402
from fpa.warehouse import Config, connect  # noqa: E402

STYLE = """<style>
  .bg{fill:#ffffff} .t1{fill:#191919} .t2{fill:#666666} .grid{stroke:#e6e6e6} .axis{stroke:#bdbdbd}
  .fav{fill:#257de0} .unf{fill:#ec4647} .line{stroke:#257de0;fill:none} .dot{fill:#257de0;stroke:#ffffff}
  @media (prefers-color-scheme: dark){ .bg{fill:#191919} .t1{fill:#efefef} .t2{fill:#9c9c9c} .grid{stroke:#2e2e2e}
    .axis{stroke:#555555} .fav{fill:#338ced} .unf{fill:#eb6263} .line{stroke:#338ced} .dot{fill:#338ced;stroke:#191919} }
  text{font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif}
</style>"""


def m(x) -> str:
    x = Decimal(str(x))
    s = f"${abs(x) / 1000000:.2f}M" if abs(x) >= 1000000 else f"${abs(x) / 1000:,.0f}K" if abs(x) >= 1000 else f"${abs(x):,.0f}"
    return ("−" if x < 0 else "+") + s


def bridge_svg(b) -> str:
    steps = [("Volume (more visits)", b["volume"]), ("Payer mix", b["mix"]), ("Price and other", b["rate_and_other"])]
    W, H, left, right, top, row = 720, 250, 190, 120, 78, 46
    span = max(abs(v) for _, v in steps)
    zero = left + (W - left - right) * (0 if min(v for _, v in steps) >= 0 else 0.5)
    scale = (W - left - right - (zero - left)) / float(span)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
           f'aria-label="Net revenue vs budget, explained by volume, payer mix, and price">', STYLE,
           f'<rect class="bg" width="{W}" height="{H}" rx="8"/>',
           f'<text class="t1" x="20" y="32" font-size="18" font-weight="600">Revenue beat budget by {m(b["actual"] - b["budget"])[1:]}</text>',
           f'<text class="t2" x="20" y="54" font-size="13">Budget {m(b["budget"])[1:]} → actual {m(b["actual"])[1:]}, FY2026. '
           f'What caused the difference:</text>']
    for i, (name, v) in enumerate(steps):
        y = top + i * row
        w = max(abs(float(v)) * scale, 2)
        x = zero if v >= 0 else zero - w
        cls = "fav" if v >= 0 else "unf"
        out.append(f'<text class="t1" x="{left - 12}" y="{y + 19}" font-size="13" text-anchor="end">{name}</text>')
        out.append(f'<rect class="{cls}" x="{x:.1f}" y="{y + 4}" width="{w:.1f}" height="22" rx="4"><title>{name}: {m(v)}</title></rect>')
        out.append(f'<text class="t1" x="{(x + w + 8) if v >= 0 else (x - 8):.1f}" y="{y + 20}" font-size="13" '
                   f'text-anchor="{"start" if v >= 0 else "end"}">{m(v)}</text>')
    out.append(f'<line class="axis" x1="{zero}" x2="{zero}" y1="{top - 4}" y2="{top + 3 * row}" stroke-width="1"/>')
    out.append(f'<text class="t2" x="20" y="{H - 16}" font-size="12">Blue raised revenue, red lowered it. '
               f'The three bars add up exactly to the gap.</text></svg>')
    return "\n".join(out)


def cash_svg(c) -> str:
    weeks = c["weeks"]
    vals = [float(w["closing"]) for w in weeks]
    W, H, left, right, top, bottom = 720, 300, 70, 30, 70, 50
    lo, hi = min(vals + [float(c["opening_cash"])]), max(vals)
    lo, hi = (lo // 250000) * 250000, ((hi // 250000) + 1) * 250000
    px = lambda i: left + i * (W - left - right) / (len(vals) - 1)
    py = lambda v: top + (hi - v) / (hi - lo) * (H - top - bottom)
    k = min(range(len(vals)), key=vals.__getitem__)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
           f'aria-label="13-week cash forecast, week-end bank balance">', STYLE, f'<rect class="bg" width="{W}" height="{H}" rx="8"/>',
           f'<text class="t1" x="20" y="32" font-size="18" font-weight="600">Week-end cash never falls below {m(vals[k])[1:]} in the next 13 weeks</text>',
           f'<text class="t2" x="20" y="54" font-size="13">Week-end bank balance, starting from the real bank balance '
           f'on June 30, 2026 ({m(c["opening_cash"])[1:]})</text>']
    v = lo
    while v <= hi + 1:
        out.append(f'<line class="grid" x1="{left}" x2="{W - right}" y1="{py(v):.1f}" y2="{py(v):.1f}" stroke-width="1"/>')
        out.append(f'<text class="t2" x="{left - 8}" y="{py(v) + 4:.1f}" font-size="11" text-anchor="end">${v / 1e6:.2f}M</text>')
        v += 250000
    pts = " ".join(f"{px(i):.1f},{py(x):.1f}" for i, x in enumerate(vals))
    out.append(f'<polyline class="line" points="{pts}" stroke-width="2" stroke-linejoin="round"/>')
    for i, (w, x) in enumerate(zip(weeks, vals)):
        r = 5 if i == k else 3
        out.append(f'<circle class="dot" cx="{px(i):.1f}" cy="{py(x):.1f}" r="{r}" stroke-width="2">'
                   f'<title>Week of {w["week_start"]}: {m(x)[1:]}</title></circle>')
        if i % 2 == 0:
            out.append(f'<text class="t2" x="{px(i):.1f}" y="{H - bottom + 18}" font-size="11" text-anchor="middle">{w["week_start"][5:]}</text>')
    out.append(f'<text class="t1" x="{px(k):.1f}" y="{py(vals[k]) + 22:.1f}" font-size="12" text-anchor="middle">'
               f'Lowest: {m(vals[k])[1:]} (week of {weeks[k]["week_start"]})</text>')
    out.append(f'<text class="t2" x="20" y="{H - 10}" font-size="12">Week starting (month-day). Deposits the bank never received are not counted.</text></svg>')
    return "\n".join(out)


def main():
    cfg = Config.load(ROOT / "configs/fpa.yaml")
    con = connect(cfg)
    b = bridge.revenue_bridge(con, "2025-07-01", cfg["as_of"])
    vid = con.execute("SELECT version_id FROM ops.forecast_versions WHERE cutoff = '2026-06-01' AND scenario = 'base' ORDER BY version_no DESC LIMIT 1").fetchone()[0]
    c = cash.thirteen_weeks(con, cfg["as_of"], forecast.load_version(con, vid)["lines"], int(cfg["bank_rec"]["deposit_clear_days"]))
    (ROOT / "docs/img/revenue_bridge.svg").write_text(bridge_svg(b))
    (ROOT / "docs/img/cash_13_weeks.svg").write_text(cash_svg(c))
    print("wrote docs/img/revenue_bridge.svg, docs/img/cash_13_weeks.svg")


if __name__ == "__main__":
    main()
