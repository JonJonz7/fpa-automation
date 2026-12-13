"""Management pack (Excel). Values come from the warehouse; variance columns are live Excel formulas so a
reviewer can audit them. The Sources sheet names every input file, its SHA-256, and the run that built it.
Sensitive fields are masked for the requesting role before they are written."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .governance import log, masked_rows

HEAD = Font(bold=True, color="FFFFFF")
FILL = PatternFill("solid", fgColor="1F3A5F")
MONEY = '#,##0;[Red](#,##0)'


def _sheet(wb, title, header, rows, money_cols=(), widths=None):
    ws = wb.create_sheet(title)
    ws.append(header)
    for c in ws[1]:
        c.font, c.fill = HEAD, FILL
    for r in rows:
        ws.append([float(x) if isinstance(x, Decimal) else x for x in r])
    for col in money_cols:
        for cell in ws.iter_cols(min_col=col, max_col=col, min_row=2):
            for c in cell:
                c.number_format = MONEY
    for i, w in enumerate(widths or [18] * len(header), start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    return ws


def write(con, r, out: Path, role="manager", actor="manager.m"):
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = "Management pack, fiscal year to June 30, 2026"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = f"Run {r['summary']['run_id']}  |  reconciliation contract {r['summary']['load']['recon_contract_version']}  |  prepared for role: {role}"
    ws["A3"], ws["B3"] = "Commentary (every number checked against computed facts)", "Evidence"
    ws["A3"].font = ws["B3"].font = Font(bold=True)
    row = 4
    for t, ev in zip(r["commentary"]["text"], r["commentary"]["evidence"]):
        ws.cell(row=row, column=1, value=t).alignment = Alignment(wrap_text=True)
        ws.cell(row=row, column=2, value=ev).alignment = Alignment(wrap_text=True)
        row += 1
    ws.column_dimensions["A"].width = 110
    ws.column_dimensions["B"].width = 60

    lines = con.execute("""SELECT pnl_line, sum(actual), sum(budget) FROM marts.pnl_consolidated
                           GROUP BY pnl_line, sort ORDER BY sort""").fetchall()
    ws = _sheet(wb, "P&L vs Budget", ["Line", "Actual", "Budget", "Variance", "Variance %", "Drill"], [], (2, 3, 4), [32, 16, 16, 16, 12, 60])
    for i, (l, a, b) in enumerate(lines, start=2):
        ws.append([l, float(a), float(b), f"=B{i}-C{i}", f'=IF(C{i}=0,"",D{i}/ABS(C{i}))',
                   f"Evidence Index, filter pnl_line = {l}; or: fpa drill --line '{l}'"])
        for c in "BCD":
            ws[f"{c}{i}"].number_format = MONEY
        ws[f"E{i}"].number_format = "0.0%"

    b = r["bridge"]
    _sheet(wb, "Revenue Bridge", ["Step", "Amount"], [["Budget net revenue", b["budget"]], ["Volume", b["volume"]], ["Payer mix", b["mix"]],
           ["Rate and other", b["rate_and_other"]], ["Actual net revenue", b["actual"]], [],
           ["Reserve booked (6% of expected)", b["reserve_booked"]], ["Leakage measured by reconciliation", b["leakage_measured"]],
           ["Reserve gap (measured - booked)", b["reserve_gap"]]], (2,), [40, 18])
    _sheet(wb, "Payer Leakage", ["Payer", "Denied", "Underpaid", "Unpaid"],
           [[p["payer"], p["denials"], p["underpaid"], p["unpaid"]] for p in b["leakage_by_payer"]], (2, 3, 4), [28, 16, 16, 16])

    fl = []
    for name, f in list(r["versions"].items()) + [(f"Forward {k}", v) for k, v in r["forward"].items()]:
        for l in f["lines"]:
            fl.append([f["version_id"], name, l["period"], l["visits"], Decimal(l["Net Revenue"]), Decimal(l["Opex"]), Decimal(l["EBITDA"])])
    _sheet(wb, "Forecast Versions", ["Version", "Purpose", "Month", "Visits", "Net revenue", "Opex", "EBITDA"], fl, (5, 6, 7),
           [26, 26, 12, 10, 16, 16, 16])
    acc = [[n, m, a["months"], a["wape"], a["mae"], a["bias"]] for n, x in r["accuracy"].items() for m, a in x.items()]
    ws = _sheet(wb, "Forecast Accuracy", ["Version", "Metric", "Months", "WAPE", "MAE", "Bias"], acc, (5,), [26, 14, 10, 10, 14, 10])
    for c in ("D", "F"):
        for cell in ws[c][1:]:
            cell.number_format = "0.0%"
    s = r["sensitivity"]
    ws = _sheet(wb, "Sensitivity", ["Visits \\ Net revenue per visit"] + [f"x{x}" for x in s["rates"]],
                [[f"x{v}"] + [s["ebitda"][(v, rt)] for rt in s["rates"]] for v in s["visits"]], range(2, 7), [30] + [16] * 5)
    ws.cell(row=len(s["visits"]) + 3, column=1, value="Next-quarter EBITDA by visit factor (rows) and rate factor (columns)")

    c = r["cash"]
    cats = ["opening", "deposits_in_transit", "outstanding_checks", "collections_existing_ar", "collections_new_services", "payroll", "accounts_payable_open",
            "accounts_payable_recurring", "closing"]
    _sheet(wb, "13-Week Cash", ["Week starting"] + [x.replace("_", " ").capitalize() for x in cats],
           [[w["week_start"]] + [w[k] for k in cats] for w in c["weeks"]], range(2, 11), [14] + [18] * 9)
    ws = wb["13-Week Cash"]
    ws.cell(row=17, column=1, value="Assumptions: " + "; ".join(c["assumptions"]))
    ws.cell(row=19, column=1, value="Opening cash: bank to book").font = Font(bold=True)
    for i, (k, v) in enumerate(c["opening_bridge"].items(), start=20):
        ws.cell(row=i, column=1, value=k.replace("_", " ").capitalize())
        ws.cell(row=i, column=2, value=float(v)).number_format = MONEY

    me = con.execute("SELECT max(month_end) FROM marts.bank_rec").fetchone()[0]
    rec = con.execute("""SELECT entity, bank_balance, deposits_in_transit, outstanding_payments, bank_items_not_in_books, book_errors,
                         book_balance FROM marts.bank_rec WHERE month_end = ? ORDER BY entity""", [me]).fetchall()
    ws = _sheet(wb, "Bank Rec", ["Entity", "Bank balance", "+ Deposits in transit", "+ Outstanding payments", "- Bank items not in books",
                                 "+ Book errors", "Book balance", "Unexplained"], [], range(2, 9), [10, 16, 20, 22, 24, 14, 16, 14])
    for i, row in enumerate(rec, start=2):
        ws.append([row[0]] + [float(x) for x in row[1:]] + [f"=G{i}-(B{i}+C{i}+D{i}-E{i}+F{i})"])
        for c in "BCDEFGH":
            ws[f"{c}{i}"].number_format = MONEY
    ws.cell(row=len(rec) + 3, column=1, value=f"Month end {me}. Unexplained must be zero; items are in marts.bank_rec_items with source lines.")
    ex = con.execute("SELECT control_id, severity, owner, entity, period, amount, what, route, status FROM ops.exceptions ORDER BY 1, 5").fetchall()
    _sheet(wb, "Exceptions", ["Control", "Severity", "Owner", "Entity", "Period", "Amount", "What", "Route", "Status"],
           [list(x) for x in ex], (6,), [9, 9, 22, 9, 12, 14, 80, 40, 9])

    vend = masked_rows([dict(zip(("vendor_id", "name", "bank_account", "routing"), v))
                        for v in con.execute("SELECT vendor_id, name, bank_account, routing FROM stg.vendors ORDER BY 1").fetchall()], role)
    _sheet(wb, "Vendors", ["Vendor", "Name", "Bank account", "Routing"], [list(v.values()) for v in vend], (), [10, 28, 16, 14])

    ev = con.execute("""SELECT pnl_line, entity, account, strftime(period, '%Y-%m'), amount, source_rows, evidence FROM marts.evidence_index
                        ORDER BY pnl_line, entity, account, period""").fetchall()
    _sheet(wb, "Evidence Index", ["P&L line", "Entity", "Account", "Month", "Amount", "Source rows", "Evidence (file:lines)"],
           [list(x) for x in ev], (5,), [28, 8, 9, 9, 16, 11, 44])
    cl = con.execute("""SELECT clinic, sum(net_revenue), sum(direct_cost), sum(clinic_ebitda), sum(shared_cost), sum(loaded_ebitda)
                        FROM marts.clinic_pnl_loaded GROUP BY 1 ORDER BY 1""").fetchall()
    _sheet(wb, "Clinic P&L Loaded", ["Clinic", "Net revenue", "Direct cost", "Clinic EBITDA", "Shared cost (by visits)", "Loaded EBITDA"],
           [list(x) for x in cl], range(2, 7), [12, 16, 16, 16, 22, 16])
    ln = con.execute("SELECT * FROM ops.lineage").fetchall()
    _sheet(wb, "Lineage", ["Source", "Raw rows", "Raw amount", "Superseded rows", "Superseded amount", "Staged rows", "Staged amount",
                           "Ties", "Note"], [list(x) for x in ln], (3, 5, 7), [22, 10, 16, 14, 16, 11, 16, 7, 50])
    ap = con.execute("SELECT * FROM ops.approvals ORDER BY prepared_at_utc").fetchall()
    _sheet(wb, "Approvals", ["Object", "Preparer", "Prepared (UTC)", "Reviewer", "Reviewed (UTC)", "Approver", "Approved (UTC)", "Note"],
           [list(x) for x in ap], (), [28, 14, 20, 14, 20, 14, 20, 30])
    rh = con.execute("""SELECT run_id, started_utc, seconds, bank_source, files_loaded, files_skipped, load_warnings, gl_rows, bank_lines,
                        control_exceptions, review_items, tests_passed || '/' || tests_total FROM ops.run_history ORDER BY started_utc""").fetchall()
    _sheet(wb, "Run History", ["Run", "Started (UTC)", "Seconds", "Bank source", "Files loaded", "Files skipped", "Load warnings", "GL rows",
                               "Bank lines", "Control exceptions", "Review items", "Tests passed"], [list(x) for x in rh], (), [14, 20] + [12] * 10)
    src = con.execute("SELECT source, file, sha256, rows, loaded_at_utc, load_id FROM raw.manifest ORDER BY load_id").fetchall()
    ws = _sheet(wb, "Sources", ["Source", "File", "SHA-256", "Rows", "Loaded (UTC)", "Load id"], [list(x) for x in src], (),
                [18, 36, 66, 10, 20, 8])
    ws.append([])
    ws.append(["Run id", r["summary"]["run_id"]])
    ws.append(["Reconciliation run", r["summary"]["load"]["recon_run_id"]])
    ws.append(["Data tests", ", ".join(f"{k}: {v}" for k, v in r["summary"]["tests"].items())])
    ws.append(["Dropped commentary (failed number guard)", str(len(r["commentary"]["dropped"]))])
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    log(con, actor, role, "export_pack", out.name, {"run_id": r["summary"]["run_id"]})
    return out
