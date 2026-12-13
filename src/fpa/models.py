"""Run the SQL models in order, then the named data tests. Parameters are config values, never user text."""
from __future__ import annotations

from pathlib import Path

SQL = Path(__file__).resolve().parents[2] / "sql"

# named tests: each query must return zero rows
TESTS = {
    "gl_rows_have_dates_and_accounts": "SELECT * FROM stg.gl WHERE txn_date IS NULL OR account IS NULL",
    "every_pnl_row_is_mapped": "SELECT DISTINCT account FROM int.gl_pnl WHERE pnl_line IS NULL",
    "budget_rows_are_mapped": "SELECT DISTINCT account FROM int.budget_pnl WHERE pnl_line IS NULL",
    "trial_balance_balances_per_entity_except_known_exceptions":
        "SELECT entity FROM marts.trial_balance GROUP BY entity HAVING abs(sum(net_debit)) > 0 "
        "AND entity NOT IN (SELECT DISTINCT entity FROM ops.exceptions WHERE control_id = 'C01')",
    "bva_has_no_duplicate_keys":
        "SELECT entity, clinic, period, pnl_line, count(*) FROM marts.bva GROUP BY ALL HAVING count(*) > 1",
    "every_metric_line_has_an_owner": "SELECT pnl_line FROM marts.pnl_lines WHERE pnl_line NOT IN ({owners})",
}


def run_models(con, cfg):
    params = {"mapping_version": int(cfg["mapping_version"]), "materiality_abs": float(cfg["materiality"]["absolute"]),
              "materiality_pct": float(cfg["materiality"]["percent"])}
    for f in sorted(SQL.glob("*.sql")):
        con.execute(f.read_text().format(**params))


def run_tests(con, cfg) -> dict:
    owners = ", ".join("'" + k.replace("'", "''") + "'" for k in cfg["owners"])
    out = {}
    for name, q in TESTS.items():
        n = con.execute(f"SELECT count(*) FROM ({q.format(owners=owners)})").fetchone()[0]
        out[name] = "pass" if n == 0 else f"FAIL ({n} rows)"
    return out
