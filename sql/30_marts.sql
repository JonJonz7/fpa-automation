-- Marts. Consolidated views drop intercompany lines (the management fee eliminates on consolidation).
CREATE OR REPLACE TABLE marts.trial_balance AS
SELECT entity, account, any_value(account_name) AS account_name, period,
       sum(debit) AS debit, sum(credit) AS credit, sum(debit - credit) AS net_debit
FROM stg.gl GROUP BY ALL;

CREATE OR REPLACE TABLE marts.pnl AS
SELECT entity, clinic, period, pnl_line, account, sum(amount_natural) AS amount, count(*) AS source_rows
FROM int.gl_pnl GROUP BY ALL;

CREATE OR REPLACE TABLE marts.pnl_lines AS
SELECT * FROM (VALUES
  ('Gross Charges', 1, 'revenue'), ('Contractual Adjustments', 2, 'revenue'), ('Denials and Bad Debt', 3, 'revenue'),
  ('Intercompany Revenue', 4, 'intercompany'), ('Provider Compensation', 10, 'expense'), ('Clinical Staff Compensation', 11, 'expense'),
  ('Support Staff Compensation', 12, 'expense'), ('Corporate Compensation', 13, 'expense'), ('Benefits and Payroll Taxes', 14, 'expense'),
  ('Medical Supplies', 20, 'expense'), ('Lab Costs', 21, 'expense'), ('Occupancy', 30, 'expense'), ('Technology', 31, 'expense'),
  ('Revenue Cycle Cost', 32, 'expense'), ('Marketing', 33, 'expense'), ('Insurance', 34, 'expense'), ('General and Admin', 35, 'expense'),
  ('Intercompany Expense', 40, 'intercompany'), ('Depreciation', 50, 'below_ebitda')
) t(pnl_line, sort, kind);

CREATE OR REPLACE TABLE marts.bva AS
WITH a AS (SELECT entity, clinic, period, pnl_line, sum(amount) AS actual FROM marts.pnl GROUP BY ALL),
     b AS (SELECT entity, clinic, period, pnl_line, sum(amount) AS budget FROM int.budget_pnl GROUP BY ALL)
SELECT coalesce(a.entity, b.entity) AS entity, coalesce(a.clinic, b.clinic) AS clinic, coalesce(a.period, b.period) AS period,
       coalesce(a.pnl_line, b.pnl_line) AS pnl_line, coalesce(actual, 0) AS actual, coalesce(budget, 0) AS budget,
       coalesce(actual, 0) - coalesce(budget, 0) AS variance,
       CASE WHEN l.kind = 'revenue' THEN 1 ELSE -1 END * (coalesce(actual, 0) - coalesce(budget, 0)) AS favorable_variance
FROM a FULL JOIN b ON a.entity = b.entity AND a.clinic IS NOT DISTINCT FROM b.clinic AND a.period = b.period AND a.pnl_line = b.pnl_line
LEFT JOIN marts.pnl_lines l ON l.pnl_line = coalesce(a.pnl_line, b.pnl_line);

-- consolidated monthly P&L with EBITDA, intercompany eliminated
CREATE OR REPLACE TABLE marts.pnl_consolidated AS
SELECT b.period, b.pnl_line, l.kind, l.sort, sum(actual) AS actual, sum(budget) AS budget, sum(variance) AS variance,
       sum(favorable_variance) AS favorable_variance
FROM marts.bva b JOIN marts.pnl_lines l USING (pnl_line) WHERE l.kind <> 'intercompany' GROUP BY ALL;

CREATE OR REPLACE TABLE marts.kpis_monthly AS
WITH rev AS (SELECT period, sum(actual) FILTER (WHERE kind = 'revenue') AS net_revenue,
                    sum(budget) FILTER (WHERE kind = 'revenue') AS budget_net_revenue,
                    sum(actual) FILTER (WHERE kind = 'expense') AS opex, sum(budget) FILTER (WHERE kind = 'expense') AS budget_opex
             FROM marts.pnl_consolidated GROUP BY 1),
     v AS (SELECT period, sum(visits) AS visits FROM int.clinic_visits GROUP BY 1),
     bv AS (SELECT period, sum(visits) AS budget_visits FROM stg.budget_drivers GROUP BY 1)
SELECT rev.period, v.visits, bv.budget_visits, net_revenue, budget_net_revenue, opex, budget_opex,
       net_revenue - opex AS ebitda, budget_net_revenue - budget_opex AS budget_ebitda,
       round(net_revenue / nullif(v.visits, 0), 2) AS net_revenue_per_visit
FROM rev LEFT JOIN v USING (period) LEFT JOIN bv USING (period) ORDER BY 1;

-- month-over-month flux by entity and account, against materiality
CREATE OR REPLACE TABLE marts.flux AS
WITH m AS (SELECT entity, account, any_value(pnl_line) AS pnl_line, period, sum(amount_natural) AS amount FROM int.gl_pnl GROUP BY ALL),
     f AS (SELECT *, lag(amount) OVER (PARTITION BY entity, account ORDER BY period) AS prior FROM m)
SELECT entity, account, pnl_line, period, amount, prior, amount - prior AS change,
       round((amount - prior) / nullif(abs(prior), 0), 4) AS change_pct,
       abs(amount - prior) >= {materiality_abs} AND abs(amount - prior) >= {materiality_pct} * abs(prior) AS needs_explanation
FROM f WHERE prior IS NOT NULL;

-- payer leakage found by the reconciliation engine (economic), by payer and service month
CREATE OR REPLACE TABLE marts.payer_leakage AS
SELECT payer, service_month, primary_label, industry_label, count(*) AS items, sum(variance_amount) AS variance,
       sum(expected_amount) AS expected
FROM stg.recon_breaks GROUP BY ALL;

-- drill-through: every P&L number back to its source file and line range. The QBO export is sorted by account,
-- then date, so one account's rows for one month are a contiguous block of lines.
CREATE OR REPLACE TABLE marts.evidence_index AS
SELECT *, source_file || ':' || first_line || '-' || last_line AS evidence FROM (
  SELECT pnl_line, entity, account, period, sum(amount_natural) AS amount, count(*) AS source_rows, source_file,
         min(source_line) AS first_line, max(source_line) AS last_line
  FROM int.gl_pnl GROUP BY pnl_line, entity, account, period, source_file);
