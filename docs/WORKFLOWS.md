# Workflow specs

The six planned workflows plus the bank reconciliation. Each follows the plan's ten-part template. Measured runtimes are for the whole cycle (`make close`, about 7 to 13 seconds on an Intel Mac with 8 GB of RAM). Manual baselines were not timed by a person and are marked as such.

## FA-03 GL to subledger reconciliation
1. **Owner:** Controller (FP&A runs and routes). **Decision:** is the ledger complete enough to report?
2. **Cadence:** every build; monthly close.
3. **Inputs and grain:** GL lines (entity, account, date, num); billing-system charges (clinic, day); payroll register (employee, pay date); AP bills (bill). **Keys:** clinic + month; entity + month; bill number.
4. **Steps:**
   - Land each file with its SHA-256.
   - Stage under the column contract (S01).
   - Sum both sides per key.
   - Compare.
   - Name the cause: the missing billing days, the journals posted straight to AP control, the payments that differ from the bill.
   - Write the exceptions.
5. **Formulas:**
   - C02: GL 4000 (credit − debit) vs. the sum of EHR gross charges.
   - C03: register gross + employer cost vs. GL 5000–5500.
   - C08: open bills (billed ≤ E − paid ≤ E) vs. GL 2000 (credit − debit) at E.
   - C05: MGMT 1900 vs. the affiliates' 2900.
6. **Controls:** C02, C03, C05, C08, C01. Thresholds: $1 (C02, C03, C05), $0 (C08).
7. **AI role:** not applicable.
8. **Failure modes:** a missing batch, a manual journal to a control account, a keying error, intercompany booked short. Each goes to the owner in the control matrix with the source lines as evidence.
9. **Human approval:** Accounting books every correction.
10. **Tests:**
    - `test_every_planted_problem_is_caught_with_its_amount`
    - `test_ap_subledger_tie_out_finds_exactly_the_expected_breaks`
    - `test_controls_raise_nothing_unplanted`

    Baseline: not measured.

## FA-04 Bank reconciliation (beyond the original six)
1. **Owner:** Controller. **Decision:** is book cash real?
2. **Cadence:** every build; every month end.
3. **Inputs and grain:** GL 1000 lines and bank statement lines (BAI2, camt.053 or CSV). **Keys:** entity + reference (EFT trace, check number, payroll run, transfer id, ACH id), else entity + amount + date.
4. **Steps:**
   - Parse the statements, checking the file's own totals.
   - Keep the last-created file per account and day.
   - Match: by reference first (summed on both sides), then by amount within 10 days.
   - At each month end, prove book − bank = items.
   - Route the exceptions.
5. **Formula:** book − bank = Σ book lines not cleared by E − Σ bank lines not booked by E + Σ (book − bank) on matched pairs. The unexplained remainder must be 0.
6. **Controls:** C07. Deposits must clear within 7 days; checks go stale after 90 days; the unexplained remainder must be $0.
7. **AI role:** not applicable.
8. **Failure modes:**
   - a bank item that was never booked;
   - a keying error (flagged "divisible by 9" as a likely transposition);
   - a deposit that never reached the bank;
   - a stale check;
   - a statement that doesn't foot, a missing statement day, or a sequence gap.
9. **Human approval:** Accounting books the adjustments; Treasury chases old items.
10. **Tests:**
    - `test_bank_rec_finds_each_planted_problem`
    - `test_bank_rec_raises_nothing_unplanted_and_every_month_proves`
    - `test_camt_and_bai2_give_the_same_bank_rec`
    - `test_bai2_and_csv_exports_give_the_same_bank_rec`

## FA-05 Budget vs. actual, bridge, flux
1. **Owner:** FP&A Manager. **Decision:** where did results differ from plan, and who explains it?
2. **Cadence:** monthly.
3. **Inputs and grain:** P&L by entity, clinic, month and line; budget at the same grain; drivers by clinic, month and payer.
4. **Steps:**
   - Map accounts to P&L lines, effective-dated.
   - Join actual to budget.
   - Compute favorable variance.
   - Compute month-over-month flux by entity and account.
   - Queue material changes with their owner (C10).
   - Provide drill-through from each line to its source lines.
5. **Formulas and signs:**
   - Revenue lines are credit − debit; expense lines are debit − credit.
   - Favorable variance = (actual − budget) for revenue, (budget − actual) for expense.
   - Flux needs an explanation when |change| ≥ $5,000 **and** ≥ 10% of the prior month.
6. **Controls and assertions:**
   - C06 (restatement shown).
   - C10 (flux queue).
   - C11 (locked budget).
   - Every line mapped and owned.
   - The evidence index ties to the P&L.
7. **AI role:** none in the calculation. The commentary (FA-15) reads the results.
8. **Failure modes:** an unmapped account, a changed budget file, a mapping change. Each goes to the Controller.
9. **Human approval:** line owners explain each C10 item.
10. **Tests:**
    - `test_every_material_flux_is_queued_with_its_owner`
    - `test_locked_budget_ignores_a_changed_file_and_raises_c11`
    - `test_mapping_restatement_moves_exactly_account_6300`
    - `test_drill_reaches_source_lines`

## FA-08 Revenue and collections by payer
1. **Owner:** Revenue Cycle Director. **Decision:** is revenue at risk, and is the denial reserve right?
2. **Cadence:** monthly.
3. **Inputs and grain:** recon engine breaks (one row per break: payer, service month, label); payer visits; budget drivers.
4. **Steps:**
   - Bridge budget to actual net revenue: volume, then payer mix, then rate (the residual).
   - Sum the recon engine's denials, underpayments and unpaid claims by payer.
   - Compare with the booked 6% reserve.
5. **Formulas:**
   - volume = (actual visits − budget visits) × budget net revenue per visit
   - mix = actual visits × Σ(actual share − budget share) × budget payer rate
   - rate = actual − budget − volume − mix
6. **Controls:** the bridge ties to the cent. The recon contract major version is pinned.
7. **AI role:** not applicable.
8. **Failure modes:** a recon contract version change stops the load, and the load report shows it to the FP&A Manager.
9. **Human approval:** the Controller decides any reserve change.
10. **Tests:** `test_revenue_bridge_ties`.

## FA-11 Rolling forecast, scenarios, sensitivity, accuracy
1. **Owner:** FP&A Manager. **Decision:** what next quarter looks like, and how much to trust it.
2. **Cadence:** monthly, after close.
3. **Inputs and grain:** consolidated actuals by month and line, known as of a cutoff date; budget seasonality.
4. **Steps:**
   - Derive the drivers.
   - Project 3 to 9 months.
   - Hash all inputs.
   - Store the result as an insert-only version.
   - Measure accuracy against later actuals.
   - Build a 5×5 sensitivity table.
   - Route the version through preparer, reviewer and approver.
5. **Formulas:**
   - visits = budget visits × run-rate ratio × scenario factor
   - revenue = visits × trailing net revenue per visit × rate factor
   - payroll = trailing cost per pay run × pay runs in the month
   - WAPE = Σ|forecast − actual| / Σ|actual|
   - bias = Σ(forecast − actual) / Σ|actual|
6. **Controls:**
   - C04 (a late journal makes a new version).
   - G05 (versions are immutable).
   - G01 (three people).
7. **AI role:** not applicable.
8. **Failure modes:** a late journal, or a season the run-rate carries forward (see `GAPS.md`). Both go to the FP&A Manager.
9. **Human approval:** a reviewer and an approver, who must be two different people other than the preparer.
10. **Tests:**
    - `test_forecast_versions_are_immutable_and_late_journal_makes_a_new_one`
    - `test_accuracy_uses_wape_and_known_values`
    - `test_scenarios_order`
    - `test_preparer_reviewer_approver_are_three_people_and_audit_chain`

    Measured: the December forecast's WAPE was 4.5% on revenue; March's was 8.5%.

## TR-01 13-week cash (read-only)
1. **Owner:** Treasury owns cash; FP&A forecasts it. **Decision:** the lowest cash week and the funding need.
2. **Cadence:** weekly.
3. **Inputs and grain:** the bank balance from the month-end rec; deposits in transit and outstanding checks; payer lag buckets (recon `payment_lag` contract); open AP; payroll runs.
4. **Steps:**
   - Open on the bank balance.
   - Settle deposits in transit and outstanding checks in week 1, leaving out deposits more than 7 days old.
   - Project collections: existing AR plus new services, by lag share.
   - Project payroll every 14 days.
   - Place AP by due date, plus recurring AP.
5. **Formula:** closing = opening + Σ flows. The bridge bank + DIT + outstanding − unbooked + errors = book must tie exactly.
6. **Controls:** the build stops if no bank rec exists for the start date. The bank-to-book bridge ties.
7. **AI role:** not applicable.
8. **Failure modes:** a missing rec, a lost deposit. These go to Treasury.
9. **Human approval:** Treasury makes every payment and funding decision; FP&A never moves money.
10. **Tests:**
    - `test_cash_weeks_roll`
    - `test_cash_opens_on_the_bank_balance_and_bridges_to_book`

## FA-15 Management pack with grounded commentary
1. **Owner:** FP&A Manager. **Decision:** what leadership reads.
2. **Cadence:** monthly.
3. **Inputs:** every mart above.
4. **Steps:**
   - Compute the facts.
   - Fill the templates.
   - Run the number guard.
   - Attach evidence to each sentence.
   - Write the Excel pack, masked for the reader's role.
   - Log the export.
5. **Formulas:** variance cells are live Excel formulas.
6. **Controls:**
   - G04 (number guard).
   - G02 (masking).
   - The Sources sheet carries file hashes and the run id.
   - The Evidence Index sheet carries file:line ranges.
7. **AI role:** no language model is called.
   - The commentary is deterministic templates.
   - It may only restate computed facts; each sentence carries its evidence.
   - It may not introduce a number. The guard drops any sentence that does.
8. **Failure modes:** a dropped sentence is counted on the Sources sheet.
9. **Human approval:** the FP&A Manager issues the pack after the C10 explanations.
10. **Tests:**
    - `test_number_guard_blocks_an_invented_figure`
    - `test_pack_sheets_formulas_sources_and_masking`
