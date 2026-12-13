# Demo runbook (10 to 15 minutes)

Every scene below is built and tested. Run `make demo` first, or run the commands one at a time.

| # | Scene | Command | Expected output | Proof artifact |
|---|---|---|---|---|
| 1 | Data and answer key | `make data` | "injected 12 problems"; `data/sources/answer_key.json` | answer key |
| 2 | Load, validate, reconcile | `make close` | Data tests 10/10; bank rec proves to zero; recon precision and recall in the recon repo README | Lineage and Bank Rec sheets |
| 3 | P&L, bridge, drill | `fpa drill --line Occupancy --period 2026-03 --entity NORTH` | Variance of 17,600; top row is ACR-2026-03-RENT at `north_general_ledger.csv:9110` | Evidence Index sheet; Sources sheet hashes |
| 4a | QuickBooks Online layout | none: the GL files already use the QBO report layout | — | `src/fpa/adapters/qbo_gl.py` |
| 4 | Late journal and mapping change | already in the data | March v1 and v2 forecasts; C06 restates "Revenue Cycle Cost" | Forecast Versions and Exceptions sheets |
| 5 | Forecast, scenarios, cash | `make close` | Base/upside/downside; lowest cash week of 2026-08-05 | 13-Week Cash sheet with bank-to-book bridge |
| 6 | Exception queue | open the Exceptions sheet | Duplicate bill, bank change, AP breaks, 114 flux items with owners | Exceptions sheet |
| 7 | Grounded commentary | read the Summary sheet; `pytest -k number_guard` | Each sentence has evidence; an invented $2.60M is rejected | Summary sheet |
| 8 | Roles, approvals, history | the `make demo` tail | Self-approval refused; approval before review refused; reviewer-as-approver refused; approval; `fpa runs`; "audit chain intact" | Approvals and Run History sheets |

A schema break is shown by the test `test_schema_break_keeps_last_good_load_or_stops`, not live, because breaking the live files would break the demo.
