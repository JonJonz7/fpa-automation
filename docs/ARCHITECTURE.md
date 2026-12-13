# Architecture

```
sources (QBO GL x5, payroll, AP, vendors, EHR, budget, mapping) ─┐
recon-engine contract v1 (breaks, payment_lag) ──────────────────┤
                                                                 ▼
raw.*        append-only, one load per distinct SHA-256, raw.manifest
stg.*        typed, latest load per file, sign convention set once (4xxx credit-normal, else debit-normal)
int.*        effective-dated mapping (version chosen in config), clinic visits
marts.*      trial_balance, pnl, bva, pnl_consolidated (intercompany eliminated), kpis_monthly, flux, payer_leakage
ops.*        exceptions, forecast_versions, approvals (preparer/reviewer/approver), audit (hash chain), run_history,
             lineage, load_issues, budget_lock, allocation_issues
```

- **Stack.** DuckDB (one file), Python 3.11, openpyxl. SQL lives in plain `.sql` files run in name order. dbt is not needed at this size.
- **Money.** Decimal in Python, DECIMAL(18,2) in SQL. There is no float arithmetic on amounts.
- **Run id.** A hash of every input file's SHA-256 plus the mapping version. Same inputs give the same id.
- **Contract pin.** The load stops if the reconciliation contract's major version differs from `recon_contract_major`.
- **Versions.** A forecast version is keyed by cutoff, scenario and the hash of every actual and assumption it used. Rows in `ops.forecast_versions` are never updated except for `status`.
- **Masking.** Masking is applied before data leaves the warehouse (pack, exports), not in a viewer.
- **Audit log.** Each row's hash covers the row before it, so an edit or a deletion is detectable.
