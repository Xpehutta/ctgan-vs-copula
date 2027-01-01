-- Run as analytics after a fresh load. SQL errors must fail the client command.
\set ON_ERROR_STOP on
\pset pager off
SELECT current_database(), current_user, current_setting('transaction_read_only') AS read_only,
       manifest->>'year' AS report_year, manifest->>'seed' AS seed,
       manifest->>'numpy' AS numpy_version
FROM fsl.dataset;

DO $$
BEGIN
    IF current_user <> 'analytics' OR NOT current_setting('transaction_read_only')::boolean
       OR has_table_privilege('fsl.event', 'INSERT, UPDATE, DELETE, TRUNCATE')
    THEN RAISE EXCEPTION 'Expected the read-only analytics login'; END IF;
    IF EXISTS (
        SELECT FROM (
            SELECT opening_balance, lag(closing_balance) OVER
                (PARTITION BY arrangement_id ORDER BY month) AS previous_close
            FROM fsl.v_monthly_balance
        ) b WHERE previous_close IS NOT NULL AND previous_close <> opening_balance
    ) THEN RAISE EXCEPTION 'Balance continuity failed'; END IF;
END $$;

SELECT (SELECT count(*) FROM fsl.customer) AS customers,
       (SELECT count(*) FROM fsl.organization) AS employers,
       (SELECT count(*) FROM fsl.arrangement) AS contracts,
       (SELECT count(*) FROM fsl.event) AS events,
       (SELECT count(*) FROM fsl.v_statement) AS postings,
       (SELECT count(*) FROM fsl.v_transfers) AS transfers;

SELECT currency, count(*) AS months, sum(purchase_count) AS purchases,
       max(closing_balance) FILTER (WHERE month = DATE '2026-12-01') AS december_balance
FROM fsl.v_monthly_kpi GROUP BY currency ORDER BY currency;
