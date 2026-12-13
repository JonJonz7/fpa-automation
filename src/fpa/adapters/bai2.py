"""BAI2 (version 2) prior-day bank statement files -> flat transactions.

What the parser deals with, because real files have all of it:
  * records end with "/", except that a 16 record's last field is free text that may itself contain
    commas and slashes; a 16 with no text ends with "/" in the text position
  * 88 continuation records: for a 16 they continue the text, for anything else they continue the fields
  * amounts are whole cents with no decimal point; summary amounts may be signed (+/-)
  * funds type changes how many fields follow: Z/0/1/2 none, V value date and time, S three amounts,
    D a count then that many (days, amount) pairs
  * control totals and record counts in 49 (account), 98 (group), 99 (file); any mismatch is an error
  * one file holds many accounts; a group's as-of date is the posting date

A file with any control error is returned with errors and should not be loaded: a short file that was
loaded anyway would make the bank rec look wrong instead of making the file look wrong.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

LABEL = {"165": "ACH CREDIT", "169": "ACH CREDIT", "195": "INCOMING WIRE", "206": "BOOK TRANSFER", "301": "DEPOSIT",
         "455": "ACH DEBIT", "451": "ACH DEBIT", "475": "CHECK", "495": "OUTGOING WIRE", "506": "BOOK TRANSFER",
         "555": "RETURNED DEPOSITED ITEM", "661": "ACCOUNT ANALYSIS FEE", "698": "MISCELLANEOUS FEE"}


def _cents(s: str) -> int:
    s = s.strip()
    return int(s) if s and s not in "+-" else 0


def _records(text: str):
    """Physical lines -> logical records (continuations merged), each with its first line number and line count."""
    out = []
    for n, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip("\r")
        if not line.strip():
            continue
        code = line.split(",", 1)[0]
        if code == "88":
            if not out:
                raise ValueError(f"line {n}: continuation with nothing to continue")
            rec = out[-1]
            rest = line[3:]
            if rec["code"] == "16":
                rec["body"] += rest                     # text continues exactly
            else:
                rec["body"] = rec["body"].rstrip("/") + "," + rest
            rec["lines"] += 1
        else:
            out.append({"code": code, "body": line, "line": n, "lines": 1})
    return out


def _detail(body: str):
    f = body.split(",")
    code, amount, funds = f[1], _cents(f[2]), f[3].strip()
    i = 4
    if funds == "V":
        i += 2
    elif funds == "S":
        i += 3
    elif funds == "D":
        i += 1 + 2 * int(f[4] or 0)
    bank_ref, cust_ref = f[i], f[i + 1]
    text = ",".join(f[i + 2:])
    if text == "/":
        text = ""
    return code, amount, bank_ref.strip(), cust_ref.strip(), text.strip()


def parse(text: str):
    """Returns (header, transactions, days, errors). days = one row per account and as-of date with
    opening (010) and closing (015) ledger balances."""
    recs = _records(text)
    errors, txns, days = [], [], []
    header = {}
    file_total = file_count = group_total = group_count = acct_total = acct_count = 0
    groups = 0
    as_of = acct = None
    for r in recs:
        f = r["body"].rstrip("/").split(",")
        c = r["code"]
        file_count += r["lines"]
        group_count += r["lines"]
        acct_count += r["lines"]
        if c == "01":
            header = {"sender": f[1], "receiver": f[2], "created": dt.datetime.strptime(f[3] + f[4], "%y%m%d%H%M"), "file_id": f[5],
                      "version": f[8] if len(f) > 8 else ""}
            if header["version"] != "2":
                errors.append(f"line {r['line']}: BAI version {header['version'] or 'missing'} (expected 2)")
            file_count = 1
        elif c == "02":
            as_of = dt.datetime.strptime(f[4], "%y%m%d").date()
            group_total, group_count, groups = 0, 1, groups + 1
        elif c == "03":
            acct = f[1]
            acct_total, acct_count = 0, r["lines"]
            summ = {}
            k = 3
            while k + 1 < len(f):                     # (type code, amount, item count, funds type)
                t = f[k].strip()
                if not t:
                    k += 1
                    continue
                amt = _cents(f[k + 1])
                acct_total += amt
                summ[t] = amt
                k += 4
            days.append({"account": acct, "as_of_date": as_of, "opening": Decimal(summ.get("010", 0)) / 100,
                         "closing": Decimal(summ.get("015", 0)) / 100, "line": r["line"]})
            run = summ.get("010", 0)
        elif c == "16":
            code, amount, bank_ref, cust_ref, txt = _detail(r["body"])
            acct_total += amount
            n = int(code)
            if 100 <= n < 400:
                signed = amount
            elif 400 <= n < 700:
                signed = -amount
            else:
                errors.append(f"line {r['line']}: type code {code} is neither a credit nor a debit; not loaded")
                continue
            run += signed
            label = LABEL.get(code, f"BAI {code}")
            desc = f"CHECK {cust_ref}" if code == "475" else (f"{label} {txt}".strip() if txt else label)
            txns.append({"account": acct, "as_of_date": as_of, "type_code": code, "amount": Decimal(signed) / 100,
                         "bank_ref": bank_ref, "customer_ref": cust_ref, "text": txt, "description": desc,
                         "balance": Decimal(run) / 100, "line": r["line"]})
        elif c == "49":
            if _cents(f[1]) != acct_total or int(f[2]) != acct_count:
                errors.append(f"line {r['line']}: account {acct} trailer says {f[1]}/{f[2]} records, file has {acct_total}/{acct_count}")
            if days and days[-1]["account"] == acct and Decimal(run) / 100 != days[-1]["closing"]:
                errors.append(f"line {r['line']}: account {acct} details do not move opening to closing ledger")
            group_total += acct_total
        elif c == "98":
            if _cents(f[1]) != group_total or int(f[3]) != group_count:
                errors.append(f"line {r['line']}: group trailer says {f[1]}/{f[3]}, file has {group_total}/{group_count}")
            file_total += group_total
        elif c == "99":
            if _cents(f[1]) != file_total or int(f[2]) != groups or int(f[3]) != file_count:
                errors.append(f"line {r['line']}: file trailer says {f[1]}/{f[2]}/{f[3]}, file has {file_total}/{groups}/{file_count}")
        else:
            errors.append(f"line {r['line']}: unknown record type {c}")
    if not recs or recs[-1]["code"] != "99":
        errors.append("file has no 99 trailer: truncated")
    return header, txns, days, errors
