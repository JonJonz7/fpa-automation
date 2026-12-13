# Demo runbook (10 minutes)

1. `make demo`. Point out the run time, then the refused self-approval, then the second-person approval, then `audit chain intact`.
2. Open `out/management_pack_2026-06.xlsx`:
   - **Summary.** Every sentence was checked by the number guard.
   - **P&L vs Budget.** Click a variance cell: it is a formula.
   - **Revenue Bridge.** Volume plus mix plus rate ties to actual. The reserve gap comes from the reconciliation engine.
   - **Forecast Versions.** March v1 and v2 differ only by the rent accrual entered April 12.
   - **13-Week Cash.** It opens on the bank balance. The bridge under the table ties bank to book, and the deposit that never reached the bank is not counted. Read the assumptions line.
   - **Exceptions.** Each row has an owner and a route.
   - **Sources.** Each row has a file hash; tie a number back to its file.
3. Show `docs/EDGE_CASES_AND_CONTROLS.md`: what the system will not do on its own.
4. Close with `GAPS.md`.
