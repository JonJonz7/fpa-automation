"""Bank reconciliation: GL operating cash vs. the bank statement, every entity, every month end.

Matching (one pass at a time, earlier passes win):
  1. reference   the bank description carries the GL Num (EFT trace, check number, payroll run, transfer id,
                 ACH payment id). Lines sharing a reference are summed on both sides, so one payroll debit
                 matches the six clinic lines it pays. Same reference, different amount = a keying error.
  2. amount      no reference (branch deposits, fees): same entity, same signed amount, bank date 0 to
                 window days after the GL date, nearest first, one to one.

At each month end E:
  book balance - bank balance = sum(book lines dated <= E not on the bank by E)
                              - sum(bank lines dated <= E not in the books by E)
                              + sum(book - bank on matched pairs with different amounts)
The proof must leave zero unexplained. If it does not, something was missed and the rec is not done.

What a person does with each item:
  deposit in transit, outstanding check   nothing, unless old: deposits > deposit_clear_days, checks > stale_check_days
  bank item not in the books              book it (fee, returned item) or find out why it happened
  amount differs                          correct the entry; a difference divisible by 9 is usually a transposition
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal

D = Decimal


def _month_ends(start: dt.date, end: dt.date):
    m = start.replace(day=1)
    while m <= end:
        nxt = (m.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        yield nxt - dt.timedelta(days=1)
        m = nxt


def reconcile(con, cfg) -> dict:
    bc = cfg["bank_rec"]
    as_of = dt.date.fromisoformat(cfg["as_of"])
    pats = [re.compile(p) for p in bc["references"]]
    gl_ref = re.compile(bc["gl_reference"])
    book = con.execute(f"""SELECT entity, txn_date, num, amount_natural, evidence_id FROM stg.gl
                           WHERE account = ? AND num NOT LIKE ? ORDER BY entity, txn_date, source_line""",
                       [bc["account"], bc["opening_entries"]]).fetchall()
    bank = con.execute("SELECT entity, post_date, description, amount, evidence_id, balance FROM stg.bank ORDER BY seq").fetchall()
    B = [{"side": "book", "entity": e, "date": d, "ref": (gl_ref.match(n).group(1) if gl_ref.match(n) else n), "num": n, "amount": a,
          "evidence": ev, "pair": None} for e, d, n, a, ev in book]
    K = []
    for e, d, desc, a, ev, bal in bank:
        ref = next((m.group(1) for p in pats if (m := p.search(desc))), None)
        K.append({"side": "bank", "entity": e, "date": d, "ref": ref, "desc": desc, "amount": a, "evidence": ev, "balance": bal, "pair": None})

    # pass 1: reference, grouped
    gb, gk = defaultdict(list), defaultdict(list)
    for x in B:
        gb[(x["entity"], x["ref"])].append(x)
    for x in K:
        if x["ref"]:
            gk[(x["entity"], x["ref"])].append(x)
    pairs = []
    for k, ks in gk.items():
        bs = gb.get(k)
        if not bs:
            continue
        pid = len(pairs)
        pairs.append({"entity": k[0], "ref": k[1], "book": bs, "bank": ks, "how": "reference",
                      "difference": sum(x["amount"] for x in bs) - sum(x["amount"] for x in ks)})
        for x in bs + ks:
            x["pair"] = pid
    # pass 2: amount and date window, nearest first
    window = int(bc["date_window_days"])
    open_bank = defaultdict(list)
    for x in K:
        if x["pair"] is None:
            open_bank[(x["entity"], x["amount"])].append(x)
    for x in B:
        if x["pair"] is not None:
            continue
        cands = [y for y in open_bank.get((x["entity"], x["amount"]), [])
                 if y["pair"] is None and 0 <= (y["date"] - x["date"]).days <= window]
        if cands:
            y = min(cands, key=lambda c: (c["date"] - x["date"]).days)
            pid = len(pairs)
            pairs.append({"entity": x["entity"], "ref": None, "book": [x], "bank": [y], "how": "amount_date", "difference": D(0)})
            x["pair"] = y["pair"] = pid

    def cleared(x, E):
        """Is this line's counterpart on the other side dated on or before E?"""
        if x["pair"] is None:
            return False
        other = pairs[x["pair"]]["bank" if x["side"] == "book" else "book"]
        return max(o["date"] for o in other) <= E

    opening = {}
    for x in K:
        opening.setdefault(x["entity"], x["balance"] - x["amount"])
    ob = dict(con.execute("SELECT entity, sum(amount_natural) FROM stg.gl WHERE account = ? AND num LIKE ? GROUP BY 1",
                          [bc["account"], bc["opening_entries"]]).fetchall())
    footing = []
    run = dict(opening)
    for x in K:
        run[x["entity"]] += x["amount"]
        if run[x["entity"]] != x["balance"]:
            footing.append(x)
            run[x["entity"]] = x["balance"]
    recs, items = [], []
    start = min(x["date"] for x in B)
    for ent in sorted({x["entity"] for x in B} | {x["entity"] for x in K}):
        bx = [x for x in B if x["entity"] == ent]
        kx = [x for x in K if x["entity"] == ent]
        for E in _month_ends(start, as_of):
            book_bal = ob.get(ent, D(0)) + sum((x["amount"] for x in bx if x["date"] <= E), D(0))
            bank_bal = opening.get(ent, D(0)) + sum((x["amount"] for x in kx if x["date"] <= E), D(0))
            in_transit = [x for x in bx if x["date"] <= E and not cleared(x, E)]
            unbooked = [x for x in kx if x["date"] <= E and not cleared(x, E)]
            diffs = [p for p in pairs if p["entity"] == ent and p["difference"] != 0
                     and max(o["date"] for o in p["book"] + p["bank"]) <= E]
            dit = sum((x["amount"] for x in in_transit if x["amount"] > 0), D(0))
            outstanding = sum((x["amount"] for x in in_transit if x["amount"] < 0), D(0))
            bank_only = sum((x["amount"] for x in unbooked), D(0))
            errors = sum((p["difference"] for p in diffs), D(0))
            unexplained = (book_bal - bank_bal) - (dit + outstanding - bank_only + errors)
            recs.append({"entity": ent, "month_end": E, "bank_balance": bank_bal, "deposits_in_transit": dit, "outstanding_payments": outstanding,
                         "bank_items_not_in_books": bank_only, "book_errors": errors, "book_balance": book_bal, "unexplained": unexplained})
            for x in in_transit:
                items.append({"entity": ent, "month_end": E, "kind": "deposit_in_transit" if x["amount"] > 0 else "outstanding_payment",
                              "date": x["date"], "ref": x["num"], "amount": x["amount"], "age_days": (E - x["date"]).days, "evidence": x["evidence"]})
            for x in unbooked:
                items.append({"entity": ent, "month_end": E, "kind": "bank_not_in_books", "date": x["date"], "ref": x["desc"],
                              "amount": x["amount"], "age_days": (E - x["date"]).days, "evidence": x["evidence"]})
            for p in diffs:
                items.append({"entity": ent, "month_end": E, "kind": "amount_differs", "date": max(o["date"] for o in p["book"]),
                              "ref": p["ref"], "amount": p["difference"], "age_days": 0,
                              "evidence": ";".join(o["evidence"] for o in p["book"] + p["bank"])})
    # exceptions: each problem once, at the first month end it becomes one
    exc, seen = [], set()
    dcd, scd = int(bc["deposit_clear_days"]), int(bc["stale_check_days"])
    for it in sorted(items, key=lambda i: i["month_end"]):
        key = (it["entity"], it["kind"], it["ref"], it["date"])
        if key in seen:
            continue
        x = None
        if it["kind"] == "bank_not_in_books":
            x = ("high", f"Bank {'debit' if it['amount'] < 0 else 'credit'} '{it['ref']}' of {abs(it['amount'])} on {it['date']} is not in the books",
                 "Accounting books it or finds out why it happened")
        elif it["kind"] == "amount_differs":
            nine = " (divisible by 9: likely a transposition)" if it["amount"] % 9 == 0 else ""
            x = ("high", f"{it['ref']}: books and bank differ by {abs(it['amount'])}{nine}", "Accounting corrects the entry")
        elif it["kind"] == "deposit_in_transit" and (as_of - it["date"]).days > dcd and it["month_end"] >= it["date"] + dt.timedelta(days=dcd):
            x = ("high", f"Deposit {it['ref']} of {it['amount']} booked {it['date']} is not on the bank after {dcd} days",
                 "Controller traces the deposit; possible loss or misappropriation")
        elif it["kind"] == "outstanding_payment" and it["age_days"] > scd:
            x = ("medium", f"Check {it['ref']} of {abs(it['amount'])} issued {it['date']} is outstanding {it['age_days']} days",
                 "Treasury contacts the payee; void and reissue or follow unclaimed-property rules")
        if x:
            seen.add(key)
            exc.append({"entity": it["entity"], "period": it["date"].replace(day=1), "amount": it["amount"], "severity": x[0],
                        "what": x[1], "route": x[2], "evidence": [it["evidence"]]})
    for r in recs:
        if r["unexplained"] != 0:
            exc.append({"entity": r["entity"], "period": r["month_end"].replace(day=1), "amount": r["unexplained"], "severity": "high",
                        "what": f"Bank rec at {r['month_end']} has {r['unexplained']} unexplained", "route": "Rec is not done", "evidence": []})
    for x in footing:
        exc.append({"entity": x["entity"], "period": x["date"].replace(day=1), "amount": None, "severity": "high",
                    "what": f"Bank statement balance does not foot at {x['evidence']}", "route": "Request a new statement export",
                    "evidence": [x["evidence"]]})
    fmt = cfg.get("bank_source", "csv")
    if fmt != "csv":
        # statement files report every account every business day, activity or not: a weekday with none is a missing file
        for ent, day in con.execute("""
                WITH acct AS (SELECT account, entity FROM raw.bank_accounts),
                     cal AS (SELECT d::DATE AS day FROM range((SELECT min(as_of_date) FROM raw.bank_statement_days WHERE format = ?),
                                                               ?::DATE + 1, INTERVAL 1 DAY) t(d) WHERE dayofweek(d) BETWEEN 1 AND 5)
                SELECT a.entity, c.day FROM acct a CROSS JOIN cal c
                WHERE NOT EXISTS (SELECT 1 FROM raw.bank_statement_days b WHERE b.format = ? AND b.account = a.account AND b.as_of_date = c.day)
                ORDER BY 1, 2""", [fmt, as_of, fmt]).fetchall():
            exc.append({"entity": ent, "period": day.replace(day=1), "amount": None, "severity": "high",
                        "what": f"No bank statement received for {day}", "route": "Treasury requests the file from the bank", "evidence": []})
        # camt.053 numbers each account's statements: a jump in the sequence is a statement never sent, even on a holiday
        for ent, prev_day, prev_seq, day, seq in con.execute("""
                WITH s AS (SELECT DISTINCT a.entity, d.as_of_date, d.seq_no FROM raw.bank_statement_days d
                           JOIN raw.bank_accounts a USING (account) WHERE d.format = ? AND d.seq_no IS NOT NULL),
                     l AS (SELECT *, lag(as_of_date) OVER w AS prev_day, lag(seq_no) OVER w AS prev_seq FROM s
                           WINDOW w AS (PARTITION BY entity ORDER BY as_of_date))
                SELECT entity, prev_day, prev_seq, as_of_date, seq_no FROM l WHERE seq_no <> prev_seq + 1 ORDER BY 1, 4""", [fmt]).fetchall():
            exc.append({"entity": ent, "period": day.replace(day=1), "amount": None, "severity": "high",
                        "what": f"Statement sequence jumps from {prev_seq} ({prev_day}) to {seq} ({day}): {seq - prev_seq - 1} statement(s) missing",
                        "route": "Treasury requests the missing statements from the bank", "evidence": []})
    matched = sum(1 for x in K if x["pair"] is not None)
    return {"recs": recs, "items": items, "exceptions": exc,
            "stats": {"bank_lines": len(K), "book_lines": len(B), "bank_matched": matched,
                      "by_reference": sum(1 for p in pairs if p["how"] == "reference"),
                      "by_amount_date": sum(1 for p in pairs if p["how"] == "amount_date")}}


def persist(con, r):
    con.execute("""CREATE OR REPLACE TABLE marts.bank_rec (entity VARCHAR, month_end DATE, bank_balance DECIMAL(18,2),
                   deposits_in_transit DECIMAL(18,2), outstanding_payments DECIMAL(18,2), bank_items_not_in_books DECIMAL(18,2),
                   book_errors DECIMAL(18,2), book_balance DECIMAL(18,2), unexplained DECIMAL(18,2))""")
    con.executemany("INSERT INTO marts.bank_rec VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [list(x.values()) for x in r["recs"]])
    con.execute("""CREATE OR REPLACE TABLE marts.bank_rec_items (entity VARCHAR, month_end DATE, kind VARCHAR, item_date DATE, ref VARCHAR,
                   amount DECIMAL(18,2), age_days INT, evidence VARCHAR)""")
    con.executemany("INSERT INTO marts.bank_rec_items VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [list(x.values()) for x in r["items"]])
