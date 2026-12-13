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
- **Budget.** Driver-based (visits x net revenue per visit by payer). Summit's rate is budgeted 5% higher from April.
