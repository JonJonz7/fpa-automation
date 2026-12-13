# Edge cases and controls

| Control | Catches | Evidence written | Never does |
|---|---|---|---|
| C01 | Journal whose debits differ from its credits (the import added $100) | Source file and line of every row | Fix the journal |
| C02 | GL gross charges differ from the billing system for a clinic-month | Billing days with no GL batch | Post the batch |
| C03 | Payroll register differs from GL payroll for an entity-month | Both totals | Adjust payroll |
| C04 | Journal created more than 8 days after the period it is dated in | Create date vs. transaction date | Reopen the period; it makes a new forecast version instead |
| C05 | Management fee receivable differs from the affiliates' payables | Both sides by month | Book the true-up |
| C06 | Mapping version change moves amounts between P&L lines | Restated amount per line | Choose the mapping (the Controller approves) |
| C07 | Bank item not in the books (fee, returned check); books and bank differ on the same check (difference divisible by 9 is flagged as a likely transposition); deposit not on the bank after 7 days; check outstanding over 90 days; any month-end difference left unexplained; a statement whose running balance does not foot | Bank and GL source lines for each item | Book the entry, void a check, or contact a payee |
| C09 | Duplicate bill; vendor bank account changed without callback | Bill dates; who changed it | Block a payment (AP and Treasury hold it) |

Other edge cases the build handles:

- **Report-format exports.** A section that does not match its "Total for" row is reported as a warning. It is not silently accepted.
- **Re-exports.** Loads are append-only, staging reads the newest load, and identical bytes are skipped.
- **Intercompany.** The management fee is eliminated in consolidated views. Monthly cash settlement is booked on both sides.
- **Months with three paydays.** Payroll is forecast per pay run, not per month.
- **Quarterly insurance premiums.** Insurance is forecast from a trailing 12-month average, not a 3-month one.
- **BAI2 files.** 88 continuations (text joined exactly, other records joined by field); free text with commas and slashes; funds types Z/0/1/2/V/S/D; implied cents; signed summaries. A file failing any 49/98/99 control total or record count, missing its 99 trailer, or using a type code outside 100-699 is not loaded and is reported. A re-sent day keeps the file the bank created last. A weekday with no statement for an account is an exception.
- **camt.053 files.** Schema .02 and .08 in the same year (Sts text vs. Sts/Cd); OPBD or PRCD opening; DBIT balances; pending (PDNG) entries skipped; batch-booked EFTs split into transactions when each states its amount; ISO domain codes used when the BAI code is missing; reversal flag kept. Refused: DOCTYPE/ENTITY declarations, other currencies, summaries or balances that do not tie. A jump in ElctrncSeqNb is a missing statement.
- **Bank rec matching.** Reference first (EFT trace, check number, payroll run, transfer id), summed on both sides so one payroll debit matches the six clinic lines it pays; then amount within 10 days for deposits with no reference. Every month end must prove: book balance minus bank balance equals the listed items exactly.
- **MAPE is not used.** It blows up when an actual is near zero.
