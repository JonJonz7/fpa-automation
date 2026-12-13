-- Staging: typed, latest load of each source file only. Sign conventions are set here once.
CREATE OR REPLACE TABLE stg.gl AS
WITH latest AS (SELECT source_file, max(load_id) AS load_id FROM raw.gl GROUP BY 1)
SELECT g.entity, g.account, g.account_name, g.txn_date, date_trunc('month', g.txn_date)::DATE AS period,
       g.txn_type, g.num, g.name, nullif(g.class, '') AS clinic, g.memo, g.debit, g.credit, g.create_date,
       g.source_file, g.source_line, g.load_id,
       g.source_file || ':' || g.source_line AS evidence_id,
       CASE WHEN g.account LIKE '4%' THEN g.credit - g.debit ELSE g.debit - g.credit END AS amount_natural
FROM raw.gl g JOIN latest l USING (source_file, load_id);

CREATE OR REPLACE TABLE stg.mapping AS
SELECT version::INT AS version, account, pnl_line, effective_from::DATE AS effective_from,
       coalesce(nullif(effective_to, '')::DATE, DATE '9999-12-31') AS effective_to, decided_on::DATE AS decided_on
FROM raw.coa_mapping WHERE load_id = (SELECT max(load_id) FROM raw.coa_mapping);

CREATE OR REPLACE TABLE stg.budget AS
SELECT version, entity, nullif(clinic, '') AS clinic, month::DATE AS period, account, amount::DECIMAL(18,2) AS amount
FROM raw.budget_fy2026 WHERE load_id = (SELECT max(load_id) FROM raw.budget_fy2026);

CREATE OR REPLACE TABLE stg.budget_drivers AS
SELECT clinic, month::DATE AS period, payer, visits::INT AS visits, net_rev_per_visit::DECIMAL(18,2) AS net_rev_per_visit
FROM raw.budget_drivers WHERE load_id = (SELECT max(load_id) FROM raw.budget_drivers);

CREATE OR REPLACE TABLE stg.visits AS
SELECT clinic, date::DATE AS visit_date, date_trunc('month', date::DATE)::DATE AS period, visits::INT AS visits
FROM raw.ehr_visits WHERE load_id = (SELECT max(load_id) FROM raw.ehr_visits);

CREATE OR REPLACE TABLE stg.payer_visits AS
SELECT clinic, month::DATE AS period, payer, visits::INT AS visits
FROM raw.ehr_payer_visits WHERE load_id = (SELECT max(load_id) FROM raw.ehr_payer_visits);

CREATE OR REPLACE TABLE stg.ehr_charges AS
SELECT clinic, date::DATE AS charge_date, date_trunc('month', date::DATE)::DATE AS period, gross_charges::DECIMAL(18,2) AS gross_charges
FROM raw.ehr_charges_daily WHERE load_id = (SELECT max(load_id) FROM raw.ehr_charges_daily);

CREATE OR REPLACE TABLE stg.payroll AS
SELECT pay_date::DATE AS pay_date, date_trunc('month', pay_date::DATE)::DATE AS period, entity, nullif(clinic, '') AS clinic,
       employee_id, employee_name, role, gross_pay::DECIMAL(18,2) AS gross_pay,
       employer_taxes_benefits::DECIMAL(18,2) AS employer_taxes_benefits, bank_last4
FROM raw.payroll_register WHERE load_id = (SELECT max(load_id) FROM raw.payroll_register);

CREATE OR REPLACE TABLE stg.ap_bills AS
SELECT bill_no, vendor_id, entity, nullif(clinic, '') AS clinic, account, bill_date::DATE AS bill_date, due_date::DATE AS due_date,
       amount::DECIMAL(18,2) AS amount, memo, nullif(paid_date, '')::DATE AS paid_date
FROM raw.ap_bills WHERE load_id = (SELECT max(load_id) FROM raw.ap_bills);

CREATE OR REPLACE TABLE stg.vendors AS SELECT * EXCLUDE (load_id) FROM raw.vendors WHERE load_id = (SELECT max(load_id) FROM raw.vendors);
CREATE OR REPLACE TABLE stg.vendor_bank_changes AS
SELECT vendor_id, changed_at::DATE AS changed_at, field, old_last4, new_last4, changed_by, callback_verified
FROM raw.vendor_bank_changes WHERE load_id = (SELECT max(load_id) FROM raw.vendor_bank_changes);

CREATE OR REPLACE TABLE stg.recon_breaks AS
SELECT run_id, party AS payer, item_code, service_month::VARCHAR AS service_month, primary_label, industry_label,
       expected_amount::DECIMAL(18,2) AS expected_amount, actual_amount::DECIMAL(18,2) AS actual_amount,
       variance_amount::DECIMAL(18,2) AS variance_amount, age_days::INT AS age_days, evidence_ids, record_key
FROM raw.recon_breaks WHERE load_id = (SELECT max(load_id) FROM raw.recon_breaks);

CREATE OR REPLACE TABLE stg.recon_payment_lag AS
SELECT party AS payer, service_month, days_bucket, paid_amount::DECIMAL(18,2) AS paid_amount, share_of_paid::DECIMAL(9,4) AS share
FROM raw.recon_payment_lag WHERE load_id = (SELECT max(load_id) FROM raw.recon_payment_lag);

CREATE OR REPLACE TABLE stg.bank AS
WITH latest AS (SELECT source_file, max(load_id) AS load_id FROM raw.bank GROUP BY 1)
SELECT b.entity, strptime(post_date, '%m/%d/%Y')::DATE AS post_date, description,
       coalesce(nullif(credit, '')::DECIMAL(18,2), 0) - coalesce(nullif(debit, '')::DECIMAL(18,2), 0) AS amount,
       balance::DECIMAL(18,2) AS balance, bank_ref, b.source_file, b.source_line,
       b.source_file || ':' || b.source_line AS evidence_id
FROM raw.bank b JOIN latest l USING (source_file, load_id);
