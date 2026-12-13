"""ISO 20022 camt.053 (Bank-to-Customer Statement) -> the same flat rows as the BAI2 adapter.

Handled, because real files do it:
  * any schema version (.02 to .13): the namespace is ignored; Sts is text (old) or Sts/Cd (new)
  * opening balance as OPBD or PRCD (previous closing), closing as CLBD; DBIT balances are negative
  * only BOOK entries are bank activity; PDNG and INFO entries are counted and skipped
  * batch-booked entries: one Ntry with several TxDtls is split into one row per transaction when every
    transaction states its own amount and they sum to the entry; otherwise it stays one row
  * bank transaction code: the BAI proprietary code when present, else the ISO domain/family/sub-family
  * RvslInd (returned or reversed items) kept in the text; the sign always follows CdtDbtInd
  * TxsSummry counts and sums, and opening + booked entries = closing, are checked per statement
  * ElctrncSeqNb is returned so gaps (a statement the bank never sent) can be found
Refused: DOCTYPE or ENTITY declarations (bank files never contain them; they are how XML attacks work),
a currency other than the expected one, and anything that does not parse.
"""
from __future__ import annotations

import datetime as dt
import re
import xml.etree.ElementTree as ET
from decimal import Decimal

from .bai2 import LABEL

ISO_LABEL = {("PMNT", "RCDT", "ACDT"): "ACH CREDIT", ("PMNT", "CNTR", "CDPT"): "DEPOSIT", ("PMNT", "ICHQ", "CCHQ"): "CHECK",
             ("PMNT", "IDDT", "PMDD"): "ACH DEBIT", ("PMNT", "RCDT", "BOOK"): "BOOK TRANSFER", ("PMNT", "ICDT", "BOOK"): "BOOK TRANSFER",
             ("ACMT", "MDOP", "CHRG"): "ACCOUNT ANALYSIS FEE", ("PMNT", "RCHQ", "UPCQ"): "RETURNED DEPOSITED ITEM"}
ISO_TO_BAI = {("PMNT", "CNTR", "CDPT"): "301", ("ACMT", "MDOP", "CHRG"): "661"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _find(e, path):
    """Namespace-agnostic find: path like 'Bal/Tp/CdOrPrtry/Cd'."""
    for part in path.split("/"):
        if e is None:
            return None
        e = next((c for c in e if _local(c.tag) == part), None)
    return e


def _all(e, tag):
    return [c for c in e if _local(c.tag) == tag]


def _text(e, path, default=""):
    x = _find(e, path)
    return x.text.strip() if x is not None and x.text else default


def _amt(e, path, ccy, errors, where):
    x = _find(e, path)
    if x is None:
        return None
    if x.get("Ccy", ccy) != ccy:
        errors.append(f"{where}: currency {x.get('Ccy')} (expected {ccy})")
    return Decimal(x.text.strip())


def _signed(e, amt_path, ccy, errors, where):
    a = _amt(e, amt_path, ccy, errors, where)
    return None if a is None else (a if _text(e, "CdtDbtInd") == "CRDT" else -a)


def parse(text: str, currency: str = "USD"):
    """Returns (header, transactions, days, errors) in the BAI2 adapter's shapes, plus seq_no on each day."""
    if re.search(r"<!(DOCTYPE|ENTITY)", text):
        return {}, [], [], ["DOCTYPE/ENTITY declaration: refused"]
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as e:
        return {}, [], [], [f"not well-formed XML: {e}"]
    # line numbers of Ntry and TxDtls elements, in document order, for evidence
    lines = {"Ntry": [], "TxDtls": []}
    for m in re.finditer(r"<(?:\w+:)?(Ntry|TxDtls)[\s>]", text):
        lines[m.group(1)].append(text.count("\n", 0, m.start()) + 1)
    ntry_lines, tx_lines = iter(lines["Ntry"]), iter(lines["TxDtls"])
    errors, txns, days = [], [], []
    stmt_root = _find(root, "BkToCstmrStmt")
    if stmt_root is None:
        return {}, [], [], ["no BkToCstmrStmt: not a camt.053 statement"]
    ns = root.tag[1:].split("}")[0] if root.tag.startswith("{") else ""
    header = {"file_id": _text(stmt_root, "GrpHdr/MsgId"), "created": dt.datetime.fromisoformat(_text(stmt_root, "GrpHdr/CreDtTm")[:19]),
              "version": ns.rsplit(".", 1)[-1] if ns else ""}
    for st in _all(stmt_root, "Stmt"):
        acct = _text(st, "Acct/Id/Othr/Id") or _text(st, "Acct/Id/IBAN")
        where = f"statement {_text(st, 'Id')}"
        bals = {}
        for b in _all(st, "Bal"):
            bals[_text(b, "Tp/CdOrPrtry/Cd")] = (_signed(b, "Amt", currency, errors, where), _text(b, "Dt/Dt"))
        opening = (bals.get("OPBD") or bals.get("PRCD") or (None,))[0]
        closing, close_dt = bals.get("CLBD", (None, ""))
        if opening is None or closing is None:
            errors.append(f"{where}: missing opening (OPBD/PRCD) or closing (CLBD) balance")
            continue
        as_of = dt.date.fromisoformat(close_dt or _text(st, "FrToDt/ToDtTm")[:10])
        run, n_book, sum_abs, skipped = opening, 0, Decimal(0), 0
        for n in _all(st, "Ntry"):
            line = next(ntry_lines, 0)
            status = _text(n, "Sts/Cd") or _text(n, "Sts")
            nd = _find(n, "NtryDtls")
            txs = _all(nd, "TxDtls") if nd is not None else []
            tx_line_nos = [next(tx_lines, line) for _ in txs]
            if status != "BOOK":
                skipped += 1
                continue
            amount = _signed(n, "Amt", currency, errors, where)
            n_book += 1
            sum_abs += abs(amount)
            dom = (_text(n, "BkTxCd/Domn/Cd"), _text(n, "BkTxCd/Domn/Fmly/Cd"), _text(n, "BkTxCd/Domn/Fmly/SubFmlyCd"))
            prtry = _text(n, "BkTxCd/Prtry/Cd") if _text(n, "BkTxCd/Prtry/Issr") in ("BAI", "") else ""
            code = prtry or ISO_TO_BAI.get(dom, "")
            label = LABEL.get(prtry) if prtry else ISO_LABEL.get(dom)
            if label is None:
                label = "BANK ENTRY " + "/".join(x for x in dom if x)
            reversal = _text(n, "RvslInd").lower() == "true"
            sign = 1 if amount > 0 else -1
            amounts = [_amt(t, "AmtDtls/TxAmt/Amt", currency, errors, where) for t in txs]
            split = len(txs) > 1 and all(a is not None for a in amounts) and sum(amounts) == abs(amount)
            parts = list(zip(txs, amounts, tx_line_nos)) if split else [(txs[0] if txs else None, abs(amount), line)]
            for t, a, ln in parts:
                chq = _text(t, "Refs/ChqNb") if t is not None else ""
                info = (_text(t, "RmtInf/Ustrd") if t is not None else "") or _text(n, "AddtlNtryInf")
                ref = (_text(t, "Refs/AcctSvcrRef") if t is not None else "") or _text(n, "AcctSvcrRef")
                desc = f"CHECK {chq}" if (label == "CHECK" and chq) else f"{label} {info}".strip()
                run += sign * a
                txns.append({"account": acct, "as_of_date": dt.date.fromisoformat(_text(n, "BookgDt/Dt") or str(as_of)), "type_code": code,
                             "amount": sign * a, "bank_ref": ref, "customer_ref": chq, "text": info + (" [REVERSAL]" if reversal else ""),
                             "description": desc, "balance": run, "line": ln})
        if run != closing:
            errors.append(f"{where}: opening {opening} + booked entries = {run}, closing balance says {closing}")
        n_stated, sum_stated = _text(st, "TxsSummry/TtlNtries/NbOfNtries"), _text(st, "TxsSummry/TtlNtries/Sum")
        if n_stated and int(n_stated) != n_book:
            errors.append(f"{where}: summary says {n_stated} entries, {n_book} booked")
        if sum_stated and Decimal(sum_stated) != sum_abs:
            errors.append(f"{where}: summary sum {sum_stated}, booked entries sum {sum_abs}")
        days.append({"account": acct, "as_of_date": as_of, "opening": opening, "closing": closing,
                     "seq_no": int(_text(st, "ElctrncSeqNb") or 0) or None, "pending_skipped": skipped, "line": 0})
    if not days and not errors:
        errors.append("no statements in file")
    return header, txns, days, errors
