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
    a = sub.add_parser("approve", help="approve a forecast version")
    a.add_argument("version_id")
    a.add_argument("--actor", required=True)
    a.add_argument("--role", required=True, choices=list(governance.ROLES))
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
    elif args.cmd == "approve":
        from .warehouse import connect
        con = connect(cfg)
        try:
            governance.approve(con, args.version_id, args.actor, args.role)
            print(f"approved {args.version_id} by {args.actor}")
        except governance.Denied as e:
            print(f"refused: {e}")
            return 2
    elif args.cmd == "audit":
        from .warehouse import connect
        ok, seq = governance.verify_chain(connect(cfg))
        print("audit chain intact" if ok else f"audit chain broken at row {seq}")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
