from decimal import Decimal

from fpa.adapters import qbo_gl

EXPORT = """UCG West LLC,,,,,,,,,
General Ledger,,,,,,,,,
"July 1, 2025 - June 30, 2026",,,,,,,,,
,,,,,,,,,
,Date,Transaction Type,Num,Name,Class,Memo/Description,Debit,Credit,Create Date
6000 Rent,,,,,,,,,
,07/01/2025,Bill,B1,Landlord LLC,Clinic 18,July rent,"12,000.00",,07/01/2025
,08/01/2025,Bill,B2,Landlord LLC,Clinic 18,August rent,"12,000.00",,08/03/2025
Total for 6000 Rent,,,,,,,"$24,000.00",$0.00,
6800 Professional Fees,,,,,,,,,
,07/15/2025,Bill,B3,Audit LLP,,Audit,500.00,,07/15/2025
Total for 6800 Professional Fees,,,,,,,$600.00,,
,,,,,,,,,
"Accrual Basis Monday, July 6, 2026",,,,,,,,,
"""


def test_report_rows_are_skipped_and_totals_checked(tmp_path):
    f = tmp_path / "west_general_ledger.csv"
    f.write_text(EXPORT)
    company, rows, errors = qbo_gl.parse(f)
    assert company == "UCG West LLC"
    assert [r["account"] for r in rows] == ["6000", "6000", "6800"]
    assert rows[0]["debit"] == Decimal("12000.00") and rows[1]["create_date"].isoformat() == "2025-08-03"
    assert rows[2]["class"] == "" and rows[0]["source_line"] == 7
    assert len(errors) == 1 and "6800" in errors[0]          # the 600 total does not match 500 of detail
