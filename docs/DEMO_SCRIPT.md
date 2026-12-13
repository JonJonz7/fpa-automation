# 3-minute demo recording script

Record your screen (QuickTime → New Screen Recording) with the terminal and Excel side by side. Speak the **Say** lines in your own words. Every number below is real output of `make demo`.

| Time | Show | Say | Plain-English version (for non-finance viewers) |
|---|---|---|---|
| 0:00–0:20 | README top: the two charts | "This closes a 20-clinic group's month in about ten seconds: tie-outs, bank rec, variance, forecast, cash. It runs on synthetic data with problems I planted." | "This program checks a company's money records by itself, in seconds." |
| 0:20–0:45 | Terminal: `make demo`, scroll to the commentary | "Every sentence here was checked. If a number wasn't calculated, the sentence is dropped. Each one names its source." | "It writes a summary, and a checker makes sure no number is made up." |
| 0:45–1:15 | `fpa drill --line Occupancy --period 2026-03 --entity NORTH` | "North's March rent ran $17,600 over. One command shows why: an $18,000 accrual entered twelve days after close, at line 9110 of the ledger file." | "Ask why a number is high, and it shows the exact line that caused it." |
| 1:15–1:45 | Excel: Bank Rec sheet, then Exceptions | "Every entity and month end proves to zero. Five items need action, including a $36 transposed check and an $8,246 deposit that never reached the bank." | "It checks the books against the bank and found a lost deposit and a check typed wrong." |
| 1:45–2:10 | Excel: Revenue Bridge | "Revenue beat budget by $2.42M: $1.40M volume, $1.02M price. The recon engine shows $1.51M of real denials against a $1.66M reserve." | "It explains *why* the company made more than planned, and found $156K set aside that wasn't needed." |
| 2:10–2:35 | Terminal: the refused approvals, then `fpa runs` and `audit chain intact` | "The person who builds a forecast can't approve it. Review comes first, and a third person approves. Every action is in a tamper-evident log." | "Three different people must agree before a forecast counts, and nobody can secretly change the record." |
| 2:35–3:00 | GAPS.md | "It's honest about limits: synthetic data, an 8.5% spring forecast miss, no time-saved claim yet. Next is a pilot at two clinics." | "It's made-up data for now; next I test it for real." |
