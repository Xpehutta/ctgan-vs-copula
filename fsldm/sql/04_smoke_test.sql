-- ============================================================================
-- FSL-DM smoke test: assertions on the loaded schema/seed.
-- Run inside the container:
--   docker compose run --rm smoke
-- Exits non-zero on the first failed assertion; prints a summary on success.
-- Also executes automatically during first-time init (/docker-entrypoint-initdb.d).
-- ============================================================================
\set ON_ERROR_STOP on

DO $$
DECLARE
    v_tables integer;
    v_views integer;
    v_parties integer;
    v_arrangements integer;
    v_events integer;
    v_rows integer;
    v_row record;
    v_share numeric(10, 2);
    v_debit_total numeric(18, 2);
    v_debit_events numeric(18, 2);
    v_caught boolean := false;
BEGIN
    SELECT count(*) INTO v_tables
    FROM information_schema.tables
    WHERE table_schema = 'fsl' AND table_type = 'BASE TABLE';
    IF v_tables <> 12 THEN
        RAISE EXCEPTION 'expected 12 tables in schema fsl, found %', v_tables;
    END IF;

    SELECT count(*) INTO v_views
    FROM information_schema.views
    WHERE table_schema = 'fsl';
    IF v_views <> 3 THEN
        RAISE EXCEPTION 'expected 3 views in schema fsl, found %', v_views;
    END IF;

    SELECT count(*) INTO v_parties    FROM fsl.party;
    SELECT count(*) INTO v_arrangements FROM fsl.arrangement;
    SELECT count(*) INTO v_events     FROM fsl.event;
    IF v_parties <> 5 THEN
        RAISE EXCEPTION 'expected 5 parties, found %', v_parties;
    END IF;
    IF v_arrangements <> 6 THEN
        RAISE EXCEPTION 'expected 6 arrangements, found %', v_arrangements;
    END IF;
    IF v_events <> 10 THEN
        RAISE EXCEPTION 'expected 10 events, found %', v_events;
    END IF;

    -- v_party_360: one row per party, no fan-out on party with 2 arrangements
    SELECT count(*) INTO v_rows FROM fsl.v_party_360;
    IF v_rows <> 5 THEN
        RAISE EXCEPTION 'v_party_360 must return 5 rows, found %', v_rows;
    END IF;

    SELECT * INTO v_row FROM fsl.v_party_360 WHERE party_id = 1;
    IF v_row.arrangement_count IS DISTINCT FROM 2 THEN
        RAISE EXCEPTION 'party 1: expected 2 arrangements, found %', v_row.arrangement_count;
    END IF;
    IF v_row.event_count IS DISTINCT FROM 5 OR v_row.transaction_count IS DISTINCT FROM 4 THEN
        RAISE EXCEPTION 'party 1: expected 5 events / 4 transactions, found % / %',
            v_row.event_count, v_row.transaction_count;
    END IF;
    -- IS DISTINCT FROM so a missing currency key (NULL) fails instead of passing
    IF (v_row.debit_by_currency ->> 'RUB')::numeric IS DISTINCT FROM 12050.00 THEN
        RAISE EXCEPTION 'party 1: expected debit RUB 12050.00, found %',
            v_row.debit_by_currency;
    END IF;
    IF (v_row.credit_by_currency ->> 'RUB')::numeric IS DISTINCT FROM 15000.00 THEN
        RAISE EXCEPTION 'party 1: expected credit RUB 15000.00, found %',
            v_row.credit_by_currency;
    END IF;

    -- party with no events must show zero counts and empty currency maps
    SELECT * INTO v_row FROM fsl.v_party_360 WHERE party_id = 5;
    IF v_row.event_count IS DISTINCT FROM 0 OR v_row.credit_by_currency IS DISTINCT FROM '{}'::jsonb THEN
        RAISE EXCEPTION 'party 5: expected 0 events and empty transactions, found % / %',
            v_row.event_count, v_row.credit_by_currency;
    END IF;

    -- no double counting: sum of per-party debits equals raw debit events
    SELECT sum((debit_by_currency ->> 'RUB')::numeric) INTO v_debit_total
    FROM fsl.v_party_360;
    SELECT sum(amount) INTO v_debit_events
    FROM fsl.event
    WHERE event_type = 'TRANSACTION' AND direction = 'D' AND currency = 'RUB';
    IF v_debit_total IS DISTINCT FROM v_debit_events OR v_debit_total IS DISTINCT FROM 98350.00 THEN
        RAISE EXCEPTION 'debit total mismatch: view %, events %, expected 98350.00',
            v_debit_total, v_debit_events;
    END IF;

    -- integrity: the joint-holding arrangement sums to 100% of OWNER shares
    -- (numeric, not integer: fractional shares must not be rounded away)
    SELECT coalesce(sum(ap.share_pct), 0) INTO v_share
    FROM fsl.arrangement_party ap
    JOIN fsl.arrangement a ON a.arrangement_id = ap.arrangement_id
    WHERE a.arrangement_no = '40817810000000000006' AND ap.party_role = 'OWNER';
    IF v_share IS DISTINCT FROM 100 THEN
        RAISE EXCEPTION 'joint owners of arrangement 40817810000000000006 hold %, expected 100', v_share;
    END IF;

    -- constraints: a transaction without an amount must be rejected
    BEGIN
        INSERT INTO fsl.event (event_type, party_id) VALUES ('TRANSACTION', 1);
    EXCEPTION WHEN check_violation THEN
        v_caught := true;
    END;
    IF NOT v_caught THEN
        RAISE EXCEPTION 'CHECK constraint missing: transaction without amount was accepted';
    END IF;

    RAISE NOTICE 'FSL-DM smoke test PASSED: % tables, % views, % parties, % arrangements, % events, debit total %',
        v_tables, v_views, v_parties, v_arrangements, v_events, v_debit_total;
END
$$;
