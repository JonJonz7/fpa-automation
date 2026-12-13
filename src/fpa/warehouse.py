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

from .adapters import qbo_gl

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
    report = {"loaded": [], "skipped_same_bytes": [], "warnings": []}
    for f in sorted((src / "gl").glob("*_general_ledger.csv")):
        digest = sha256(f)
        if _seen(con, "gl", digest):
            report["skipped_same_bytes"].append(f.name)
            continue
        entity = f.name.split("_")[0].upper()
        company, rows, errors = qbo_gl.parse(f)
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
    for f in sorted((src / "bank").glob("*_operating.csv")):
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
        f = src / f"{name}.csv"
        digest = sha256(f)
        if _seen(con, name, digest):
            report["skipped_same_bytes"].append(f.name)
            continue
        n = con.execute(f"SELECT count(*) FROM read_csv('{f}', all_varchar=true, header=true)").fetchone()[0]
        load_id = _register(con, name, f, n, digest)
        con.execute(f"CREATE TABLE IF NOT EXISTS raw.{name} AS SELECT {load_id} AS load_id, * FROM read_csv('{f}', all_varchar=true, header=true) LIMIT 0")
        con.execute(f"INSERT INTO raw.{name} SELECT {load_id} AS load_id, * FROM read_csv('{f}', all_varchar=true, header=true)")
        report["loaded"].append(f.name)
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
    report["recon_contract_version"] = meta["version"]
    report["recon_run_id"] = meta["run_id"]
    return report
