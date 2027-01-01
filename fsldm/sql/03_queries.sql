-- Example analytical queries on the FSL-DM core subset.
\pset pager off

-- 1) Top parties by debit turnover in the last 30 days.
--    Group by party_id (display_name is not unique) and keep currencies separate
--    (amounts in different currencies are not additive without an FX rate).
--    Seed data is December 2026; on 2027-01-01 the window starts 2026-12-02.
SELECT p.party_id,
       p.display_name,
       e.currency,
       count(*)      AS txns,
       sum(e.amount) AS turnover
FROM fsl.event e
JOIN fsl.party p ON p.party_id = e.party_id
WHERE e.event_type = 'TRANSACTION'
  AND e.direction = 'D'
  AND e.event_ts >= (current_date - interval '30 days')
GROUP BY p.party_id, p.display_name, e.currency
ORDER BY turnover DESC;

-- 2) Channel mix per product and currency.
SELECT pr.product_name, c.channel_code, e.currency, count(*) AS txns, sum(e.amount) AS amount
FROM fsl.event e
JOIN fsl.arrangement a ON a.arrangement_id = e.arrangement_id
JOIN fsl.product pr ON pr.product_id = a.product_id
LEFT JOIN fsl.channel c ON c.channel_id = e.channel_id
WHERE e.event_type = 'TRANSACTION'
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;

-- 3) Customers with more than one active arrangement on the reporting date.
--    Role validity is two-sided: valid_from <= current_date AND
--    (valid_to IS NULL OR valid_to >= current_date).
SELECT p.party_id, p.display_name, count(DISTINCT a.arrangement_id) AS active_arrangements
FROM fsl.party p
JOIN fsl.arrangement_party ap
  ON ap.party_id = p.party_id
 AND ap.valid_from <= current_date
 AND (ap.valid_to IS NULL OR ap.valid_to >= current_date)
JOIN fsl.arrangement a ON a.arrangement_id = ap.arrangement_id AND a.status = 'OPEN'
WHERE p.party_type = 'PERSON'
GROUP BY p.party_id, p.display_name
HAVING count(DISTINCT a.arrangement_id) > 1
ORDER BY 2;

-- 4) Campaign response rate.
SELECT c.campaign_name,
       count(*) AS targeted,
       count(*) FILTER (WHERE cp.response_code = 'OPENED') AS opened,
       round(100.0 * count(*) FILTER (WHERE cp.response_code = 'OPENED') / count(*), 1) AS response_pct
FROM fsl.campaign c
JOIN fsl.campaign_party cp ON cp.campaign_id = c.campaign_id
GROUP BY 1
ORDER BY 1;

-- 5) Organization ownership roll-up (joint holders and guarantors).
SELECT o.registration_no, p.display_name, ap.party_role, a.arrangement_no, ap.share_pct
FROM fsl.arrangement_party ap
JOIN fsl.arrangement a ON a.arrangement_id = ap.arrangement_id
JOIN fsl.party p ON p.party_id = ap.party_id
LEFT JOIN fsl.organization o ON o.party_id = p.party_id
WHERE a.arrangement_no = '40817810000000000006'
ORDER BY ap.party_role, p.display_name;
