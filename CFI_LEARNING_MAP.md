# Learning map: analyst competencies → where this project does or checks them

This file holds no course content. It names competencies in plain terms and points to this project's own code and tests.

CFI course titles were not retrieved. To pair each competency with a course, add the titles from your account's catalog page and record the date you looked.

| Competency | Concept, in my words | Where it is in this project | Test that proves it | Remaining gap |
|---|---|---|---|---|
| Accounting fundamentals | Debits equal credits; accounts roll into statements | `marts.trial_balance`, C01 | `test_every_planted_problem_is_caught_with_its_amount` | Balance sheet presentation |
| Revenue in healthcare | Gross charges less contractual adjustments and denials = net revenue | `int.gl_pnl`, revenue bridge | `test_revenue_bridge_ties` | ASC 606 text: QUALIFIED REVIEW NEEDED |
| Reconciliations | Two records of the same money must agree, or the difference is explained | FA-03, FA-04, recon engine | bank rec and AP tie-out tests | Accrual review |
| Variance analysis | Volume, mix, rate; favorable vs. unfavorable; owners explain | `bridge.py`, `marts.bva`, C10 | `test_revenue_bridge_ties`, flux queue test | Cost-side price/volume |
| Budgeting and forecasting | Driver-based, versioned, accuracy measured | `forecast.py` | forecast tests | Seasonal method needs two years of data |
| Cash management | Bank vs. book; lags; 13 weeks | `cash.py`, `bankrec.py` | cash and bank rec tests | Intraday position |
| Financial modeling | Scenarios, sensitivities | `forecast.sensitivity` | `test_scenarios_order` | Three-statement model, DCF |
| Presentation | Lead with the answer; every number sourced | `commentary.py`, `pack.py` | number guard and pack tests | Board deck |
| Internal controls | Preventive vs. detective, owners, evidence | `control_matrix.csv` | every control has a test | COSO mapping: UNVERIFIED |
| Data governance | Lineage, ownership, contracts | `ops.lineage`, S01, owners in config | lineage and schema tests | Metric dictionary |
