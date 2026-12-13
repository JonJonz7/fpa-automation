"""Synthetic finance books for the 20-clinic urgent-care group whose claims the recon engine reconciles.

Reads the recon engine's healthcare SOURCE files (EHR charge export, fee schedule, 835s), never its
outputs, and writes what a finance team would actually receive:

  sources/gl/<entity>_general_ledger.csv   QuickBooks Online "General Ledger" exports, one per legal entity,
                                           with report title rows, account section headers, and "Total for" rows
  sources/payroll_register.csv             employee-level payroll (names and bank digits are restricted fields)
  sources/ap_bills.csv, vendors.csv, vendor_bank_changes.csv
  sources/coa_mapping.csv                  effective-dated account -> P&L line mapping, two versions
  sources/budget_fy2026.csv, budget_drivers.csv
  sources/answer_key.json                  every injected problem

Fiscal year = July to June. Fictional company, people, vendors, and numbers. Fixed seed.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import random
import sys
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

C = Decimal("0.01")
ZERO = Decimal("0.00")


def q(x) -> Decimal:
    return Decimal(x).quantize(C, ROUND_HALF_UP)


ENTITIES = {"NORTH": ("UCG North LLC", range(1, 7)), "SOUTH": ("UCG South LLC", range(7, 13)),
            "EAST": ("UCG East LLC", range(13, 18)), "WEST": ("UCG West LLC", range(18, 21)),
            "MGMT": ("UCG Management Co", range(0))}
ACCOUNTS = {
    "1000": "Operating Cash", "1100": "Patient Accounts Receivable", "1150": "Allowance for Denials",
    "1590": "Accumulated Depreciation", "1900": "Due from Affiliates", "2000": "Accounts Payable",
    "2900": "Due to Affiliates", "3000": "Owner Equity",
    "4000": "Gross Patient Charges", "4100": "Contractual Adjustments", "4150": "Denial Reserve",
    "4900": "Management Fee Income",
    "5000": "Provider Salaries", "5010": "Clinical Staff Wages", "5020": "Front Desk Wages",
    "5050": "Payroll Taxes and Benefits", "5100": "Medical Supplies", "5150": "Lab and Reference Fees",
    "5500": "Corporate Salaries", "6000": "Rent", "6100": "Utilities", "6200": "IT and EHR",
    "6300": "Billing and Clearinghouse Fees", "6400": "Marketing", "6450": "Software Subscriptions",
    "6500": "Malpractice Insurance", "6600": "Depreciation", "6700": "Management Fee Expense",
    "6800": "Professional Fees", "6900": "Bank Service Charges",
}
FIRST = ["Avery", "Jordan", "Riley", "Morgan", "Casey", "Taylor", "Quinn", "Reese", "Skyler", "Rowan", "Emerson", "Hayden",
         "Parker", "Sage", "Dakota", "Finley", "Kendall", "Logan", "Marlow", "Peyton"]
LAST = ["Abara", "Baptiste", "Chen", "Delgado", "Eze", "Fontaine", "Garza", "Haddad", "Ivanova", "Jensen", "Kowalski",
        "Lindqvist", "Mensah", "Nakamura", "Okafor", "Patel", "Quintero", "Rossi", "Sato", "Turner"]
START, END = dt.date(2025, 7, 1), dt.date(2026, 6, 30)


def months():
    m = START
    while m <= END:
        yield m
        m = (m.replace(day=28) + dt.timedelta(days=4)).replace(day=1)


def month_end(m):
    return (m.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)


def entity_of(clinic: int) -> str:
    return next(e for e, (_, r) in ENTITIES.items() if clinic in r)


BANK_ACCOUNTS = {"NORTH": "4410028811", "SOUTH": "4410028829", "EAST": "4410028837", "WEST": "4410028845", "MGMT": "4410029012"}


def _bai2_detail(desc: str, amt: Decimal, ref: str, ent: str, rng):
    """CSV-style description -> (BAI type code, funds type fields, customer ref, text), the way a US bank reports it."""
    cents = str(int(abs(amt) * 100))
    if desc.startswith("ACH CREDIT HCCLAIMPMT"):
        trn = desc.split("TRN*1*")[1]
        return "165", [cents, "0"], "", f"CO ID:1{rng.randrange(10**8, 10**9)} ENTRY DESC:HCCLAIMPMT IND NAME:{ENTITIES[ent][0].upper()} TRN*1*{trn}*1{rng.randrange(10**8, 10**9)}\\"
    if desc == "DEPOSIT":
        imm = int(cents) // 2
        return "301", [cents, "S", str(imm), str(int(cents) - imm), "0"], "", f"BRANCH {rng.randrange(100, 999)}"
    if desc.startswith("CHECK "):
        return "475", [cents, "Z"], desc.split()[1], ""
    if desc.startswith("ACH DEBIT PAYROLL SVC"):
        return "455", [cents, "0"], "", f"ORIG CO NAME:PAYROLL SVC ENTRY DESC:{desc.split()[-1]} IND ID:{ent}"
    if desc.startswith("ACH DEBIT"):
        name, ref_ = desc[len("ACH DEBIT "):].rsplit(" ", 1)
        return "455", [cents, "0"], "", f"ORIG CO NAME:{name}, INC ENTRY DESC:VENDOR PMT REF:{ref_}"
    if desc.startswith("BOOK TRANSFER"):
        return ("206" if amt > 0 else "506"), [cents, "V", "", ""], "", f"{desc.split()[-1]} INTERNAL BOOK TRANSFER"
    if desc == "ACCOUNT ANALYSIS FEE":
        return "661", [cents, "0"], "", ""
    if desc == "RETURNED DEPOSITED ITEM":
        return "555", [cents, "0"], "", "RETURN REASON R01 NSF"
    raise ValueError(desc)


def write_bai2(folder: Path, bank, opening, rng) -> int:
    """Prior-day BAI2 (version 2): one file per posting date, one group, one 03 per operating account, 16 details,
    long records wrapped into 88 continuations at 80 characters, control totals and record counts in 49/98/99.
    One day is re-sent later with a new file id (banks do this)."""
    folder.mkdir(parents=True, exist_ok=True)
    by_day = defaultdict(lambda: defaultdict(list))
    for ent, rows in bank.items():
        for r in sorted((r for r in rows if r[0] <= END), key=lambda r: (r[0], r[2] < 0, r[3])):
            by_day[r[0]][ent].append(r)
    bal = dict(opening)
    days = sorted(set(by_day) | {START + dt.timedelta(days=i) for i in range((END - START).days + 1)
                                 if (START + dt.timedelta(days=i)).weekday() < 5})

    def wrap(rec: str, text_record: bool):
        if len(rec) <= 80:
            return [rec]
        if text_record:                               # only the free-text field may be split
            return [rec[:80]] + ["88," + rec[80 + k:80 + k + 77] for k in range(0, len(rec) - 80, 77)]
        fields, out, cur = rec.rstrip("/").split(","), [], ""
        for f in fields:
            piece = (cur + "," + f) if cur else f
            if len(piece) > 78 and cur:
                out.append(cur + "/")
                cur = "88," + f
            else:
                cur = piece
        return out + [cur + "/"]

    n_files = 0
    for d in days:
        created = d + dt.timedelta(days=1)
        while created.weekday() >= 5:
            created += dt.timedelta(days=1)
        group, group_total = [f"02,UCGTREAS,999999999,1,{d:%y%m%d},2400,USD,2/"], 0
        for ent in BANK_ACCOUNTS:
            rows = by_day[d].get(ent, [])
            o = bal[ent]
            cr = sum((r[2] for r in rows if r[2] > 0), ZERO)
            db = -sum((r[2] for r in rows if r[2] < 0), ZERO)
            c = o + cr - db
            bal[ent] = c
            amounts = [int(o * 100), int(c * 100), int(cr * 100), int(db * 100)]
            acct = [*wrap(f"03,{BANK_ACCOUNTS[ent]},USD,010,{amounts[0]},,,015,{amounts[1]},,,040,{amounts[0]},,,045,{amounts[1]},,,"
                          f"100,{amounts[2]},{sum(1 for r in rows if r[2] > 0)},,400,{amounts[3]},{sum(1 for r in rows if r[2] < 0)},/", False)]
            total = 2 * amounts[0] + 2 * amounts[1] + amounts[2] + amounts[3]
            for day_, desc, amt, ref in rows:
                code, funds, cust, text = _bai2_detail(desc, amt, ref, ent, rng)
                if funds[1] == "V":
                    funds[2], funds[3] = f"{d:%y%m%d}", "0800"
                acct += wrap(f"16,{code},{','.join(funds)},{ref},{cust}," + (text or "/"), True)
                total += int(funds[0])
            acct.append(f"49,{total},{len(acct) + 1}/")
            group += acct
            group_total += total
        group.append(f"98,{group_total},{len(BANK_ACCOUNTS)},{len(group) + 1}/")
        for suffix, fid, hhmm in ([("", "01", "0600")] + ([("_resend", "02", "0915")] if d == dt.date(2026, 2, 17) else [])):
            recs = [f"01,999999999,UCGTREAS,{created:%y%m%d},{hhmm},{d:%y%m%d}{fid},,,2/"] + group
            recs.append(f"99,{group_total},1,{len(recs) + 1}/")
            (folder / f"bai2_{d:%Y%m%d}{suffix}.txt").write_text("\n".join(recs) + "\n")
            n_files += 1
    return n_files


CAMT_DOMAIN = {   # BAI code -> ISO bank transaction code (domain, family, sub-family)
    "165": ("PMNT", "RCDT", "ACDT"), "301": ("PMNT", "CNTR", "CDPT"), "475": ("PMNT", "ICHQ", "CCHQ"), "455": ("PMNT", "IDDT", "PMDD"),
    "206": ("PMNT", "RCDT", "BOOK"), "506": ("PMNT", "ICDT", "BOOK"), "661": ("ACMT", "MDOP", "CHRG"), "555": ("PMNT", "RCHQ", "UPCQ")}


def write_camt053(folder: Path, bank, opening, rng) -> int:
    """ISO 20022 camt.053 end-of-day statements: one message per posting date, one Stmt per account.
    Realities included: the bank moves from schema version .02 to .08 in January (Sts becomes Sts/Cd, opening balance
    reported as PRCD instead of OPBD); several 835 EFTs on one day are batch-booked as one entry with per-transaction
    details; pending (PDNG) memo entries appear on Fridays and never book; some entries carry only the ISO domain code,
    no BAI proprietary code; returned items carry the reversal indicator; one day is re-sent with a new message id."""
    import xml.etree.ElementTree as ET
    folder.mkdir(parents=True, exist_ok=True)
    by_day = defaultdict(lambda: defaultdict(list))
    for ent, rows in bank.items():
        for r in sorted((r for r in rows if r[0] <= END), key=lambda r: (r[0], r[2] < 0, r[3])):
            by_day[r[0]][ent].append(r)
    days = sorted(set(by_day) | {START + dt.timedelta(days=i) for i in range((END - START).days + 1)
                                 if (START + dt.timedelta(days=i)).weekday() < 5})
    bal, seq, n_files = dict(opening), {e: 0 for e in BANK_ACCOUNTS}, 0

    def sub(parent, tag, text=None, **attrib):
        e = ET.SubElement(parent, tag, attrib)
        if text is not None:
            e.text = str(text)
        return e

    def amt(parent, tag, value):
        sub(parent, tag, f"{abs(value):.2f}", Ccy="USD")

    for d in days:
        v08 = d >= dt.date(2026, 1, 1)
        ns = "urn:iso:std:iso:20022:tech:xsd:camt.053.001." + ("08" if v08 else "02")
        created = d + dt.timedelta(days=1)
        while created.weekday() >= 5:
            created += dt.timedelta(days=1)
        doc = ET.Element("Document", xmlns=ns)
        root = sub(doc, "BkToCstmrStmt")
        gh = sub(root, "GrpHdr")
        msg_id = sub(gh, "MsgId", f"STMT{d:%Y%m%d}01")
        cre = sub(gh, "CreDtTm", f"{created:%Y-%m-%d}T06:00:00")
        for ent, acct in BANK_ACCOUNTS.items():
            rows = by_day[d].get(ent, [])
            seq[ent] += 1
            st = sub(root, "Stmt")
            sub(st, "Id", f"{acct}-{d:%Y%m%d}")
            sub(st, "ElctrncSeqNb", seq[ent])
            sub(st, "CreDtTm", f"{created:%Y-%m-%d}T06:00:00")
            ft = sub(st, "FrToDt")
            sub(ft, "FrDtTm", f"{d}T00:00:00")
            sub(ft, "ToDtTm", f"{d}T23:59:59")
            a = sub(st, "Acct")
            sub(sub(sub(a, "Id"), "Othr"), "Id", acct)
            sub(a, "Ccy", "USD")
            o = bal[ent]
            c = o + sum((r[2] for r in rows), ZERO)
            bal[ent] = c
            for code, value in (("PRCD" if v08 else "OPBD", o), ("CLBD", c)):
                b = sub(st, "Bal")
                sub(sub(sub(b, "Tp"), "CdOrPrtry"), "Cd", code)
                amt(b, "Amt", value)
                sub(b, "CdtDbtInd", "CRDT" if value >= 0 else "DBIT")
                sub(sub(b, "Dt"), "Dt", (d - dt.timedelta(days=1)) if code == "PRCD" else d)
            # batch-book same-day 835 EFTs into one entry
            entries, eft = [], [r for r in rows if r[1].startswith("ACH CREDIT HCCLAIMPMT")]
            others = [r for r in rows if not r[1].startswith("ACH CREDIT HCCLAIMPMT")]
            if len(eft) > 1:
                entries.append(("batch", eft))
            else:
                others = eft + others
            entries += [("single", [r]) for r in others]
            cr = [sum((r[2] for r in rs), ZERO) for _, rs in entries if sum((r[2] for r in rs), ZERO) > 0]
            dbs = [-sum((r[2] for r in rs), ZERO) for _, rs in entries if sum((r[2] for r in rs), ZERO) < 0]
            ts = sub(st, "TxsSummry")
            t = sub(ts, "TtlNtries")
            sub(t, "NbOfNtries", len(entries))
            sub(t, "Sum", f"{sum(cr, ZERO) + sum(dbs, ZERO):.2f}")
            net = sub(t, "TtlNetNtry")
            sub(net, "Amt", f"{abs(c - o):.2f}")
            sub(net, "CdtDbtInd", "CRDT" if c >= o else "DBIT")
            for tag, xs in (("TtlCdtNtries", cr), ("TtlDbtNtries", dbs)):
                x = sub(ts, tag)
                sub(x, "NbOfNtries", len(xs))
                sub(x, "Sum", f"{sum(xs, ZERO):.2f}")
            k = 0
            for kind, rs in entries:
                k += 1
                total = sum((r[2] for r in rs), ZERO)
                code, funds, cust, text = _bai2_detail(rs[0][1], rs[0][2], rs[0][3], ent, rng)
                n = sub(st, "Ntry")
                sub(n, "NtryRef", k)
                amt(n, "Amt", total)
                sub(n, "CdtDbtInd", "CRDT" if total > 0 else "DBIT")
                if code == "555":
                    sub(n, "RvslInd", "true")
                if v08:
                    sub(sub(n, "Sts"), "Cd", "BOOK")
                else:
                    sub(n, "Sts", "BOOK")
                sub(sub(n, "BookgDt"), "Dt", d)
                sub(sub(n, "ValDt"), "Dt", d)
                sub(n, "AcctSvcrRef", rs[0][3] if kind == "single" else f"B{rs[0][3]}")
                btc = sub(n, "BkTxCd")
                dm, fm, sf = CAMT_DOMAIN[code]
                dom = sub(btc, "Domn")
                sub(dom, "Cd", dm)
                f_ = sub(dom, "Fmly")
                sub(f_, "Cd", fm)
                sub(f_, "SubFmlyCd", sf)
                if not (v08 and code in ("301", "661")):      # after the upgrade the bank drops BAI codes on some entries
                    p_ = sub(btc, "Prtry")
                    sub(p_, "Cd", code)
                    sub(p_, "Issr", "BAI")
                nd = sub(n, "NtryDtls")
                if kind == "batch":
                    sub(sub(nd, "Btch"), "NbOfTxs", len(rs))
                for r in rs:
                    c2, _, cust2, text2 = _bai2_detail(r[1], r[2], r[3], ent, rng)
                    tx = sub(nd, "TxDtls")
                    refs = sub(tx, "Refs")
                    sub(refs, "AcctSvcrRef", r[3])
                    if cust2:
                        sub(refs, "ChqNb", cust2)
                    if kind == "batch":
                        amt(sub(sub(tx, "AmtDtls"), "TxAmt"), "Amt", r[2])
                    if text2:
                        sub(sub(tx, "RmtInf"), "Ustrd", text2.rstrip("\\"))
            if d.weekday() == 4:                               # Friday memo-post that never books
                n = sub(st, "Ntry")
                sub(n, "NtryRef", "P1")
                amt(n, "Amt", Decimal(rng.randrange(10000, 900000)) / 100)
                sub(n, "CdtDbtInd", "CRDT")
                if v08:
                    sub(sub(n, "Sts"), "Cd", "PDNG")
                else:
                    sub(n, "Sts", "PDNG")
                sub(sub(n, "BookgDt"), "Dt", d)
                sub(n, "AddtlNtryInf", "PENDING ACH CREDIT")
        ET.indent(doc)
        body = ET.tostring(doc, encoding="unicode")
        for suffix, mid, hhmm in ([("", "01", "06:00")] + ([("_resend", "02", "09:15")] if d == dt.date(2026, 2, 17) else [])):
            msg_id.text = f"STMT{d:%Y%m%d}{mid}"
            cre.text = f"{created:%Y-%m-%d}T{hhmm}:00"
            (folder / f"camt053_{d:%Y%m%d}{suffix}.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n'
                                                                     + ET.tostring(doc, encoding="unicode") + "\n")
            n_files += 1
    return n_files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--recon-data", required=True, help="recon-engine/data/healthcare")
    ap.add_argument("--recon-src", required=True, help="recon-engine/src (for the 835 parser only)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=21)
    a = ap.parse_args()
    sys.path.insert(0, a.recon_src)
    from recon.adapters.x12_835 import parse        # a file parser, not matching logic
    rng = random.Random(a.seed)
    src, out = Path(a.recon_data), Path(a.out)
    (out / "gl").mkdir(parents=True, exist_ok=True)

    # ---- volumes and revenue from the EHR export -----------------------------------------------
    alias = {r["raw"].strip().lower(): r["canonical"] for r in csv.DictReader(open(src / "payer_aliases.csv"))}
    from openpyxl import load_workbook
    rates = defaultdict(list)
    for row in list(load_workbook(src / "fee_schedule.xlsx", read_only=True).active.iter_rows(values_only=True))[1:]:
        p = alias[row[0].strip().lower()]
        rates[(p, str(row[1]))].append((row[3].date(), row[4].date() if row[4] else dt.date.max, Decimal(repr(row[2]))))

    def rate(p, cpt, d):
        return next((r for s, e, r in rates[(p, cpt)] if s <= d <= e), None)

    seen = set()
    charges = defaultdict(Decimal)        # (clinic, date) -> gross
    expected = defaultdict(Decimal)       # (clinic, month) -> allowed (insured) or self-pay price
    visits = defaultdict(set)             # (clinic, date) -> encounters
    payer_visits = defaultdict(int)       # (clinic, month, payer)
    claim_clinic = {}
    for r in csv.DictReader(open(src / "charges_export.csv", encoding="utf-8-sig")):
        if r["Line Ctrl #"] in seen:
            continue
        seen.add(r["Line Ctrl #"])
        d = (dt.datetime.strptime(r["Svc Date"], "%m/%d/%Y") if "/" in r["Svc Date"] else dt.datetime.fromisoformat(r["Svc Date"])).date()
        clinic = int(r["Clinic"].split()[-1])
        gross = Decimal(r["Charge"].replace("$", "").replace(",", ""))
        payer = alias.get(r["Insurance"].strip().lower(), "self" if "self" in r["Insurance"].lower() else "peachtree")
        charges[(clinic, d)] += gross
        m = d.replace(day=1)
        if payer == "self":
            expected[(clinic, m)] += q(gross * Decimal("0.35"))
        else:
            rt = rate(payer, r["CPT"], d) if r["CPT"] else None
            expected[(clinic, m)] += q(rt * Decimal(r["Units"])) if rt else q(gross * Decimal("0.42"))
        if r["Encounter ID"] not in visits[(clinic, d)]:
            visits[(clinic, d)].add(r["Encounter ID"])
            payer_visits[(clinic, m, payer)] += 1
        claim_clinic[r["Claim #"].lower().removeprefix("clm-").lstrip("0")] = clinic

    # ---- cash receipts from the 835s (by entity and pay date) --------------------------------------
    receipts = defaultdict(Decimal)       # (entity, pay_date, trace) -> amount
    seen_trn = set()
    for f in sorted((src / "era").glob("*.835")):
        t = parse(f.read_text())
        trn = t["payments"][0]["trace_number"] if t["payments"] else ""
        if trn in seen_trn:
            continue
        seen_trn.add(trn)
        for ln in t["lines"]:
            c = claim_clinic.get(ln["claim_id"].lower().removeprefix("clm-").lstrip("0"))
            if c and ln["pay_date"]:
                receipts[(entity_of(c), dt.date.fromisoformat(ln["pay_date"]), trn)] += Decimal(ln["paid"])

    # ---- the ledger -------------------------------------------------------------------------------
    gl = defaultdict(list)    # entity -> [row]
    key = {"injected": []}
    jn = defaultdict(int)

    def post(ent, date, typ, num, name, lines, memo="", created=None):
        """lines: [(account, clinic or None, debit, credit)]. Every journal balances unless injected otherwise."""
        for acct, clinic, dr, cr in lines:
            gl[ent].append({"Date": date, "Transaction Type": typ, "Num": num, "Name": name,
                            "Class": f"Clinic {clinic:02d}" if clinic else "", "Memo/Description": memo,
                            "Account": acct, "Debit": dr, "Credit": cr, "Create Date": created or date})

    clinics = range(1, 21)
    missing_batch = (7, dt.date(2026, 2, 11))
    for (clinic, d), gross in sorted(charges.items()):
        if (clinic, d) == missing_batch:
            key["injected"].append({"id": "missing_charge_batch", "control": "C02", "entity": "SOUTH", "clinic": "Clinic 07",
                                    "period": "2026-02", "amount": str(gross),
                                    "what": "Billing-system charge batch for 2026-02-11 never posted to the GL"})
            continue
        ent = entity_of(clinic)
        post(ent, d, "Journal Entry", f"CHG-{clinic:02d}-{d:%Y%m%d}", "Billing system", [("1100", clinic, gross, ZERO), ("4000", clinic, ZERO, gross)],
             "Daily charges from billing system")
    gross_m = defaultdict(Decimal)
    for (clinic, d), g in charges.items():
        gross_m[(clinic, d.replace(day=1))] += g
    net_rev = {}
    for m in months():
        me = month_end(m)
        for clinic in clinics:
            ent = entity_of(clinic)
            g = gross_m[(clinic, m)]
            if (clinic, m) == (7, dt.date(2026, 2, 1)):
                g -= charges[missing_batch]
            exp = expected[(clinic, m)]
            if (clinic, m) == (7, dt.date(2026, 2, 1)):
                exp = q(exp * (g / gross_m[(clinic, m)]))
            contractual = g - exp
            reserve = q(exp * Decimal("0.06"))
            post(ent, me, "Journal Entry", f"ADJ-{clinic:02d}-{m:%Y%m}", "", [("4100", clinic, contractual, ZERO), ("1100", clinic, ZERO, contractual)],
                 "Contractual adjustments (billing system)")
            post(ent, me, "Journal Entry", f"RSV-{clinic:02d}-{m:%Y%m}", "", [("4150", clinic, reserve, ZERO), ("1150", clinic, ZERO, reserve)],
                 "Denial reserve at 6% of expected")
            net_rev[(clinic, m)] = g - contractual - reserve
    opening = {"NORTH": "1000000", "SOUTH": "1000000", "EAST": "800000", "WEST": "500000", "MGMT": "600000"}
    for ent, amt in opening.items():
        post(ent, START, "Journal Entry", f"OB-{ent}", "", [("1000", None, Decimal(amt), ZERO), ("3000", None, ZERO, Decimal(amt))],
             "Opening balance")
    for (clinic, m), exp in sorted(expected.items()):
        pc = q(exp * Decimal("0.15"))                  # copays, deductibles, and self-pay collected at the front desk
        for day, part in ((15, q(pc / 2)), (month_end(m).day, pc - q(pc / 2))):
            post(entity_of(clinic), m.replace(day=day), "Deposit", f"PT-{clinic:02d}-{m:%Y%m}{day:02d}", "Patient payments",
                 [("1000", None, part, ZERO), ("1100", clinic, ZERO, part)], "Front-desk collections")
    for (ent, d, trn), amt in sorted(receipts.items()):
        if amt > 0:
            post(ent, d, "Deposit", trn, "Insurance payments", [("1000", None, amt, ZERO), ("1100", None, ZERO, amt)], "835 EFT")

    # payroll, employee level (the subledger), and its GL summary
    staff = []
    eid = 1000
    for clinic in list(clinics) + [0]:
        roles = ([("Provider", 2, 170000), ("Medical Assistant", 3, 40000), ("Front Desk", 2, 34000)] if clinic
                 else [("Corporate", 12, 95000)])
        for role, n, sal in roles:
            for _ in range(n):
                eid += 1
                staff.append({"employee_id": f"E{eid}", "name": f"{rng.choice(FIRST)} {rng.choice(LAST)}", "clinic": clinic,
                              "role": role, "salary": Decimal(sal) * Decimal(rng.randrange(92, 109)) / 100,
                              "bank_last4": f"{rng.randrange(0, 10000):04d}"})
    acct_of = {"Provider": "5000", "Medical Assistant": "5010", "Front Desk": "5020", "Corporate": "5500"}
    payroll = []
    pay = dt.date(2025, 7, 11)
    while pay <= END:
        by = defaultdict(Decimal)
        for s in staff:
            raise_ = Decimal("1.03") if pay >= dt.date(2026, 1, 1) else Decimal("1")
            ot = Decimal(rng.randrange(0, 12)) / 100 if s["role"] == "Medical Assistant" and pay.month in (12, 1, 2) else ZERO
            gross_pay = q(s["salary"] * raise_ / 26 * (1 + ot))
            ben = q(gross_pay * Decimal("0.20"))
            payroll.append({"pay_date": pay.isoformat(), "entity": entity_of(s["clinic"]) if s["clinic"] else "MGMT",
                            "clinic": f"Clinic {s['clinic']:02d}" if s["clinic"] else "", "employee_id": s["employee_id"],
                            "employee_name": s["name"], "role": s["role"], "gross_pay": str(gross_pay),
                            "employer_taxes_benefits": str(ben), "bank_last4": s["bank_last4"]})
            by[(s["clinic"], acct_of[s["role"]])] += gross_pay
            by[(s["clinic"], "5050")] += ben
        for clinic in list(clinics) + [0]:
            lines = [(acct, clinic or None, amt, ZERO) for (c, acct), amt in sorted(by.items()) if c == clinic]
            total = sum((x[2] for x in lines), ZERO)
            ent = entity_of(clinic) if clinic else "MGMT"
            post(ent, pay, "Payroll", f"PR-{pay:%Y%m%d}-{clinic:02d}", "Payroll provider", lines + [("1000", None, ZERO, total)], "Biweekly payroll")
        pay += dt.timedelta(days=14)

    # vendors and AP bills (subledger), bills and bill payments in the GL
    vendors = [("V100", "MedSupply Co", "5100"), ("V110", "ClearPath Labs", "5150"), ("V120", "Brightline Utilities", "6100"),
               ("V130", "Cloudchart EHR", "6200"), ("V135", "Stackwise Software", "6450"), ("V140", "Remitly Clearinghouse", "6300"),
               ("V150", "Localreach Marketing", "6400"), ("V160", "Guardian Mutual Liability", "6500"),
               ("V170", "Hartwell Properties", "6000"), ("V180", "Keane & Lowe CPAs", "6800")]
    vendor_rows = [{"vendor_id": v, "name": n, "default_account": acct, "bank_account": f"{rng.randrange(10**9, 10**10)}",
                    "routing": "000000000", "terms_days": "30"} for v, n, acct in vendors]
    bills, bno = [], 50000
    check_no = {"NORTH": 1000, "SOUTH": 3000, "EAST": 5000, "WEST": 7000, "MGMT": 9000}
    rent = {c: Decimal(rng.randrange(11, 17)) * 1000 for c in clinics}

    def bill(ent, clinic, vendor, acct, d, amt, memo):
        nonlocal bno
        bno += 1
        due = d + dt.timedelta(days=30)
        b = {"bill_no": f"B{bno}", "vendor_id": vendor, "entity": ent, "clinic": f"Clinic {clinic:02d}" if clinic else "",
             "account": acct, "bill_date": d.isoformat(), "due_date": due.isoformat(), "amount": str(amt), "memo": memo}
        bills.append(b)
        post(ent, d, "Bill", b["bill_no"], dict((v, n) for v, n, _ in vendors)[vendor], [(acct, clinic, amt, ZERO), ("2000", clinic, ZERO, amt)], memo)
        if due <= END:
            if vendor in ("V160", "V170", "V180"):        # landlords, insurer, and the CPA firm are paid by check
                check_no[ent] += 1
                typ, num = "Bill Payment (Check)", str(check_no[ent])
            else:
                typ, num = "Bill Payment", f"PAY-{b['bill_no']}"
            post(ent, due, typ, num, dict((v, n) for v, n, _ in vendors)[vendor],
                 [("2000", clinic, amt, ZERO), ("1000", None, ZERO, amt)], f"Payment {b['bill_no']}")
            b["paid_date"] = due.isoformat()
        else:
            b["paid_date"] = ""
        return b

    for m in months():
        me = month_end(m)
        for clinic in clinics:
            ent = entity_of(clinic)
            v = sum(len(visits[(clinic, m + dt.timedelta(days=i))]) for i in range((me - m).days + 1))
            unit = Decimal("6.50") if m < dt.date(2026, 1, 1) else Decimal("6.90")          # supplier price increase
            for wk in range(4):
                bill(ent, clinic, "V100", "5100", m + dt.timedelta(days=7 * wk + 2), q(unit * v / 4), "Medical supplies")
            bill(ent, clinic, "V110", "5150", me, q(Decimal("2.10") * v), "Reference lab fees")
            bill(ent, clinic, "V120", "6100", m + dt.timedelta(days=9), q(Decimal(rng.randrange(1800, 2600)) * (Decimal("1.25") if m.month in (7, 8, 1) else 1)), "Utilities")
            if m < dt.date(2026, 1, 1):
                bill(ent, clinic, "V130", "6200", m, Decimal("2400.00"), "EHR and IT services")
            else:                                     # software split out to a new account (mapping change)
                bill(ent, clinic, "V130", "6200", m, Decimal("1700.00"), "EHR and IT services")
                bill(ent, clinic, "V135", "6450", m, Decimal("750.00"), "Software subscriptions")
            bill(ent, clinic, "V140", "6300", me, q(net_rev[(clinic, m)] * Decimal("0.04")), "Billing fees 4%")
            bill(ent, clinic, "V150", "6400", m + dt.timedelta(days=4), Decimal(rng.randrange(800, 1500)), "Marketing")
            if m.month in (7, 10, 1, 4):
                bill(ent, clinic, "V160", "6500", m, Decimal("6000.00"), "Malpractice quarterly premium")
            bill(ent, clinic, "V170", "6000", m, rent[clinic], "Rent")
            post(ent, me, "Journal Entry", f"DEP-{clinic:02d}-{m:%Y%m}", "", [("6600", clinic, Decimal("2000.00"), ZERO), ("1590", clinic, ZERO, Decimal("2000.00"))], "Depreciation")
            fee = q(net_rev[(clinic, m)] * Decimal("0.06"))
            post(ent, me, "Journal Entry", f"MGF-{clinic:02d}-{m:%Y%m}", "UCG Management Co", [("6700", clinic, fee, ZERO), ("2900", clinic, ZERO, fee)], "Management fee 6%")
        # management company side of the fee, by entity, and cash settlement of last month's fee
        for ent in ("NORTH", "SOUTH", "EAST", "WEST"):
            fee = sum((q(net_rev[(c, m)] * Decimal("0.06")) for c in ENTITIES[ent][1]), ZERO)
            if m > START:
                pm = (m - dt.timedelta(days=1)).replace(day=1)
                paid = sum((q(net_rev[(c, pm)] * Decimal("0.06")) for c in ENTITIES[ent][1]), ZERO)
                d10 = m.replace(day=10)
                post(ent, d10, "Transfer", f"ICS-{ent}-{m:%Y%m}", "UCG Management Co", [("2900", None, paid, ZERO), ("1000", None, ZERO, paid)],
                     "Settle management fee")
                post("MGMT", d10, "Transfer", f"ICS-{ent}-{m:%Y%m}", ENTITIES[ent][0], [("1000", None, paid, ZERO), ("1900", None, ZERO, paid)],
                     "Management fee received")
            if (ent, m) == ("SOUTH", dt.date(2026, 2, 1)):
                key["injected"].append({"id": "intercompany_mismatch", "control": "C05", "entity": "MGMT", "period": "2026-02",
                                        "amount": "5000.00", "what": "Management Co booked South's February fee $5,000 short"})
                fee -= Decimal("5000.00")
            post("MGMT", me, "Journal Entry", f"MGF-{ent}-{m:%Y%m}", ENTITIES[ent][0], [("1900", None, fee, ZERO), ("4900", None, ZERO, fee)], "Management fee income")
        bill("MGMT", None, "V170", "6000", m, Decimal("28000.00"), "Corporate office rent")
        bill("MGMT", None, "V180", "6800", me, Decimal(rng.randrange(9000, 16000)), "Accounting and legal")
        bill("MGMT", None, "V130", "6200", m, Decimal("6500.00"), "Corporate systems")

    # injected problems in the books
    dup = next(b for b in bills if b["vendor_id"] == "V100" and b["bill_date"].startswith("2026-03") and b["clinic"] == "Clinic 03")
    post(dup["entity"], dt.date.fromisoformat(dup["bill_date"]) + dt.timedelta(days=6), "Bill", dup["bill_no"], "MedSupply Co",
         [("5100", 3, Decimal(dup["amount"]), ZERO), ("2000", 3, ZERO, Decimal(dup["amount"]))], "Medical supplies")
    bills.append({**dup, "bill_date": (dt.date.fromisoformat(dup["bill_date"]) + dt.timedelta(days=6)).isoformat(), "paid_date": ""})
    key["injected"].append({"id": "duplicate_bill", "control": "C09", "entity": dup["entity"], "period": "2026-03",
                            "bill_no": dup["bill_no"], "amount": dup["amount"], "what": "Same vendor bill entered twice"})
    post("EAST", dt.date(2025, 11, 30), "Journal Entry", "IMP-2025-11-07", "Import", [("6400", 14, Decimal("1100.00"), ZERO), ("2000", 14, ZERO, Decimal("1000.00"))],
         "Imported accrual (spreadsheet upload)")
    key["injected"].append({"id": "unbalanced_journal", "control": "C01", "entity": "EAST", "period": "2025-11",
                            "num": "IMP-2025-11-07", "amount": "100.00", "what": "Imported journal: debits exceed credits by $100"})
    post("NORTH", dt.date(2026, 3, 31), "Journal Entry", "ACR-2026-03-RENT", "Hartwell Properties",
         [("6000", 2, Decimal("18000.00"), ZERO), ("2000", 2, ZERO, Decimal("18000.00"))], "CAM true-up accrual", created=dt.date(2026, 4, 12))
    key["injected"].append({"id": "late_journal", "control": "C04", "entity": "NORTH", "period": "2026-03", "amount": "18000.00",
                            "created": "2026-04-12", "what": "March rent true-up entered April 12, after the March forecast snapshot"})
    vb_changes = [{"vendor_id": "V100", "changed_at": "2026-05-20", "field": "bank_account", "old_last4": vendor_rows[0]["bank_account"][-4:],
                   "new_last4": "7731", "changed_by": "ap.clerk2", "callback_verified": "no"}]
    key["injected"].append({"id": "vendor_bank_change", "control": "C09", "vendor_id": "V100", "period": "2026-05",
                            "what": "MedSupply Co bank account changed without callback verification; next payment must be held for Treasury review"})
    key["injected"].append({"id": "mapping_restatement", "control": "C06", "account": "6300", "effective": "2025-07-01",
                            "what": "Billing fees remapped from Admin to Revenue Cycle Cost (mapping v2, decided Feb 2026, retroactive)"})

    # ---- bank statements: one operating account per entity --------------------------------------------
    def bday(d):
        while d.weekday() >= 5:
            d += dt.timedelta(days=1)
        return d

    bank = defaultdict(list)                        # ent -> [date, description, signed amount (+ in), ref]
    ref_no = [880000]

    def bk(ent, d, desc, amt):
        ref_no[0] += 1
        bank[ent].append([d, desc, amt, f"{ref_no[0]}"])

    # monthly account analysis fee, booked by accounting from the statement on the same day
    for m in months():
        for ent in ENTITIES:
            d = month_end(m)
            while d.weekday() >= 5:
                d -= dt.timedelta(days=1)
            fee = Decimal(rng.randrange(8500, 24000)) / 100
            bk(ent, d, "ACCOUNT ANALYSIS FEE", -fee)
            if (ent, m) != ("SOUTH", dt.date(2026, 6, 1)):
                post(ent, d, "Expense", f"BF-{ent}-{m:%Y%m}", "Operating bank", [("6900", None, fee, ZERO), ("1000", None, ZERO, fee)],
                     "Account analysis fee")
            else:
                key["injected"].append({"id": "bank_fee_unbooked", "control": "C07", "entity": "SOUTH", "period": "2026-06",
                                        "amount": str(fee), "what": "June account analysis fee on the bank statement, not booked"})
    # transposition: the clerk keyed one May check to the CPA firm into the books with two digits swapped
    tx = next(r for r in gl["MGMT"] if r["Account"] == "1000" and r["Transaction Type"] == "Bill Payment (Check)"
              and r["Date"].month == 5 and r["Date"].year == 2026 and r["Name"].startswith("Keane"))
    true_amt = tx["Credit"]
    digits = list(f"{true_amt:.2f}")
    i = max(k for k in range(len(digits) - 4) if digits[k] != digits[k + 1])     # rightmost differing pair of whole-dollar digits
    digits[i], digits[i + 1] = digits[i + 1], digits[i]
    keyed = Decimal("".join(digits))
    for r in gl["MGMT"]:
        if r["Num"] == tx["Num"] and r["Transaction Type"] == tx["Transaction Type"]:
            r["Debit"], r["Credit"] = (keyed if r["Debit"] else ZERO), (keyed if r["Credit"] else ZERO)
    key["injected"].append({"id": "check_transposed", "control": "C07", "entity": "MGMT", "period": "2026-05", "num": tx["Num"],
                            "amount": str(abs(keyed - true_amt)), "what": f"Check {tx['Num']} cleared at {true_amt}, booked at {keyed}"})
    missing_dep = next(r for r in gl["WEST"] if r["Account"] == "1000" and r["Num"] == "PT-19-20260515")
    key["injected"].append({"id": "deposit_never_banked", "control": "C07", "entity": "WEST", "period": "2026-05", "num": missing_dep["Num"],
                            "amount": str(missing_dep["Debit"]), "what": "Front-desk deposit recorded in the books never reached the bank"})
    stale = next(r for r in gl["NORTH"] if r["Account"] == "1000" and r["Transaction Type"] == "Bill Payment (Check)"
                 and r["Date"] == dt.date(2026, 1, 31) and r["Name"].startswith("Guardian"))
    key["injected"].append({"id": "stale_check", "control": "C07", "entity": "NORTH", "period": "2026-01", "num": stale["Num"],
                            "amount": str(stale["Credit"]), "what": f"Premium check {stale['Num']} issued January 31 has not cleared by June 30"})
    payroll_debits = defaultdict(Decimal)
    for ent, rows in gl.items():
        for r in rows:
            if r["Account"] != "1000" or r["Num"].startswith(("OB-", "BF-")):
                continue
            amt = r["Debit"] - r["Credit"]
            if r is tx:
                amt = -true_amt
            if r["Num"].startswith("PR-"):           # the payroll provider pulls one debit per entity per pay date
                payroll_debits[(ent, r["Date"], r["Num"][:11])] += amt
            elif r["Num"].startswith("PT-"):
                if r is not missing_dep:
                    bk(ent, bday(r["Date"] + dt.timedelta(days=rng.choice([1, 1, 2, 3]))), "DEPOSIT", amt)
            elif r["Memo/Description"] == "835 EFT":
                bk(ent, bday(r["Date"] + dt.timedelta(days=rng.choice([0, 0, 0, 1]))), f"ACH CREDIT HCCLAIMPMT TRN*1*{r['Num']}", amt)
            elif r["Transaction Type"] == "Bill Payment (Check)":
                if r is not stale:
                    bk(ent, bday(r["Date"] + dt.timedelta(days=rng.randrange(3, 21))), f"CHECK {r['Num']}", amt)
            elif r["Transaction Type"] == "Bill Payment":
                bk(ent, bday(r["Date"]), f"ACH DEBIT {r['Name'].upper()} {r['Num']}", amt)
            elif r["Transaction Type"] == "Transfer":
                bk(ent, r["Date"], f"BOOK TRANSFER {r['Num']}", amt)
    for (ent, d, ref), amt in payroll_debits.items():
        bk(ent, d, f"ACH DEBIT PAYROLL SVC {ref}", amt)
    nsf_from = next(r for r in gl["EAST"] if r["Account"] == "1000" and r["Num"] == "PT-14-20260315")
    nsf = q(nsf_from["Debit"] * Decimal("0.03"))
    bk("EAST", dt.date(2026, 3, 19), "RETURNED DEPOSITED ITEM", -nsf)
    key["injected"].append({"id": "nsf_unrecorded", "control": "C07", "entity": "EAST", "period": "2026-03", "amount": str(nsf),
                            "what": "Patient check returned unpaid (NSF); the bank debited the account and the books never recorded it"})
    opening_bank = {e: Decimal(a) for e, a in opening.items()}
    (out / "bank").mkdir(parents=True, exist_ok=True)
    bank_rows = 0
    for ent, rows in bank.items():
        rows = sorted((r for r in rows if r[0] <= END), key=lambda r: (r[0], r[2] < 0, r[3]))
        bal = opening_bank[ent]
        with open(out / "bank" / f"{ent.lower()}_operating.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Post Date", "Description", "Debit", "Credit", "Balance", "Bank Ref"])
            for d, desc, amt, ref in rows:
                bal += amt
                w.writerow([d.strftime("%m/%d/%Y"), desc, f"{-amt:.2f}" if amt < 0 else "", f"{amt:.2f}" if amt > 0 else "", f"{bal:.2f}", ref])
        bank_rows += len(rows)
    bai2_files = write_bai2(out / "bank_bai2", bank, opening_bank, rng)
    camt_files = write_camt053(out / "bank_camt053", bank, opening_bank, rng)

    # ---- write the QuickBooks-style exports ----------------------------------------------------------
    for ent, rows in gl.items():
        rows.sort(key=lambda r: (r["Account"], r["Date"], r["Num"]))
        name = ENTITIES[ent][0]
        with open(out / "gl" / f"{ent.lower()}_general_ledger.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow([name]); w.writerow(["General Ledger"]); w.writerow(["July 1, 2025 - June 30, 2026"]); w.writerow([])
            cols = ["", "Date", "Transaction Type", "Num", "Name", "Class", "Memo/Description", "Debit", "Credit", "Create Date"]
            w.writerow(cols)
            for acct in sorted({r["Account"] for r in rows}):
                label = f"{acct} {ACCOUNTS[acct]}"
                w.writerow([label] + [""] * 9)
                tdr = tcr = ZERO
                for r in (x for x in rows if x["Account"] == acct):
                    w.writerow(["", r["Date"].strftime("%m/%d/%Y"), r["Transaction Type"], r["Num"], r["Name"], r["Class"],
                                r["Memo/Description"], f"{r['Debit']:,.2f}" if r["Debit"] else "", f"{r['Credit']:,.2f}" if r["Credit"] else "",
                                r["Create Date"].strftime("%m/%d/%Y")])
                    tdr += r["Debit"]; tcr += r["Credit"]
                w.writerow([f"Total for {label}", "", "", "", "", "", "", f"${tdr:,.2f}", f"${tcr:,.2f}", ""])
            w.writerow([]); w.writerow([f"Accrual Basis  {dt.date(2026, 7, 6):%A, %B %d, %Y} 09:14 AM GMT-04:00"])

    def write(name, rows):
        with open(out / name, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)

    write("payroll_register.csv", payroll)
    write("ap_bills.csv", bills)
    write("vendors.csv", vendor_rows)
    write("vendor_bank_changes.csv", vb_changes)
    write("accounts.csv", [{"account": k, "name": v} for k, v in ACCOUNTS.items()])
    visits_rows = [{"clinic": f"Clinic {c:02d}", "date": d.isoformat(), "visits": len(v)} for (c, d), v in sorted(visits.items())]
    write("ehr_visits.csv", visits_rows)
    write("ehr_payer_visits.csv", [{"clinic": f"Clinic {c:02d}", "month": m.isoformat(), "payer": p, "visits": n}
                                   for (c, m, p), n in sorted(payer_visits.items())])
    write("ehr_charges_daily.csv", [{"clinic": f"Clinic {c:02d}", "date": d.isoformat(), "gross_charges": str(g)}
                                    for (c, d), g in sorted(charges.items())])

    # effective-dated mapping: v1 (original) and v2 (Feb 2026 decision, retroactive for 6300; adds 6450)
    pnl = {"4000": "Gross Charges", "4100": "Contractual Adjustments", "4150": "Denials and Bad Debt", "4900": "Intercompany Revenue",
           "5000": "Provider Compensation", "5010": "Clinical Staff Compensation", "5020": "Support Staff Compensation",
           "5050": "Benefits and Payroll Taxes", "5500": "Corporate Compensation", "5100": "Medical Supplies",
           "5150": "Lab Costs", "6000": "Occupancy", "6100": "Occupancy", "6200": "Technology", "6300": "General and Admin",
           "6400": "Marketing", "6500": "Insurance", "6600": "Depreciation", "6700": "Intercompany Expense", "6800": "General and Admin",
           "6900": "General and Admin"}
    mapping = [{"version": "1", "account": a_, "pnl_line": l_, "effective_from": "2025-07-01", "effective_to": "", "decided_on": "2025-06-15"}
               for a_, l_ in pnl.items()]
    mapping += [{"version": "2", "account": a_, "pnl_line": ("Revenue Cycle Cost" if a_ == "6300" else l_), "effective_from": "2025-07-01",
                 "effective_to": "", "decided_on": "2026-02-20"} for a_, l_ in pnl.items()]
    mapping.append({"version": "2", "account": "6450", "pnl_line": "Technology", "effective_from": "2026-01-01", "effective_to": "",
                    "decided_on": "2026-02-20"})
    write("coa_mapping.csv", mapping)

    # ---- budget (built in spring 2025 from drivers; deliberately not clairvoyant) --------------------
    drivers = []
    budget = []
    mix = {"medicare": .22, "medicaid": .18, "peachtree": .22, "summit": .18, "coastal": .10, "unity_wc": .03, "self": .07}
    nrv = {"medicare": "128.00", "medicaid": "92.00", "peachtree": "150.00", "summit": "142.00", "coastal": "135.00",
           "unity_wc": "180.00", "self": "105.00"}      # expected net revenue per visit before denial reserve
    for m in months():
        days = sum(1 for i in range((month_end(m) - m).days + 1) if (m + dt.timedelta(days=i)).weekday() != 6)
        season = {7: .95, 8: .95, 9: 1.0, 10: 1.0, 11: 1.05, 12: 1.1, 1: 1.1, 2: 1.05, 3: 1.0, 4: 1.0, 5: .95, 6: .95}[m.month]
        for clinic in clinics:
            v = round(33 * 0.93 * days * season)
            for p, share in mix.items():
                rate_ = Decimal(nrv[p]) * (Decimal("1.05") if p == "summit" and m >= dt.date(2026, 4, 1) else 1)
                drivers.append({"clinic": f"Clinic {clinic:02d}", "month": m.isoformat(), "payer": p,
                                "visits": str(round(v * share)), "net_rev_per_visit": str(q(rate_))})
            rev = sum((Decimal(round(v * s)) * Decimal(nrv[p]) * (Decimal("1.05") if p == "summit" and m >= dt.date(2026, 4, 1) else 1)
                       for p, s in mix.items()), ZERO)
            lines = {"4000": rev * Decimal("2.55"), "4100": -(rev * Decimal("1.55")), "4150": -(rev * Decimal("0.06")),
                     "5000": Decimal(340000) / 12, "5010": Decimal(120000) / 12, "5020": Decimal(68000) / 12,
                     "5050": Decimal(528000 * 20) / 100 / 12, "5100": Decimal("6.50") * v, "5150": Decimal("2.10") * v,
                     "6000": rent[clinic], "6100": Decimal(2200), "6200": Decimal(2400), "6300": rev * Decimal("0.94") * Decimal("0.04"),
                     "6400": Decimal(1100), "6500": Decimal(2000), "6600": Decimal(2000), "6700": rev * Decimal("0.94") * Decimal("0.06")}
            for acct, amt in lines.items():
                budget.append({"version": "FY2026 Budget", "entity": entity_of(clinic), "clinic": f"Clinic {clinic:02d}",
                               "month": m.isoformat(), "account": acct, "amount": str(q(amt))})
        for acct, amt in {"5500": Decimal(12 * 95000) / 12 * Decimal("1.20"), "6000": Decimal(28000), "6800": Decimal(12000),
                          "6200": Decimal(6500)}.items():
            budget.append({"version": "FY2026 Budget", "entity": "MGMT", "clinic": "", "month": m.isoformat(), "account": acct,
                           "amount": str(q(amt))})
    write("budget_drivers.csv", drivers)
    write("budget_fy2026.csv", budget)
    also = {"unbalanced_journal": "1000.00", "late_journal": "18000.00", "check_transposed": "-36.00"}   # AP control vs subledger
    for k in key["injected"]:
        if k["id"] in also:
            k["also_detected_by"] = {"C08": also[k["id"]]}
    (out / "answer_key.json").write_text(json.dumps(key, indent=2) + "\n")
    print(f"GL rows: {sum(len(v) for v in gl.values()):,} across {len(gl)} entities; payroll rows {len(payroll):,}; "
          f"AP bills {len(bills):,}; bank rows {bank_rows:,} (+{bai2_files} BAI2 and {camt_files} camt.053 day files); budget rows {len(budget):,}; injected {len(key['injected'])} problems -> {out}")


if __name__ == "__main__":
    main()
