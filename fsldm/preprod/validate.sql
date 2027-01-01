\set ON_ERROR_STOP on
\ir ../synthetic/validate_synthetic.sql

DO $$
DECLARE
    spec jsonb;
    item record;
    n bigint;
BEGIN
    SELECT manifest INTO STRICT spec FROM fsl.dataset;
    FOR item IN SELECT * FROM jsonb_each_text(spec->'counts') LOOP
        EXECUTE format('SELECT count(*) FROM fsl.%I', item.key) INTO n;
        IF n <> item.value::bigint THEN
            RAISE EXCEPTION 'Count mismatch for % expected %, loaded %',item.key,item.value,n;
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1 FROM fsl.customer c JOIN fsl.party p USING (party_id)
        JOIN fsl.arrangement a ON a.arrangement_id=c.primary_account_id
        WHERE p.party_type <> 'PERSON' OR a.status <> 'OPEN' OR a.currency <> 'RUB'
           OR NOT EXISTS (SELECT FROM fsl.arrangement_party ap WHERE ap.arrangement_id=a.arrangement_id
                          AND ap.party_id=c.party_id AND ap.party_role='OWNER' AND share_pct=100)
    ) THEN RAISE EXCEPTION 'Customer primary account mismatch'; END IF;

    IF EXISTS (
        SELECT 1 FROM fsl.arrangement a JOIN fsl.product p USING (product_id)
        LEFT JOIN fsl.opening o USING (arrangement_id)
        WHERE a.currency<>p.currency OR (a.status='CLOSED')<>(a.closed_on IS NOT NULL)
           OR (o.arrangement_id IS NOT NULL AND (a.status<>'OPEN' OR p.product_code NOT IN
               ('CUR_ACC_RUB','CUR_ACC_USD','DEBIT_CARD') OR a.opened_on > date '2026-01-01'
               OR NOT EXISTS (SELECT FROM fsl.arrangement_party ap WHERE ap.arrangement_id=a.arrangement_id
                   AND ap.party_role='OWNER' AND ap.share_pct>50 AND ap.valid_from <= date '2026-01-01'
                   AND (ap.valid_to IS NULL OR ap.valid_to >= date '2026-12-31'))))
    ) THEN RAISE EXCEPTION 'Ineligible funded account or invalid contract'; END IF;

    IF EXISTS (
        SELECT 1 FROM fsl.event e LEFT JOIN fsl.arrangement a USING (arrangement_id)
        LEFT JOIN fsl.opening o USING (arrangement_id)
        WHERE e.event_ts < '2026-01-01 00:00+00' OR e.event_ts >= '2027-01-01 00:00+00'
           OR e.party_id IS NULL OR e.channel_id IS NULL OR e.description IS NULL
           OR (e.event_type='CONTACT' AND (e.arrangement_id IS NOT NULL OR e.description <> 'ENQUIRY'))
           OR (e.event_type='TRANSACTION' AND (o.arrangement_id IS NULL OR a.currency<>e.currency
               OR e.description NOT IN ('PAYROLL','P2P','PURCHASE','RECEIPTS','HOUSEHOLD')
               OR (e.description IN ('PURCHASE','HOUSEHOLD') AND e.direction <> 'D')
               OR (e.description='RECEIPTS' AND e.direction <> 'C')
               OR NOT EXISTS (SELECT FROM fsl.arrangement_party ap
                   WHERE ap.arrangement_id=e.arrangement_id AND ap.party_id=e.party_id
                   AND ap.party_role='OWNER' AND (e.event_ts AT TIME ZONE 'UTC')::date
                     BETWEEN ap.valid_from AND coalesce(ap.valid_to, 'infinity'::date))))
    ) THEN RAISE EXCEPTION 'Event date, account, currency or ownership mismatch'; END IF;

    IF EXISTS (
        SELECT 1 FROM fsl.transfer t JOIN fsl.event d ON d.event_id=t.debit_event_id
        JOIN fsl.event c ON c.event_id=t.credit_event_id
        WHERE d.direction IS DISTINCT FROM 'D' OR c.direction IS DISTINCT FROM 'C'
           OR d.currency<>c.currency OR d.event_ts<>c.event_ts OR d.amount<>c.amount
           OR d.party_id=c.party_id OR d.arrangement_id=c.arrangement_id
           OR d.description<>t.kind OR c.description<>t.kind OR d.channel_id<>c.channel_id
           OR (t.kind='PAYROLL' AND NOT EXISTS
               (SELECT FROM fsl.customer WHERE party_id=c.party_id AND employer_id=d.party_id
                AND primary_account_id=c.arrangement_id))
    ) OR (SELECT count(*) FROM fsl.event WHERE description IN ('P2P','PAYROLL'))
          <> 2*(SELECT count(*) FROM fsl.transfer)
    THEN RAISE EXCEPTION 'Unpaired or inconsistent transfer'; END IF;

    IF EXISTS (SELECT FROM fsl.v_statement WHERE balance_after < 0)
    THEN RAISE EXCEPTION 'Overdrawn account'; END IF;

    IF EXISTS (
        SELECT FROM fsl.customer c CROSS JOIN generate_series(1,12) m
        LEFT JOIN fsl.event e ON e.arrangement_id=c.primary_account_id AND e.direction='C'
            AND e.description='PAYROLL' AND extract(month FROM e.event_ts AT TIME ZONE 'UTC')=m
        GROUP BY c.party_id, m
        HAVING count(e.event_id)<>1 OR sum(e.amount) NOT BETWEEN
            c.monthly_salary * .92 AND c.monthly_salary * 1.51
    ) THEN RAISE EXCEPTION 'Unexpected monthly payroll'; END IF;

    IF EXISTS (
        WITH ledger AS (
            SELECT arrangement_id, sum(CASE WHEN direction='C' THEN amount ELSE -amount END) AS net
            FROM fsl.event WHERE event_type='TRANSACTION' GROUP BY 1
        ), summary AS (
            SELECT arrangement_id, count(*) AS months,
                   max(closing_balance) FILTER (WHERE month='2026-12-01') AS final
            FROM fsl.v_monthly_balance GROUP BY 1
        )
        SELECT FROM fsl.opening o LEFT JOIN ledger USING(arrangement_id)
        LEFT JOIN summary USING(arrangement_id)
        WHERE months IS DISTINCT FROM 12 OR final IS DISTINCT FROM opening_balance + coalesce(net,0)
    ) THEN RAISE EXCEPTION 'Account balance reconciliation failed'; END IF;

    IF EXISTS (
        WITH direct AS (
            SELECT date_trunc('month',event_ts AT TIME ZONE 'UTC')::date AS month, currency,
                sum(amount) FILTER (WHERE direction='D') AS debits,
                sum(amount) FILTER (WHERE direction='C') AS credits
            FROM fsl.event JOIN fsl.customer USING(party_id) WHERE event_type='TRANSACTION' GROUP BY 1,2
        )
        SELECT FROM fsl.v_monthly_kpi k FULL JOIN direct d USING(month,currency)
        WHERE k.credits IS DISTINCT FROM coalesce(d.credits,0) OR k.debits IS DISTINCT FROM coalesce(d.debits,0)
    ) THEN RAISE EXCEPTION 'Retail totals differ from source events'; END IF;
    RAISE NOTICE 'PREPROD_OK: counts, eligibility, ownership, transfers, payroll, balances and retail totals';
END $$;
