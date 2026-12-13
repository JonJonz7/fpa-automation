# Workflows

| ID | Workflow | Who does it today | What the system does | What stays human |
|---|---|---|---|---|
| FA-03 | GL vs. subledger tie-outs (charges, payroll, AP, intercompany, journal balance) | Staff accountant or FA, 1 to 2 days a month | Ties every clinic-month and entity-month and lists the missing days | Booking the correction |
| FA-04 | Bank reconciliation, every entity, every month end | Staff accountant, half a day per account | Matches 5,550 of 5,552 bank lines, proves each month to zero, lists deposits in transit, outstanding checks, unbooked bank items and keying errors | Booking the adjustments; chasing old checks and missing deposits |
| FA-05 | Budget vs. actual, flux, variance explanation | FA, 2 to 3 days | P&L variance with a favorable/unfavorable sign, flux against the materiality limits, an owner per line | Why it happened, beyond the drivers |
| FA-08 | Revenue by payer and leakage | Senior FA with revenue cycle | Revenue bridge (volume, mix, rate); denials, underpayments and unpaid claims by payer from the reconciliation engine; reserve gap | Changing the reserve; payer escalation |
| FA-11 | Rolling forecast, scenarios, sensitivity, accuracy | Senior FA, 2 days | Driver forecast, immutable versions, base/upside/downside, a 5x5 EBITDA table, WAPE/MAE/bias | Choosing assumptions; approval by a second person |
| TR-01 | 13-week cash | Treasury or FP&A manager | Opens on the reconciled bank balance; deposits in transit and outstanding checks settle in week 1; deposits lost in transit are left out. Collections from measured payer lags, payroll calendar, open and recurring AP | Payment timing, borrowing, distributions |
| FA-15 | Management pack and commentary | FA to manager, 1 day | Excel pack with live variance formulas, a Sources sheet and guarded commentary | The story for the board; what to do next |

Driver formulas are in `src/fpa/forecast.py`, `bridge.py` and `cash.py`. Each module's docstring states them.
