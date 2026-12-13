# Discovery report (what the source data looked like)

- **GL exports.** These are reports, not tables:
  - 3 title rows and a blank row;
  - a header row whose first column is empty;
  - account section rows ("6000 Rent") and "Total for" rows with `$`;
  - an "Accrual Basis" footer;
  - MM/DD/YYYY dates and amounts with thousands separators.
- **Classes.** Clinic tags ("Clinic 07") are present on clinic rows and blank on entity-level rows.
- **Create Date.** This column is the only evidence of a late entry. Many exports drop it, so ask for it explicitly.
- **Payroll.** The pay cycle is biweekly, so three months have three pay dates. The register holds employee names and bank last-4, which must be masked.
- **Mapping.** Version 2 was decided in February but is effective from July. The restatement must be shown, not absorbed silently.
- **Intercompany.** The management fee is booked monthly and settled the following month. February was booked $5,000 short on the Management Co side.
- **Bank.** One operating account per entity. Daily BAI2 prior-day files (all five accounts per file, opening and closing ledger per day, one day re-sent at 09:15 with a new file id); the same activity as ISO 20022 camt.053 (bank upgraded from schema .02 to .08 in January; same-day 835 EFTs batch-booked; Friday pending memo entries); a CSV export with a running balance is the fallback. EFTs carry the trace number, checks the check number, payroll and transfers their batch id. Branch deposits and bank fees carry nothing to match on but amount and date. Payroll books one line per clinic; the provider pulls one debit per entity.
- **Budget.** Driver-based (visits x net revenue per visit by payer). Summit's rate is budgeted 5% higher from April.
