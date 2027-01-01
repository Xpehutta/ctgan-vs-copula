-- Each internal movement appears once here. Each account sees only its own leg.
CREATE VIEW fsl.v_transfers AS
SELECT t.debit_event_id AS transfer_id, t.kind, d.event_ts, d.amount, d.currency,
       d.party_id AS sender_id, c.party_id AS recipient_id,
       d.arrangement_id AS sender_account_id, c.arrangement_id AS recipient_account_id,
       t.debit_event_id, t.credit_event_id
FROM fsl.transfer t JOIN fsl.event d ON d.event_id=t.debit_event_id
JOIN fsl.event c ON c.event_id=t.credit_event_id;

CREATE VIEW fsl.v_statement AS
SELECT e.event_id, e.event_ts, e.party_id, e.arrangement_id, e.description AS category,
       e.direction, e.currency, e.amount, e.channel_id,
       o.opening_balance + sum(CASE e.direction WHEN 'C' THEN e.amount ELSE -e.amount END)
         OVER (PARTITION BY e.arrangement_id ORDER BY e.event_ts, e.event_id
               ROWS UNBOUNDED PRECEDING) AS balance_after
FROM fsl.event e JOIN fsl.opening o USING (arrangement_id)
WHERE e.event_type = 'TRANSACTION';

-- One row per funded account and calendar month, including inactive months.
-- Aggregate before joining ownership roles to avoid duplicating joint balances.
CREATE VIEW fsl.v_monthly_balance AS
WITH months AS (
    SELECT make_date(2026, m, 1) AS month FROM generate_series(1,12) m
), flow AS (
    SELECT arrangement_id, date_trunc('month',event_ts AT TIME ZONE 'UTC')::date AS month,
           count(*) AS transactions,
           sum(amount) FILTER (WHERE direction='C') AS credits,
           sum(amount) FILTER (WHERE direction='D') AS debits,
           sum(amount) FILTER (WHERE description='PAYROLL' AND direction='C') AS salary,
           sum(amount) FILTER (WHERE description='HOUSEHOLD') AS household,
           sum(amount) FILTER (WHERE description='PURCHASE') AS purchases,
           count(*) FILTER (WHERE description='PURCHASE') AS purchase_count
    FROM fsl.event WHERE event_type='TRANSACTION' GROUP BY 1,2
), activity AS (
    SELECT o.arrangement_id, a.currency, m.month, o.opening_balance AS initial,
           coalesce(f.transactions,0) AS transactions, coalesce(f.credits,0) AS credits,
           coalesce(f.debits,0) AS debits, coalesce(f.salary,0) AS salary,
           coalesce(f.household,0) AS household, coalesce(f.purchases,0) AS purchases,
           coalesce(f.purchase_count,0) AS purchase_count
    FROM fsl.opening o JOIN fsl.arrangement a USING (arrangement_id)
    CROSS JOIN months m LEFT JOIN flow f ON f.arrangement_id=o.arrangement_id AND f.month=m.month
), balances AS (
    SELECT *, initial + sum(credits-debits) OVER
        (PARTITION BY arrangement_id ORDER BY month ROWS UNBOUNDED PRECEDING) AS closing_balance
    FROM activity
)
SELECT month, arrangement_id, currency, closing_balance-credits+debits AS opening_balance,
       credits, debits, credits-debits AS net_flow, closing_balance, transactions,
       salary, household, purchases, purchase_count
FROM balances;

-- Report each funded retail account exactly once, under its majority owner.
-- This is an attribution convention, not a division of joint property.
CREATE VIEW fsl.v_customer_monthly AS
SELECT c.party_id, c.customer_no, c.employer_id, b.month, b.currency,
       sum(b.opening_balance) AS opening_balance, sum(b.credits) AS credits,
       sum(b.debits) AS debits, sum(b.net_flow) AS net_flow, sum(b.closing_balance) AS closing_balance,
       sum(b.transactions) AS transactions, sum(b.salary) AS salary,
       sum(b.household) AS household, sum(b.purchases) AS purchases, sum(b.purchase_count) AS purchase_count
FROM fsl.v_monthly_balance b
JOIN fsl.arrangement_party ap ON ap.arrangement_id=b.arrangement_id AND ap.party_role='OWNER'
    AND ap.share_pct > 50 AND ap.valid_from <= b.month AND (ap.valid_to IS NULL OR ap.valid_to >= b.month)
JOIN fsl.customer c ON c.party_id=ap.party_id
GROUP BY c.party_id, c.customer_no, c.employer_id, b.month, b.currency;

CREATE VIEW fsl.v_monthly_kpi AS
SELECT month, currency, count(*) AS customers,
       count(*) FILTER (WHERE transactions>0) AS active_customers,
       sum(opening_balance) AS opening_balance, sum(credits) AS credits, sum(debits) AS debits,
       sum(net_flow) AS net_flow, sum(closing_balance) AS closing_balance,
       sum(salary) AS payroll, sum(household) AS household, sum(purchases) AS purchases,
       sum(purchase_count) AS purchase_count,
       round(sum(purchases)/nullif(sum(purchase_count),0),2) AS mean_purchase
FROM fsl.v_customer_monthly GROUP BY month, currency;
