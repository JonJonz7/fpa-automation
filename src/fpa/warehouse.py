"""Raw layer. Append-only: every source file is loaded once per distinct content (SHA-256), with a manifest.
Staging reads the latest load of each source file, so a corrected re-export replaces the old one
without rewriting raw evidence, and loading the same bytes twice changes nothing."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

import duckdb
import yaml

from .adapters import bai2, camt053, qbo_gl

# column contracts: a file missing any of these is a schema break (extra columns are ignored and reported)
CONTRACTS = {
    "payroll_register": ["pay_date", "entity", "clinic", "employee_id", "employee_name", "role", "gross_pay", "employer_taxes_benefits", "bank_last4"],
    "ap_bills": ["bill_no", "vendor_id", "entity", "clinic", "account", "bill_date", "due_date", "amount", "memo", "paid_date"],
    "vendors": ["vendor_id", "name", "default_account", "bank_account", "routing", "terms_days"],
    "vendor_bank_changes": ["vendor_id", "changed_at", "field", "old_last4", "new_last4", "changed_by", "callback_verified"],
    "coa_mapping": ["version", "account", "pnl_line", "effective_from", "effective_to", "decided_on"],
    "budget_fy2026": ["version", "entity", "clinic", "month", "account", "amount"],
    "budget_drivers": ["clinic", "month", "payer", "visits", "net_rev_per_visit"],
    "ehr_visits": ["clinic", "date", "visits"],
    "ehr_payer_visits": ["clinic", "month", "payer", "visits"],
    "ehr_charges_daily": ["clinic", "date", "gross_charges"],
    "accounts": ["account", "name"],
}
CSV_SOURCES = ["payroll_register", "ap_bills", "vendors", "vendor_bank_changes", "coa_mapping", "budget_fy2026",
               "budget_drivers", "ehr_visits", "ehr_payer_visits", "ehr_charges_daily", "accounts"]


class Config(dict):
    @classmethod
    def load(cls, path):
        path = Path(path)
        c = cls(yaml.safe_load(path.read_text()))
        c["_base"] = path.parent
        return c

    def path(self, key) -> Path:
        p = Path(self[key])
        return p if p.is_absolute() else (self["_base"] / p).resolve()


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def connect(cfg) -> duckdb.DuckDBPyConnection:
    wh = cfg.path("warehouse")
    wh.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(wh))
    for s in ("raw", "stg", "int", "marts", "ops"):
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {s}")
    con.execute("""CREATE TABLE IF NOT EXISTS raw.manifest (source VARCHAR, file VARCHAR, sha256 VARCHAR, rows BIGINT,
                   loaded_at_utc TIMESTAMP, load_id INTEGER)""")
    con.execute("""CREATE TABLE IF NOT EXISTS raw.gl (load_id INTEGER, entity VARCHAR, company VARCHAR, account VARCHAR,
                   account_name VARCHAR, txn_date DATE, txn_type VARCHAR, num VARCHAR, name VARCHAR, class VARCHAR, memo VARCHAR,
                   debit DECIMAL(18,2), credit DECIMAL(18,2), create_date DATE, source_file VARCHAR, source_line INTEGER)""")
    return con


def _register(con, source, f: Path, rows: int, digest: str) -> int:
    load_id = con.execute("SELECT coalesce(max(load_id), 0) + 1 FROM raw.manifest").fetchone()[0]
    con.execute("INSERT INTO raw.manifest VALUES (?, ?, ?, ?, ?, ?)",
                [source, f.name, digest, rows, dt.datetime.now(dt.timezone.utc).replace(tzinfo=None), load_id])
    return load_id


def _seen(con, source, digest) -> bool:
    return con.execute("SELECT count(*) FROM raw.manifest WHERE source = ? AND sha256 = ?", [source, digest]).fetchone()[0] > 0


def ingest(cfg, con) -> dict:
    """Load everything new. Returns counts of loaded and skipped files plus adapter warnings."""
    src = cfg.path("sources")
    report = {"loaded": [], "skipped_same_bytes": [], "warnings": [], "issues": []}
    for f in sorted((src / "gl").glob("*_general_ledger.csv")):
        digest = sha256(f)
        if _seen(con, "gl", digest):
            report["skipped_same_bytes"].append(f.name)
            continue
        entity = f.name.split("_")[0].upper()
        try:
            company, rows, errors = qbo_gl.parse(f)
        except qbo_gl.SchemaError as e:
            _schema_issue(con, report, "gl", f, str(e), "source_file = ?", [f.name])
            continue
        if cfg["entities"].get(entity) != company:
            raise ValueError(f"{f.name}: company '{company}' does not match configured entity {entity}")
        report["warnings"] += [f"{f.name} {e}" for e in errors]
        load_id = _register(con, "gl", f, len(rows), digest)
        import pandas as pd                      # bulk insert; row-by-row inserts are ~40x slower
        df = pd.DataFrame([{"load_id": load_id, "entity": entity, "company": company, **{k: r[k] for k in (
            "account", "account_name", "txn_date", "txn_type", "num", "name", "class", "memo")},
            "debit": str(r["debit"]), "credit": str(r["credit"]), "create_date": r["create_date"],
            "source_file": f.name, "source_line": r["source_line"]} for r in rows])
        con.register("gl_df", df)
        con.execute("INSERT INTO raw.gl SELECT load_id, entity, company, account, account_name, txn_date, txn_type, num, name, "
                    "class, memo, debit::DECIMAL(18,2), credit::DECIMAL(18,2), create_date, source_file, source_line FROM gl_df")
        con.unregister("gl_df")
        report["loaded"].append(f.name)
    con.execute("""CREATE TABLE IF NOT EXISTS raw.bank (load_id INTEGER, entity VARCHAR, post_date VARCHAR, description VARCHAR,
                   debit VARCHAR, credit VARCHAR, balance VARCHAR, bank_ref VARCHAR, source_file VARCHAR, source_line INTEGER)""")
    if cfg.get("bank_source", "csv") in STATEMENT_FORMATS:
        _ingest_statements(cfg, con, src, report, cfg["bank_source"])
    for f in ([] if cfg.get("bank_source", "csv") in STATEMENT_FORMATS else sorted((src / "bank").glob("*_operating.csv"))):
        digest = sha256(f)
        if _seen(con, "bank", digest):
            report["skipped_same_bytes"].append(f.name)
            continue
        entity = f.name.split("_")[0].upper()
        if entity not in cfg["entities"]:
            raise ValueError(f"{f.name}: unknown entity {entity}")
        n = con.execute(f"SELECT count(*) FROM read_csv('{f}', all_varchar=true, header=true)").fetchone()[0]
        load_id = _register(con, "bank", f, n, digest)
        con.execute(f"""INSERT INTO raw.bank SELECT {load_id}, '{entity}', "Post Date", Description, Debit, Credit, Balance, "Bank Ref",
                        '{f.name}', row_number() OVER () + 1 FROM read_csv('{f}', all_varchar=true, header=true)""")
        report["loaded"].append(f.name)
    for name in CSV_SOURCES:
        ingest_csv(con, src / f"{name}.csv", name, report)
    # the reconciliation engine's output contract (pinned major version)
    rc = cfg.path("recon_contract")
    meta = json.loads((rc / "contract.json").read_text())
    if int(meta["version"].split(".")[0]) != int(cfg["recon_contract_major"]):
        raise ValueError(f"recon contract {meta['version']} is not major version {cfg['recon_contract_major']}")
    for name in ("breaks", "payment_lag"):
        f = rc / f"{name}.csv"
        digest = sha256(f)
        if _seen(con, f"recon_{name}", digest):
            report["skipped_same_bytes"].append(f"recon {f.name}")
            continue
        load_id = _register(con, f"recon_{name}", f, 0, digest)
        con.execute(f"CREATE TABLE IF NOT EXISTS raw.recon_{name} AS SELECT {load_id} AS load_id, * FROM read_csv('{f}', all_varchar=true) LIMIT 0")
        con.execute(f"INSERT INTO raw.recon_{name} SELECT {load_id} AS load_id, * FROM read_csv('{f}', all_varchar=true)")
        report["loaded"].append(f"recon {f.name}")
    con.execute("CREATE OR REPLACE TABLE ops.load_issues (source VARCHAR, file VARCHAR, problem VARCHAR, using_load INTEGER)")
    for i in report["issues"]:
        con.execute("INSERT INTO ops.load_issues VALUES (?, ?, ?, ?)", [i["source"], i["file"], i["problem"], i["using_load"]])
    report["recon_contract_version"] = meta["version"]
    report["recon_run_id"] = meta["run_id"]
    return report


STATEMENT_FORMATS = {"bai2": ("bank_bai2", "*.txt"), "camt053": ("bank_camt053", "*.xml")}


def _ingest_statements(cfg, con, src, report, fmt):
    """Daily bank statement files (BAI2 or camt.053) into one raw layer. A file that fails its own totals is not
    loaded; the gap then shows up in the bank rec as a statement that does not foot, which is the honest result."""
    parser = {"bai2": bai2.parse, "camt053": camt053.parse}[fmt]
    folder, pattern = STATEMENT_FORMATS[fmt]
    con.execute("""CREATE TABLE IF NOT EXISTS raw.bank_statement_lines (load_id INTEGER, format VARCHAR, file_created TIMESTAMP,
                   file_id VARCHAR, account VARCHAR, as_of_date DATE, type_code VARCHAR, amount DECIMAL(18,2), bank_ref VARCHAR,
                   customer_ref VARCHAR, text VARCHAR, description VARCHAR, balance DECIMAL(18,2), source_file VARCHAR, source_line INTEGER)""")
    con.execute("""CREATE TABLE IF NOT EXISTS raw.bank_statement_days (load_id INTEGER, format VARCHAR, file_created TIMESTAMP, account VARCHAR,
                   as_of_date DATE, opening DECIMAL(18,2), closing DECIMAL(18,2), seq_no INTEGER, source_file VARCHAR, source_line INTEGER)""")
    accounts = {str(k): v for k, v in cfg["bank_accounts"].items()}
    import pandas as pd
    tx_rows, day_rows = [], []
    for f in sorted((src / folder).glob(pattern)):
        digest = sha256(f)
        if _seen(con, fmt, digest):
            report["skipped_same_bytes"].append(f.name)
            continue
        header, txns, days, errors = parser(f.read_text())
        unknown = sorted({d["account"] for d in days} - set(accounts))
        if unknown:
            errors.append(f"accounts not in config bank_accounts: {unknown}")
        if errors:
            report["warnings"] += [f"{f.name} NOT LOADED: {e}" for e in errors]
            continue
        load_id = _register(con, fmt, f, len(txns), digest)
        tx_rows += [{"load_id": load_id, "format": fmt, "file_created": header["created"], "file_id": header["file_id"],
                     **{k: t[k] for k in ("account", "as_of_date", "type_code")}, "amount": str(t["amount"]), "bank_ref": t["bank_ref"],
                     "customer_ref": t["customer_ref"], "text": t["text"], "description": t["description"], "balance": str(t["balance"]),
                     "source_file": f.name, "source_line": t["line"]} for t in txns]
        day_rows += [{"load_id": load_id, "format": fmt, "file_created": header["created"], "account": d["account"],
                      "as_of_date": d["as_of_date"], "opening": str(d["opening"]), "closing": str(d["closing"]),
                      "seq_no": d.get("seq_no"), "source_file": f.name, "source_line": d["line"]} for d in days]
        report["loaded"].append(f.name)
    if tx_rows:
        con.register("stmt_df", pd.DataFrame(tx_rows))
        con.execute("""INSERT INTO raw.bank_statement_lines SELECT load_id, format, file_created, file_id, account, as_of_date, type_code,
                       amount::DECIMAL(18,2), bank_ref, customer_ref, text, description, balance::DECIMAL(18,2), source_file, source_line
                       FROM stmt_df""")
        con.unregister("stmt_df")
    if day_rows:
        con.register("stmt_days", pd.DataFrame(day_rows))
        con.execute("""INSERT INTO raw.bank_statement_days SELECT load_id, format, file_created, account, as_of_date, opening::DECIMAL(18,2),
                       closing::DECIMAL(18,2), seq_no::INTEGER, source_file, source_line FROM stmt_days""")
        con.unregister("stmt_days")
    con.execute("CREATE OR REPLACE TABLE raw.bank_accounts AS SELECT * FROM (VALUES " +
                ", ".join(f"('{a}', '{e}')" for a, e in accounts.items()) + ") t(account, entity)")


def _schema_issue(con, report, source, f: Path, problem, where=None, args=()):
    """A schema break never loads. The last good load keeps serving (stale, and the exception says so);
    with no last good load the build stops, because a P&L silently missing a source is worse than none."""
    last = None
    if con.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'raw' AND table_name = ?", [source]).fetchone()[0]:
        last = con.execute(f"SELECT max(load_id) FROM raw.{source}" + (f" WHERE {where}" if where else ""), list(args)).fetchone()[0]
    if last is None:
        raise ValueError(f"{f.name}: schema break ({problem}) and no earlier good load to fall back on")
    report["issues"].append({"source": source, "file": f.name, "problem": problem, "using_load": last})
    report["warnings"].append(f"{f.name} NOT LOADED (schema break: {problem}); using load {last}")


def ingest_csv(con, f: Path, name: str, report: dict):
    digest = sha256(f)
    if _seen(con, name, digest):
        report["skipped_same_bytes"].append(f.name)
        return
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_csv('{f}', all_varchar=true, header=true)").fetchall()]
    missing = [c for c in CONTRACTS[name] if c not in cols]
    if missing:
        _schema_issue(con, report, name, f, f"missing columns {missing}")
        return
    extra = [c for c in cols if c not in CONTRACTS[name]]
    if extra:
        report["warnings"].append(f"{f.name}: extra columns ignored {extra}")
    sel = ", ".join(f'"{c}"' for c in CONTRACTS[name])
    n = con.execute(f"SELECT count(*) FROM read_csv('{f}', all_varchar=true, header=true)").fetchone()[0]
    load_id = _register(con, name, f, n, digest)
    con.execute(f"CREATE TABLE IF NOT EXISTS raw.{name} AS SELECT {load_id} AS load_id, {sel} FROM read_csv('{f}', all_varchar=true, header=true) LIMIT 0")
    con.execute(f"INSERT INTO raw.{name} SELECT {load_id} AS load_id, {sel} FROM read_csv('{f}', all_varchar=true, header=true)")
    report["loaded"].append(f.name)
