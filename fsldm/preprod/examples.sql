-- Run from fsldm/preprod with ./manage.sh query < examples.sql
-- Retail customer deposits by currency. Internal transfers cancel at the portfolio level.
SELECT month, currency, active_customers, opening_balance, credits, debits,
       closing_balance, payroll, household, purchases, purchase_count,
       round(100 * net_flow / nullif(opening_balance,0), 2) AS balance_change_pct
FROM fsl.v_monthly_kpi
ORDER BY currency, month;

-- Follow one customer, their employer and their primary account through the year.
SELECT c.customer_no, p.display_name, employer.display_name AS employer, a.arrangement_no,
       m.month, m.currency, m.salary, m.net_flow, m.closing_balance
FROM fsl.customer c JOIN fsl.party p USING (party_id)
JOIN fsl.party employer ON employer.party_id = c.employer_id
JOIN fsl.arrangement a ON a.arrangement_id=c.primary_account_id
JOIN fsl.v_monthly_balance m USING (arrangement_id)
WHERE c.customer_no = 'C0000001' ORDER BY m.month;

-- Count each employer transfer once. The two event IDs let you inspect both legs.
SELECT t.event_ts, t.sender_id AS employer, t.recipient_id AS employee,
       t.amount, t.currency, t.debit_event_id, t.credit_event_id
FROM fsl.v_transfers t
WHERE kind='PAYROLL' AND recipient_id=1
ORDER BY t.event_ts;

-- The calculated balance following each posting, in chronological order.
SELECT s.event_ts, s.event_id, s.category, s.currency, s.direction, s.amount, s.balance_after
FROM fsl.v_statement s JOIN fsl.customer c ON c.primary_account_id=s.arrangement_id
WHERE c.customer_no='C0000001' ORDER BY s.event_ts, s.event_id;

-- Which customers had repeated months of declining balances?
SELECT customer_no, currency, count(*) FILTER (WHERE net_flow < 0) AS negative_months,
       min(closing_balance) AS lowest_month_end, sum(net_flow) AS annual_net
FROM fsl.v_customer_monthly
WHERE currency='RUB'
GROUP BY customer_no, currency
ORDER BY negative_months DESC, customer_no LIMIT 10;
