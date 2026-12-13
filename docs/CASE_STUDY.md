# Case study: automating a clinic group's month-end close

**Toni Adenupe · independent project on synthetic data · [fpa-automation](https://github.com/JonJonz7/fpa-automation) + [recon-engine](https://github.com/JonJonz7/recon-engine)**

## The problem
A 20-clinic urgent-care group closes its books every month across five companies. The finance team checks that the ledger agrees with billing, payroll, vendor bills, intercompany fees and the bank. They explain the budget variance, update the forecast and write the management pack. The checking takes days and is the part where errors hide. Healthcare adds a problem the ledger can't see: what insurers actually denied and underpaid.

## What I built
- **Reconciliation engine:** one engine, configured per industry. It lines up 326K expected charge lines against 310K insurer remittance lines, labels every difference, and watches each payer's payment ratio week by week.
- **FP&A system:**
  - It loads real file layouts: QuickBooks GL report exports, payroll, AP, billing, and BAI2, camt.053 and CSV bank statements.
  - It runs 13 controls and a bank reconciliation, then builds the budget-vs-actual bridge, a versioned driver forecast and a 13-week cash forecast.
  - It writes an Excel pack whose commentary is number-checked, with every figure traceable to a ledger line.

## What it found (planted problems; I wrote the answer key)

| Finding | Amount | How it was caught |
|---|---|---|
| Billing batch never posted to the ledger | $11,634 | GL vs. billing system by clinic-day |
| Rent accrual entered 12 days after close, to the AP control account | $18,000 | Late-journal and AP tie-out controls; drill to `north_general_ledger.csv:9110` |
| Check keyed with two digits swapped | $36 | Bank rec; flagged "divisible by 9: likely a transposition" |
| Deposit recorded but never banked | $8,246 | Bank rec; excluded from the cash forecast |
| Vendor bank account changed without callback | — | Routed to Treasury, never auto-blocked |
| Denial reserve vs. measured denials and underpayments | $156K over-reserved | Recon engine output vs. the GL reserve |

All 12 planted problems were found with no false alarms. 60 of 60 bank-rec month ends prove to $0 unexplained. 56 automated tests pass.

## Design choices that matter in finance
- **Detect and route, never fix.** Every exception carries an owner, evidence and a route. Nothing moves money or edits the books.
- **Reproducible.** Inputs are fingerprinted, forecasts are insert-only versions, and the same inputs give identical results.
- **Separation of duties.** Preparer, reviewer and approver are three different people. Payroll and bank fields are masked by role. The audit log is tamper-evident.
- **Honest limits.** The data is synthetic. The March forecast missed by 8.5% because it carried the flu season into spring. No time-saved figure is claimed until a person times the manual close.

## Next
A local pilot at two clinics (with signed agreements) to measure real findings and real time saved.
