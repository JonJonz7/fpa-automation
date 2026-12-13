"""QuickBooks Online "General Ledger" report export (CSV) -> flat journal lines.

The real export is a report, not a table: title rows, a header row whose first column is blank,
an account section header row ("6000 Rent"), the detail rows, and a "Total for 6000 Rent" row.
This adapter keeps detail rows only, carries the current account down, checks every section's
detail against its "Total for" row, and records the source line number of each row.
"""
from __future__ import annotations

import csv
import datetime as dt
from decimal import Decimal
from pathlib import Path


REQUIRED = ["Date", "Transaction Type", "Num", "Name", "Class", "Memo/Description", "Debit", "Credit", "Create Date"]


class SchemaError(ValueError):
    pass


def _money(s: str) -> Decimal:
    s = (s or "").strip().replace("$", "").replace(",", "")
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    return Decimal(s) if s else Decimal("0.00")


def parse(path: Path):
    """Returns (company_name, rows, section_errors)."""
    rows, errors = [], []
    with open(path, newline="", encoding="utf-8-sig") as f:
        data = list(csv.reader(f))
    company = data[0][0].strip() if data and data[0] else ""
    header = next((i for i, r in enumerate(data) if len(r) > 2 and r[1] == "Date"), None)
    if header is None:
        raise SchemaError("no header row with 'Date' in the second column")
    cols = data[header]
    missing = [c for c in REQUIRED if c not in cols]
    if missing:
        raise SchemaError(f"missing columns {missing}")
    account = None
    sec_dr = sec_cr = Decimal(0)
    for n, r in enumerate(data[header + 1:], start=header + 2):
        if not r or not any(x.strip() for x in r):
            continue
        first = r[0].strip()
        if first.startswith("Total for "):
            tdr, tcr = _money(r[cols.index("Debit")]), _money(r[cols.index("Credit")])
            if (tdr, tcr) != (sec_dr, sec_cr):
                errors.append(f"line {n}: {first} shows {tdr}/{tcr}, detail sums to {sec_dr}/{sec_cr}")
            account = None
            continue
        if first and not (len(r) > 1 and r[1].strip()):
            if first[:4].isdigit():
                account, sec_dr, sec_cr = first, Decimal(0), Decimal(0)
            continue                                  # footer text such as "Accrual Basis ..."
        if account is None:
            errors.append(f"line {n}: detail row outside an account section")
            continue
        rec = dict(zip(cols, r))
        dr, cr = _money(rec.get("Debit")), _money(rec.get("Credit"))
        sec_dr += dr
        sec_cr += cr
        num, name = account.split(" ", 1)
        rows.append({"account": num, "account_name": name,
                     "txn_date": dt.datetime.strptime(rec["Date"], "%m/%d/%Y").date(),
                     "txn_type": rec.get("Transaction Type", ""), "num": rec.get("Num", ""), "name": rec.get("Name", ""),
                     "class": rec.get("Class", ""), "memo": rec.get("Memo/Description", ""), "debit": dr, "credit": cr,
                     "create_date": dt.datetime.strptime(rec["Create Date"], "%m/%d/%Y").date() if rec.get("Create Date") else None,
                     "source_line": n})
    return company, rows, errors
