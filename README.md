# FP&A automation for a multi-clinic group

**A month-end finance close that runs in under a minute: it ties the books out, reconciles the bank, explains the budget variance, forecasts cash, and writes commentary in which every number is checked and every figure traces to the ledger line it came from.** It is built on synthetic data for a fictional 20-clinic urgent-care group.

> **In plain English.** A company keeps its money records in many places: the main books, the bank, payroll, bills from suppliers, and the patient billing system. Every month someone has to check that all of these agree, find what is wrong, and explain to the bosses how the month went compared with the plan. That often takes a finance team days of work. This project does the checking and the math automatically, in under a minute. It points to every problem it finds and says who should fix it. People still decide what to do. More in [PLAIN_ENGLISH.md](PLAIN_ENGLISH.md).

### Headline results (synthetic data with planted problems)

| | |
|---|---|
| Ledger rows checked | 33,236 across 5 companies; 5,552 bank lines in 3 bank-file formats |
| Planted problems found | 12 of 12, plus the 3 AP side effects they cause; nothing flagged that was not planted |
| Bank reconciliation | 60 of 60 month ends prove to $0.00 unexplained |
| Revenue reserve check | $1.51M of denials and underpayments measured vs. a $1.66M reserve: $156K for the Controller to review |
| Forecast accuracy | December forecast off 4.5% (WAPE); March off 8.5% (the miss is explained in [GAPS.md](GAPS.md)) |
| Tests | 56 automated tests; the same inputs always give the same results |

The planted problems and the checks were written by the same person, so these results show the design works. They do not show what it would find in a real company's books.

![Revenue beat budget by $2.42M: volume +$1.40M, payer mix −$3K, price and other +$1.02M](docs/img/revenue_bridge.svg)

![13-week cash forecast: week-end cash never falls below $3.56M](docs/img/cash_13_weeks.svg)

**Every number traces to its source.** Asking why North's March rent ran $17,600 over budget:

```
$ fpa drill --line Occupancy --period 2026-03 --entity NORTH --rows 2
Occupancy 2026-03 NORTH: actual 114,800.00  budget 97,200.00  variance 17,600.00
  NORTH  6000 2026-03     102,000.00     7 rows  north_general_ledger.csv:9104-9110
  NORTH  6100 2026-03      12,800.00     6 rows  north_general_ledger.csv:9179-9184
  largest source rows:
    north_general_ledger.csv:9110  2026-03-31 ACR-2026-03-RENT  Hartwell Properties  CAM true-up accrual  18,000.00
```

The answer is an $18,000 rent accrual entered twelve days after the month closed. The system had already flagged it as a late journal (C04) and as an accrual posted to the AP control account (C08).

The companion [reconciliation engine](https://github.com/JonJonz7/recon-engine) supplies two things the books do not have: what insurers actually denied and underpaid, and how long each one takes to pay.

## Run it

```
git clone https://github.com/JonJonz7/recon-engine && git clone https://github.com/JonJonz7/fpa-automation
python3 -m venv .venv && source .venv/bin/activate      # Python 3.11 or newer
pip install duckdb pyyaml openpyxl pandas pydantic pytest
cd recon-engine && make data run && cd ../fpa-automation
make demo        # generate the books, close the month, sign-offs, drill, audit check
```

## What one run does (`make demo`, under a minute on an Intel Mac with 8 GB of RAM)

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
