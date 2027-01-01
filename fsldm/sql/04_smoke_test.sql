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
    n integer;
    v_parties integer;
    v_arrangements integer;
    v_events integer;
    v_views integer;
    caught boolean := false;
BEGIN
    SELECT count(*) INTO n
    FROM information_schema.tables
    WHERE table_schema = 'fsl' AND table_type = 'BASE TABLE';
    IF n <> 12 THEN
        RAISE EXCEPTION 'expected 12 tables in schema fsl, found %', n;
    END IF;

    SELECT count(*) INTO v_views
    FROM information_schema.views
    WHERE table_schema = 'fsl';
    IF v_views <> 3 THEN
        RAISE EXCEPTION 'expected 3 views in schema fsl, found %', v_views;
    END IF;

    SELECT count(*) INTO v_parties FROM fsl.party;
    IF v_parties <> 5 THEN
        RAISE EXCEPTION 'expected 5 parties, found %', v_parties;
    END IF;

    SELECT count(*) INTO v_arrangements FROM fsl.arrangement;
    IF v_arrangements <> 6 THEN
        RAISE EXCEPTION 'expected 6 arrangements, found %', v_arrangements;
    END IF;

    SELECT count(*) INTO v_events FROM fsl.event;
    IF v_events <> 10 THEN
        RAISE EXCEPTION 'expected 10 events, found %', v_events;
    END IF;

    -- integrity: the joint-holding arrangement sums to 100% of OWNER shares
    SELECT coalesce(sum(ap.share_pct), 0) INTO n
    FROM fsl.arrangement_party ap
    JOIN fsl.arrangement a ON a.arrangement_id = ap.arrangement_id
    WHERE a.arrangement_no = '40817810000000000006' AND ap.party_role = 'OWNER';
    IF n <> 100 THEN
        RAISE EXCEPTION 'joint owners of arrangement 40817810000000000006 hold %, expected 100', n;
    END IF;

    -- constraints: a transaction without an amount must be rejected
    BEGIN
        INSERT INTO fsl.event (event_type, party_id) VALUES ('TRANSACTION', 1);
    EXCEPTION WHEN check_violation THEN
        caught := true;
    END;
    IF NOT caught THEN
        RAISE EXCEPTION 'CHECK constraint missing: transaction without amount was accepted';
    END IF;

    RAISE NOTICE 'FSL-DM smoke test PASSED: % tables, % views, % parties, % arrangements, % events',
        (SELECT count(*) FROM information_schema.tables WHERE table_schema='fsl' AND table_type='BASE TABLE'),
        v_views, v_parties, v_arrangements, v_events;
END
$$;
