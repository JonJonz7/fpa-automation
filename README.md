# FP&A automation for a multi-clinic group

A month-end FP&A cycle for a fictional urgent-care group: four clinic entities plus a management company, 20 clinics, fiscal year July to June. It loads messy source exports, ties them out, explains the budget variance, versions the forecast, projects 13 weeks of cash and writes commentary. Every number in that commentary is checked against the computed facts. A preparer, a reviewer and an approver (three different people) sign off each forecast, and a person decides every fix.

It reads the output contract of the companion [reconciliation engine](../recon-engine). That gives it two things the general ledger does not have: what payers actually denied, underpaid and left unpaid, and how many days each payer takes to pay.

## What one run does (`make demo`, about 11 seconds on an Intel Mac with 8 GB of RAM)

| Step | Input | Output |
|---|---|---|
| Load | 5 QuickBooks Online General Ledger exports (title rows, account section rows, "Total for" rows, `$1,234.56` amounts); payroll register, AP bills, vendors, billing-system charges and visits, budget, chart-of-accounts mapping; the reconciliation contract | Append-only raw tables with a SHA-256 manifest. The same file loaded twice changes nothing. |
| Model | SQL in `sql/` (staging, then intermediate, then marts) | Trial balance, P&L by entity and clinic, budget vs. actual, month-over-month flux, KPIs, payer leakage |
| Controls | 13 controls plus governance checks (see `docs/control_matrix.csv`) | An exception queue with owner, severity, evidence and route; material month-over-month swings queued for their owner; AP subledger tied to the GL; locked budgets; source column contracts |
| Bridge | Budget drivers and actual payer visits | Budget to actual net revenue: volume, payer mix, rate and other. It ties to the cent. |
| Forecast | Drivers from trailing actuals | Immutable versions, scenarios, a 5x5 sensitivity table and accuracy (WAPE, MAE, bias) |
| Cash | Reconciled bank balance, the payment-lag contract, open AP, payroll calendar | 13-week cash forecast that opens on money actually in the bank, with a bank-to-book bridge |
| Commentary | The facts above | Templated sentences. A number guard drops any sentence containing a figure that is not in the facts. |
| Bank rec | 265 daily bank statement files covering 5 accounts (5,552 lines, one day re-sent by the bank), as BAI2 or ISO 20022 camt.053; CSV exports also supported | Every entity and month end proved to zero; items needing action routed |
| Lineage | Raw and staged rows and amounts per source | Every source ties, or the difference is explained (re-sent bank days) |
| Drill | `fpa drill --line ... --period ... --entity ...` | From a P&L number to its ledger file and line numbers |
| Pack | All of the above | `out/management_pack_2026-06.xlsx`. Variances are live formulas. A Sources sheet carries file hashes. Bank fields are masked by role. |

## Results on the synthetic company (33,118 GL rows, FY2026)

- All 12 planted problems were found, with nothing raised that was not planted:
  - a missing charge batch;
  - an intercompany difference;
  - a duplicate bill;
  - an unbalanced import;
  - a journal entered after close;
  - an unverified vendor bank change;
  - a retroactive mapping change;
  - three AP control-account breaks that follow from those (an accrual and an import posted straight to AP control, the $36 keyed check), found by the AP tie-out with their causes named;
  - five bank problems: an unbooked bank fee, an unrecorded returned check, a deposit that never reached the bank, a check keyed with two digits swapped ($36, flagged as a likely transposition) and a check outstanding 120 days.
- The answer key was written by the same author as the generator, so this shows the controls work as designed. It does not show they would catch problems nobody thought to plant.
- Net revenue was $26.06M against a $23.65M budget. Volume explains $1.40M of the gap and rate and other $1.02M.
- The reconciliation engine measured $1.51M of leakage against a $1.66M flat 6% reserve. That is a reserve question for the Controller, with numbers behind it.
- Forecast accuracy:
  - The December forecast was off 4.5% (WAPE) on net revenue over six months.
  - The March forecast was off 8.5%: it carried the flu-season run-rate into spring. See [GAPS.md](GAPS.md).
- The March rent accrual was entered after close. Re-running March creates version 2; version 1 stays as it was.

## Commands

```
make data     # generate the company's books (needs the reconciliation engine's healthcare data)
make close    # full cycle and Excel pack
make test     # 56 tests (about 2.5 minutes; one test regenerates the whole dataset twice)
make demo     # clean, generate, close, lock the budget, review and approval refusals then sign-off, drill, run history, audit check
```

The design is in [docs/](docs/): WORKFLOWS (specs), EDGE_CASES_AND_CONTROLS, control_matrix.csv, workflow_inventory.csv, SECURITY, DEMO_RUNBOOK, ARCHITECTURE, DISCOVERY_REPORT, ROADMAP. Limits are in [GAPS.md](GAPS.md).

All data is synthetic. No language model is called at any point.
