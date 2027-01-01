-- The loader includes these checks before committing. Also safe to run separately.
\set ON_ERROR_STOP on
\pset pager off

DO $$
DECLARE
    n bigint;
    v_total bigint;
BEGIN
    SELECT count(*) INTO v_total FROM fsl.event;
    IF v_total = 0 THEN
        RAISE EXCEPTION 'no events loaded';
    END IF;

    SELECT count(*) INTO n FROM fsl.event
    WHERE event_type = 'TRANSACTION'
      AND (amount IS NULL OR amount <= 0 OR currency IS NULL OR direction IS NULL OR arrangement_id IS NULL OR party_id IS NULL);
    IF n > 0 THEN RAISE EXCEPTION 'invalid TRANSACTION rows: %', n; END IF;

    SELECT count(*) INTO n FROM fsl.event
    WHERE event_type = 'CONTACT' AND (amount IS NOT NULL OR currency IS NOT NULL OR direction IS NOT NULL);
    IF n > 0 THEN RAISE EXCEPTION 'CONTACT rows carry transaction fields: %', n; END IF;

    SELECT count(*) INTO n FROM (
        SELECT a.arrangement_id
        FROM fsl.arrangement a
        LEFT JOIN fsl.arrangement_party ap USING (arrangement_id)
        GROUP BY a.arrangement_id
        HAVING coalesce(sum(ap.share_pct) FILTER (WHERE ap.party_role = 'OWNER'), 0) <> 100
    ) bad;
    IF n > 0 THEN RAISE EXCEPTION 'arrangements with OWNER share sum != 100: %', n; END IF;

    SELECT count(*) INTO n FROM fsl.arrangement_party
    WHERE (party_role = 'OWNER' AND share_pct IS NULL)
       OR (share_pct IS NOT NULL AND (share_pct < 0 OR share_pct > 100));
    IF n > 0 THEN RAISE EXCEPTION 'invalid arrangement_party shares: %', n; END IF;

    SELECT count(*) INTO n FROM fsl.arrangement WHERE closed_on IS NOT NULL AND closed_on < opened_on;
    IF n > 0 THEN RAISE EXCEPTION 'arrangements closed before opening: %', n; END IF;

    SELECT count(*) INTO n FROM fsl.arrangement_party WHERE valid_to IS NOT NULL AND valid_to <= valid_from;
    IF n > 0 THEN RAISE EXCEPTION 'arrangement_party invalid validity period: %', n; END IF;

    SELECT count(*) INTO n FROM fsl.party_location WHERE valid_to IS NOT NULL AND valid_to <= valid_from;
    IF n > 0 THEN RAISE EXCEPTION 'party_location invalid validity period: %', n; END IF;

    SELECT count(*) INTO n
    FROM fsl.organization o JOIN fsl.party p ON p.party_id = o.party_id
    WHERE p.party_type <> 'ORGANIZATION';
    IF n > 0 THEN RAISE EXCEPTION 'organization rows with non-ORGANIZATION party: %', n; END IF;

    SELECT count(*) INTO n
    FROM fsl.campaign_party cp JOIN fsl.campaign c ON c.campaign_id = cp.campaign_id
    WHERE (cp.responded_at AT TIME ZONE 'UTC')::date < c.start_date
       OR (cp.responded_at AT TIME ZONE 'UTC')::date > c.end_date;
    IF n > 0 THEN RAISE EXCEPTION 'campaign responses outside campaign dates: %', n; END IF;

    SELECT count(*) INTO n FROM fsl.party p
    WHERE p.party_type = 'PERSON'
      AND NOT EXISTS (SELECT 1 FROM fsl.party_location pl
                      WHERE pl.party_id = p.party_id AND pl.location_type = 'HOME');
    IF n > 0 THEN RAISE EXCEPTION 'persons without HOME location: %', n; END IF;

    RAISE NOTICE 'FSL-DM synthetic data validation PASSED: % events, % arrangements, % parties',
        v_total, (SELECT count(*) FROM fsl.arrangement), (SELECT count(*) FROM fsl.party);
END
$$;

SELECT 'party' AS entity, count(*) FROM fsl.party
UNION ALL SELECT 'organization', count(*) FROM fsl.organization
UNION ALL SELECT 'location', count(*) FROM fsl.location
UNION ALL SELECT 'party_location', count(*) FROM fsl.party_location
UNION ALL SELECT 'product', count(*) FROM fsl.product
UNION ALL SELECT 'product_feature', count(*) FROM fsl.product_feature
UNION ALL SELECT 'channel', count(*) FROM fsl.channel
UNION ALL SELECT 'campaign', count(*) FROM fsl.campaign
UNION ALL SELECT 'campaign_party', count(*) FROM fsl.campaign_party
UNION ALL SELECT 'arrangement', count(*) FROM fsl.arrangement
UNION ALL SELECT 'arrangement_party', count(*) FROM fsl.arrangement_party
UNION ALL SELECT 'event', count(*) FROM fsl.event
ORDER BY 1;
