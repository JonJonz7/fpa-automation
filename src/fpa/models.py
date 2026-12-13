"""Run the SQL models in order, then the named data tests. Parameters are config values, never user text."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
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
    "raw_to_staging_ties_or_is_explained": "SELECT * FROM ops.lineage WHERE NOT ties",
    "evidence_ranges_are_contiguous": "SELECT * FROM marts.evidence_index WHERE source_rows <> last_line - first_line + 1",
    "evidence_index_ties_to_pnl": "SELECT 1 HAVING (SELECT sum(amount) FROM marts.evidence_index) <> (SELECT sum(amount) FROM marts.pnl)",
    "allocation_ties_to_shared_cost": "SELECT 1 HAVING (SELECT coalesce(sum(allocated), 0) FROM int.shared_cost_allocation) + "
        "(SELECT coalesce(sum(amount), 0) FROM ops.allocation_issues) <> (SELECT coalesce(sum(p.amount), 0) FROM marts.pnl p "
        "JOIN marts.pnl_lines l USING (pnl_line) WHERE l.kind = 'expense' AND p.clinic IS NULL)",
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
        if f.name.startswith("10_"):
            apply_budget_lock(con)          # before anything reads the budget
    build_allocation(con)
    build_lineage(con, cfg)


def _budget_hash(con, table, version):
    return con.execute(f"""SELECT md5(coalesce(string_agg(concat_ws('|', entity, coalesce(clinic, ''), period, account, amount::VARCHAR), ','
                           ORDER BY entity, clinic, period, account), '')) FROM {table} WHERE version = ?""", [version]).fetchone()[0]


def apply_budget_lock(con):
    """A locked budget version never changes. If a new budget file changes a locked version, the locked rows
    are used and the change becomes an exception for the Controller (C11)."""
    con.execute("""CREATE TABLE IF NOT EXISTS ops.budget_lock (version VARCHAR, rows_hash VARCHAR, locked_by VARCHAR, locked_at_utc TIMESTAMP)""")
    con.execute("""CREATE TABLE IF NOT EXISTS ops.budget_locked_rows (version VARCHAR, entity VARCHAR, clinic VARCHAR, period DATE,
                   account VARCHAR, amount DECIMAL(18,2))""")
    con.execute("CREATE OR REPLACE TABLE ops.lock_issues (version VARCHAR, locked_hash VARCHAR, incoming_hash VARCHAR, rows_changed BIGINT)")
    for version, h in con.execute("SELECT version, rows_hash FROM ops.budget_lock").fetchall():
        cur = _budget_hash(con, "stg.budget", version)
        if cur != h:
            changed = con.execute("""SELECT count(*) FROM (SELECT entity, clinic, period, account, amount FROM stg.budget WHERE version = ?
                                     EXCEPT SELECT entity, clinic, period, account, amount FROM ops.budget_locked_rows WHERE version = ?)""",
                                  [version, version]).fetchone()[0]
            con.execute("INSERT INTO ops.lock_issues VALUES (?, ?, ?, ?)", [version, h, cur, changed])
            con.execute("DELETE FROM stg.budget WHERE version = ?", [version])
            con.execute("INSERT INTO stg.budget SELECT version, entity, clinic, period, account, amount FROM ops.budget_locked_rows WHERE version = ?",
                        [version])


def allocate(amount: Decimal, weights: dict) -> tuple[dict, str | None]:
    """Split amount by weights, to the cent, residual to the largest weight. A zero or negative total weight
    allocates nothing and returns the reason: an unallocated cost is visible, a divide-by-zero is not."""
    total = sum(weights.values())
    if total <= 0:
        return {}, f"total driver is {total}: {amount} left unallocated"
    out = {k: (amount * Decimal(w) / Decimal(total)).quantize(Decimal("0.01"), ROUND_HALF_UP) for k, w in weights.items()}
    big = max(weights, key=weights.get)
    out[big] += amount - sum(out.values())
    return out, None


def build_allocation(con):
    """Fully loaded clinic P&L: shared costs (Management Co and entity-level lines with no clinic) are allocated
    to clinics by visits each month; the intercompany fee is replaced by the actual shared cost."""
    pool = dict(con.execute("""SELECT p.period, sum(p.amount) FROM marts.pnl p JOIN marts.pnl_lines l USING (pnl_line)
                               WHERE l.kind = 'expense' AND p.clinic IS NULL GROUP BY 1""").fetchall())
    visits = {}
    for clinic, period, v in con.execute("SELECT clinic, period, visits FROM int.clinic_visits").fetchall():
        visits.setdefault(period, {})[clinic] = v
    rows, issues = [], []
    for period, amt in sorted(pool.items()):
        alloc, issue = allocate(amt, visits.get(period, {}))
        if issue:
            issues.append((period, amt, issue))
        rows += [(c, period, a) for c, a in alloc.items()]
    con.execute("CREATE OR REPLACE TABLE ops.allocation_issues (period DATE, amount DECIMAL(18,2), problem VARCHAR)")
    if issues:
        con.executemany("INSERT INTO ops.allocation_issues VALUES (?, ?, ?)", issues)
    con.execute("CREATE OR REPLACE TABLE int.shared_cost_allocation (clinic VARCHAR, period DATE, allocated DECIMAL(18,2))")
    if rows:
        con.executemany("INSERT INTO int.shared_cost_allocation VALUES (?, ?, ?)", rows)
    con.execute("""CREATE OR REPLACE TABLE marts.clinic_pnl_loaded AS
        WITH d AS (SELECT p.clinic, p.period, sum(p.amount) FILTER (WHERE l.kind = 'revenue') AS net_revenue,
                          sum(p.amount) FILTER (WHERE l.kind = 'expense') AS direct_cost
                   FROM marts.pnl p JOIN marts.pnl_lines l USING (pnl_line) WHERE p.clinic IS NOT NULL GROUP BY 1, 2)
        SELECT d.clinic, d.period, net_revenue, direct_cost, net_revenue - direct_cost AS clinic_ebitda,
               coalesce(a.allocated, 0) AS shared_cost, net_revenue - direct_cost - coalesce(a.allocated, 0) AS loaded_ebitda
        FROM d LEFT JOIN int.shared_cost_allocation a USING (clinic, period) ORDER BY 1, 2""")


def build_lineage(con, cfg):
    """Raw -> staging, per source: rows and amounts must tie, or the difference must be explained
    (superseded re-sends and replaced re-exports are the only accepted explanations)."""
    out = []

    def tie(source, raw_rows, raw_amt, stg_rows, stg_amt, superseded_rows=0, superseded_amt=Decimal(0), note=""):
        ok = raw_rows == stg_rows + superseded_rows and (raw_amt or 0) == (stg_amt or 0) + superseded_amt
        out.append((source, raw_rows, raw_amt or 0, superseded_rows, superseded_amt, stg_rows, stg_amt or 0, ok, note))

    r = con.execute("SELECT count(*), sum(debit) FROM raw.gl").fetchone()
    s = con.execute("SELECT count(*), sum(debit) FROM stg.gl").fetchone()
    sup = con.execute("""SELECT count(*), coalesce(sum(debit), 0) FROM raw.gl g
                         WHERE load_id < (SELECT max(load_id) FROM raw.gl x WHERE x.source_file = g.source_file)""").fetchone()
    tie("gl (debits)", r[0], r[1], s[0], s[1], sup[0], sup[1], "older loads of a re-exported file are superseded")
    amount_cols = {"payroll_register": "gross_pay", "ap_bills": "amount", "budget_fy2026": "amount", "ehr_charges_daily": "gross_charges",
                   "ehr_visits": "visits", "budget_drivers": "visits", "ehr_payer_visits": "visits"}
    stg_of = {"payroll_register": ("stg.payroll", "gross_pay"), "ap_bills": ("stg.ap_bills", "amount"),
              "budget_fy2026": ("stg.budget", "amount"), "ehr_charges_daily": ("stg.ehr_charges", "gross_charges"),
              "ehr_visits": ("stg.visits", "visits"), "budget_drivers": ("stg.budget_drivers", "visits"),
              "ehr_payer_visits": ("stg.payer_visits", "visits"), "coa_mapping": ("stg.mapping", None),
              "vendors": ("stg.vendors", None), "vendor_bank_changes": ("stg.vendor_bank_changes", None)}
    locked = {v for (v,) in con.execute("SELECT version FROM ops.lock_issues").fetchall()}
    for src, (tbl, col) in stg_of.items():
        rc = amount_cols.get(src)
        r = con.execute(f"SELECT count(*), {f'sum({rc}::DECIMAL(18,2))' if rc else '0'} FROM raw.{src} "
                        f"WHERE load_id = (SELECT max(load_id) FROM raw.{src})").fetchone()
        allr = con.execute(f"SELECT count(*), {f'sum({rc}::DECIMAL(18,2))' if rc else '0'} FROM raw.{src}").fetchone()
        s = con.execute(f"SELECT count(*), {f'sum({col})' if col else '0'} FROM {tbl}").fetchone()
        note = "older file versions superseded"
        if src == "budget_fy2026" and locked:
            note = "locked budget version served from the lock, not the new file (see C11)"
            r = s
        tie(src, allr[0], Decimal(allr[1] or 0), s[0], Decimal(s[1] or 0), allr[0] - r[0], Decimal(allr[1] or 0) - Decimal(r[1] or 0), note)
    if cfg.get("bank_source", "csv") != "csv":
        r = con.execute("SELECT count(*), sum(amount) FROM raw.bank_statement_lines WHERE format = ?", [cfg["bank_source"]]).fetchone()
        s = con.execute("SELECT count(*), sum(amount) FROM stg.bank").fetchone()
        tie(f"bank ({cfg['bank_source']})", r[0], r[1], s[0], s[1], r[0] - s[0], (r[1] or 0) - (s[1] or 0),
            "bank re-sent days: the file created last wins")
        # the superseded rows must be exactly the re-sent days, nothing else
        lost = con.execute("""SELECT count(*) FROM (SELECT account, as_of_date FROM raw.bank_statement_lines WHERE format = ?
                              EXCEPT SELECT a.account, b.post_date FROM stg.bank b JOIN raw.bank_accounts a USING (entity))""",
                           [cfg["bank_source"]]).fetchone()[0]
        if lost:
            out[-1] = out[-1][:7] + (False, f"{lost} account-days in raw have no staged rows")
    r = con.execute("SELECT count(*), sum(variance_amount::DECIMAL(18,2)) FROM raw.recon_breaks WHERE load_id = (SELECT max(load_id) FROM raw.recon_breaks)").fetchone()
    s = con.execute("SELECT count(*), sum(variance_amount) FROM stg.recon_breaks").fetchone()
    tie("recon breaks", r[0], r[1], s[0], s[1])
    con.execute("""CREATE OR REPLACE TABLE ops.lineage (source VARCHAR, raw_rows BIGINT, raw_amount DECIMAL(18,2), superseded_rows BIGINT,
                   superseded_amount DECIMAL(18,2), staged_rows BIGINT, staged_amount DECIMAL(18,2), ties BOOLEAN, note VARCHAR)""")
    con.executemany("INSERT INTO ops.lineage VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", out)


def run_tests(con, cfg) -> dict:
    owners = ", ".join("'" + k.replace("'", "''") + "'" for k in cfg["owners"])
    out = {}
    for name, q in TESTS.items():
        n = con.execute(f"SELECT count(*) FROM ({q.format(owners=owners)})").fetchone()[0]
        out[name] = "pass" if n == 0 else f"FAIL ({n} rows)"
    return out
