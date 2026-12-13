# Gaps (honest list)

1. **Synthetic answer key.** The same author wrote the planted problems and the controls. Real books will hold problems nobody planted. The first real close needs a person to review every exception and every non-exception tie-out.
2. **Spring forecast bias.** With a March cutoff the forecast over-forecast April to June by 8.5%. The trailing three months were flu season, and the budget understated how strong that season would be. A same-month-last-year ratio needs two years of history, and only one exists here.
3. **Next year's seasonality.** Months after June 2026 reuse the FY2026 budget's seasonality. The output labels this as an ASSUMPTION.
4. **Cash timing.** Payer lag buckets are assumed to pay at their midpoint. There is no debt service, no capital spending and no owner distributions.
5. **Missing controls.** No fixed-asset roll-forward. No accrual review beyond the late-journal flag and the AP tie-out. The payroll tie-out (C03) has no planted break, so it is proved only to pass, not to catch.
6. **One source system.** The adapters cover the QuickBooks Online report export only. NetSuite and Xero exports need their own adapters. The staging contract stays the same.
7. **Bank feed format.** BAI2 (version 2, prior-day), camt.053 (any schema version) and CSV exports are read; intraday files (BAI2 current-day, camt.052) are not. Bank-specific codes (BAI 900s, unmapped ISO domain codes) are refused or labeled generically rather than guessed. Deposits with no reference match on amount and date only, so two same-amount deposits a few days apart could pair wrongly. The month-end proof would still tie, but the item list could name the wrong deposit.
8. **Unmeasured time saved.** No person has timed a manual close against this one, so no time-saved figure is claimed.
9. **Learning-map sources.** The accounting, COSO and model-risk references in `CFI_LEARNING_MAP.md` are marked UNVERIFIED or QUALIFIED REVIEW NEEDED. No authoritative text was retrieved, and no compliance is claimed.
