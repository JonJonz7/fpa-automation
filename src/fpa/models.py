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


BANK_CSV = """
WITH latest AS (SELECT source_file, max(load_id) AS load_id FROM raw.bank GROUP BY 1)
SELECT b.entity, strptime(post_date, '%m/%d/%Y')::DATE AS post_date, description,
       coalesce(nullif(credit, '')::DECIMAL(18,2), 0) - coalesce(nullif(debit, '')::DECIMAL(18,2), 0) AS amount,
       balance::DECIMAL(18,2) AS balance, bank_ref, b.source_file, b.source_line,
       b.source_file || ':' || b.source_line AS evidence_id,
       row_number() OVER (ORDER BY b.entity, b.source_line) AS seq
FROM raw.bank b JOIN latest l USING (source_file, load_id)"""

# one statement per account and day: the latest file the bank created for it wins (re-sends and corrections)
BANK_STATEMENTS = """
WITH latest AS (SELECT account, as_of_date, arg_max(load_id, (file_created, load_id)) AS load_id
                FROM raw.bank_statement_days WHERE format = '{fmt}' GROUP BY 1, 2)
SELECT a.entity, b.as_of_date AS post_date, b.description, b.amount, b.balance, b.bank_ref, b.source_file, b.source_line,
       b.source_file || ':' || b.source_line AS evidence_id,
       row_number() OVER (ORDER BY a.entity, b.as_of_date, b.source_line) AS seq
FROM raw.bank_statement_lines b JOIN latest l USING (account, as_of_date, load_id) JOIN raw.bank_accounts a USING (account)"""


def run_models(con, cfg):
    src = cfg.get("bank_source", "csv")
    params = {"bank_staging": BANK_CSV if src == "csv" else BANK_STATEMENTS.replace("{fmt}", src),"mapping_version": int(cfg["mapping_version"]), "materiality_abs": float(cfg["materiality"]["absolute"]),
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
