"""fpa build | close | approve | audit"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import governance, pack
from .close import run
from .pipeline import build
from .warehouse import Config


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fpa")
    ap.add_argument("--config", default="configs/fpa.yaml")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help="load sources, run models, controls, and data tests")
    c = sub.add_parser("close", help="the whole monthly cycle, then the Excel pack")
    c.add_argument("--out", default="out")
    c.add_argument("--role", default="manager", choices=list(governance.ROLES))
    for name in ("review", "approve"):
        a = sub.add_parser(name, help=f"{name} a forecast version (preparer, reviewer, approver must differ)")
        a.add_argument("version_id")
        a.add_argument("--actor", required=True)
        a.add_argument("--role", required=True, choices=list(governance.ROLES))
    lk = sub.add_parser("lock-budget", help="lock a budget version (controller)")
    lk.add_argument("version")
    lk.add_argument("--actor", required=True)
    lk.add_argument("--role", required=True, choices=list(governance.ROLES))
    d = sub.add_parser("drill", help="from a P&L number to its source rows")
    d.add_argument("--line", required=True)
    d.add_argument("--period", help="YYYY-MM; omit for the year")
    d.add_argument("--entity")
    d.add_argument("--rows", type=int, default=15)
    rn = sub.add_parser("runs", help="run history")
    rn.add_argument("--last", type=int, default=10)
    sub.add_parser("audit", help="verify the audit chain")
    args = ap.parse_args(argv)
    cfg = Config.load(args.config)
    t = time.time()
    if args.cmd == "build":
        _, s = build(cfg)
        print(json.dumps({"run_id": s["run_id"], "tests": s["tests"], "exceptions": len(s["exceptions"]),
                          "warnings": s["load"]["warnings"]}, indent=1))
    elif args.cmd == "close":
        con, r = run(cfg)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        p = pack.write(con, r, out / f"management_pack_{cfg['as_of'][:7]}.xlsx", role=args.role)
        (out / "commentary.md").write_text("\n\n".join(r["commentary"]["text"]) + "\n")
        print("\n".join(r["commentary"]["text"]))
        print(f"\npack {p}  |  {len(r['commentary']['dropped'])} sentences dropped by the number guard  |  {time.time() - t:.1f}s")
        for name, f in list(r["versions"].items()) + list(r["forward"].items()):
            print(f"  {f['version_id']:<28} {name}")
    elif args.cmd in ("review", "approve", "lock-budget"):
        from .warehouse import connect
        con = connect(cfg)
        try:
            if args.cmd == "lock-budget":
                h = governance.lock_budget(con, args.version, args.actor, args.role)
                print(f"locked '{args.version}' (rows hash {h[:12]}) by {args.actor}")
            else:
                getattr(governance, args.cmd)(con, args.version_id, args.actor, args.role)
                print(f"{ {'review': 'reviewed', 'approve': 'approved'}[args.cmd]} {args.version_id} by {args.actor}")
        except governance.Denied as e:
            print(f"refused: {e}")
            return 2
    elif args.cmd == "drill":
        from .warehouse import connect
        con = connect(cfg)
        w, p = ["pnl_line = ?"], [args.line]
        if args.period:
            w.append("strftime(period, '%Y-%m') = ?")
            p.append(args.period)
        if args.entity:
            w.append("entity = ?")
            p.append(args.entity)
        where = " AND ".join(w)
        act = con.execute(f"SELECT coalesce(sum(actual), 0), coalesce(sum(budget), 0) FROM marts.bva WHERE {where}", p).fetchone()
        print(f"{args.line} {args.period or 'FY'} {args.entity or 'all entities'}: actual {act[0]:,.2f}  budget {act[1]:,.2f}  "
              f"variance {act[0] - act[1]:,.2f}")
        for e, a, per, amt, n, ev in con.execute(f"""SELECT entity, account, strftime(period, '%Y-%m'), amount, source_rows, evidence
                                                     FROM marts.evidence_index WHERE {where} ORDER BY abs(amount) DESC""", p).fetchall():
            print(f"  {e:<6} {a} {per} {amt:>14,.2f}  {n:>4} rows  {ev}")
        print("  largest source rows:")
        for ev, d_, num, name, memo, amt in con.execute(f"""SELECT evidence_id, txn_date, num, name, memo, amount_natural FROM int.gl_pnl
                                                           WHERE {where.replace('period', 'period')} ORDER BY abs(amount_natural) DESC LIMIT ?""",
                                                        p + [args.rows]).fetchall():
            print(f"    {ev:<36} {d_} {num:<20} {name[:22]:<22} {memo[:30]:<30} {amt:>12,.2f}")
    elif args.cmd == "runs":
        from .warehouse import connect
        for r in connect(cfg).execute("""SELECT run_id, started_utc, seconds, bank_source, files_loaded, files_skipped, control_exceptions,
                                         review_items, tests_passed || '/' || tests_total FROM ops.run_history ORDER BY started_utc DESC LIMIT ?""",
                                      [args.last]).fetchall():
            print("  ".join(str(x) for x in r))
    elif args.cmd == "audit":
        from .warehouse import connect
        ok, seq = governance.verify_chain(connect(cfg))
        print("audit chain intact" if ok else f"audit chain broken at row {seq}")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
