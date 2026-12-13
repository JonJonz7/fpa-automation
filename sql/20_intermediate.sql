-- Intermediate: effective-dated P&L mapping (version chosen at run time), clinic visits by month.
CREATE OR REPLACE TABLE int.gl_pnl AS
SELECT g.*, m.pnl_line, m.version AS mapping_version
FROM stg.gl g
LEFT JOIN stg.mapping m
  ON m.account = g.account AND m.version = {mapping_version} AND g.txn_date BETWEEN m.effective_from AND m.effective_to
WHERE g.account >= '4000';

CREATE OR REPLACE TABLE int.budget_pnl AS
SELECT b.*, m.pnl_line FROM stg.budget b
LEFT JOIN stg.mapping m ON m.account = b.account AND m.version = {mapping_version} AND b.period BETWEEN m.effective_from AND m.effective_to;

CREATE OR REPLACE TABLE int.clinic_visits AS
SELECT clinic, period, sum(visits) AS visits, count(DISTINCT visit_date) AS open_days FROM stg.visits GROUP BY ALL;
