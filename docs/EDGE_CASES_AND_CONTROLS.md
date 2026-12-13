# Edge cases and controls

Each entry gives: scenario | why it happens | detection | system response | owner | recovery or replay | evidence | test fixture. The control ids match `control_matrix.csv`. Controls flag and route; none fixes the books, blocks a payment, or labels anyone as fraudulent.

| Id | Scenario | Why it happens | Detection | Response | Owner | Recovery | Evidence | Fixture |
|---|---|---|---|---|---|---|---|---|
| C01 | Imported journal out of balance by $100 | Spreadsheet upload with a broken row | debits ≠ credits per journal | Exception; TB test excludes only this entity | Controller | Correct the journal; rerun | Every row's file:line | `unbalanced_journal` |
| C02 | Billing batch for one day never posted | Interface job failed silently | GL 4000 vs. EHR by clinic and month | Exception lists the missing days | Revenue Cycle Director | Post the batch; rerun | Billing days with no GL batch | `missing_charge_batch` |
| C03 | Payroll register and GL disagree | Manual payroll journal or a missed run | Register vs. GL 5000–5500 | Exception | HR and Payroll | Reconcile; rerun | Both totals | none planted (passes) |
| C04 | Rent true-up dated March, entered April 12 | Close ran before the invoice arrived | create date > period end + 8 days | Exception; forecast re-run makes version 2, version 1 untouched | Controller | Re-run the forecast | Create vs. transaction date | `late_journal` |
| C05 | Management Co books a fee $5,000 short | Manual intercompany entry | MGMT 1900 vs. affiliates' 2900 | Exception | Controller | Book the true-up | Both sides | `intercompany_mismatch` |
| C06 | Billing fees reclassified retroactively | Chart-of-accounts decision in February | P&L under v1 vs. v2 | Restatement shown per line | Controller | Approve or pin the old mapping | Amount per line | `mapping_restatement` |
| C07 | Unbooked fee, returned check, lost deposit, transposed check, stale check | Normal banking plus human error | Reference then amount matching; month-end proof; clearing and staleness limits | Exceptions; the cash forecast leaves out lost deposits | Controller / Treasury | Book, correct, trace, void and reissue | Bank and GL lines | `bank_fee_unbooked`, `nsf_unrecorded`, `deposit_never_banked`, `check_transposed`, `stale_check` |
| C07 | Bank file short, re-sent, or missing a day | Transmission failures; bank re-sends | File control totals; last created wins; weekday calendar; camt sequence numbers | File refused, re-send deduplicated, missing day flagged | Treasury | Request the file; rerun | File name, sequence numbers | `test_a_file_failing_its_totals_is_not_loaded`, `test_camt_resend_and_sequence_gap` |
| C08 | Accrual posted to AP control; check keyed $36 off | Shortcut journal; transposition | Open bills vs. GL 2000 at each month end, causes named | Exception per change | Controller | Move to accrued liabilities; correct the payment | Journal and payment lines | `also_detected_by` C08 in the answer key |
| C09 | Bill entered twice; vendor bank account changed without callback | Duplicate invoice; possible payment-redirection attempt | Same bill number twice; change without callback | Routed for hold and verification, never auto-blocked | Treasury | Callback; void the duplicate | Bill dates; who changed it | `duplicate_bill`, `vendor_bank_change` |
| C10 | 114 material month-over-month swings | Seasonality, one-offs, errors | ≥ $5,000 and ≥ 10% | Review queue with owner and drill command | Line owner | Explain in the pack | `fpa drill` output | all flux rows |
| C11 | New budget file changes a locked version | Someone edits the budget after lock | Content hash vs. lock | Locked rows still used; exception | Controller | Re-baseline as a new version, or reject | Both hashes, changed row count | budget edited in test |
| C12 | Month with zero visits | Clinic closed | Total driver ≤ 0 | Cost left unallocated and visible | FP&A Manager | Fix the driver | ops.allocation_issues | unit test |
| S01 | Export layout changes (renamed column) | Vendor upgrade, a person edits a report | Column contract | File not loaded; last good load serves; no last good load stops the build | Source owner | Re-export; rerun | File and missing columns | renamed `bank_account`, renamed `Create Date` |
| D01 | Same file delivered twice; re-export replaces an old one | Normal operations | SHA-256 manifest; lineage | No double count; superseded rows explained | FP&A Manager | none needed | ops.lineage | `test_same_bytes_load_once` |
| G04 | Commentary states a number not in the facts | Template or data bug | Number guard | Sentence dropped and counted | FP&A Manager | Fix the template | Sources sheet count | `test_number_guard_blocks_an_invented_figure` |

**Backlog (not built):**
- Reopened periods.
- Multi-currency (FX1).
- Accrual review.
- Fixed-asset roll-forward.
- Intraday bank files.
