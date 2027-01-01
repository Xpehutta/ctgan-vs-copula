-- Example analytical queries on the FSL-DM core subset.
\pset pager off

-- 1) Top parties by transaction turnover (last 30 days of seed data)
SELECT p.display_name,
       count(*) AS txns,
       sum(e.amount) AS turnover
FROM fsl.event e
JOIN fsl.party p ON p.party_id = e.party_id
WHERE e.event_type = 'TRANSACTION'
  AND e.direction = 'D'
  AND e.event_ts >= timestamptz '2026-12-01'
GROUP BY p.display_name
ORDER BY turnover DESC;

-- 2) Channel mix per product
SELECT pr.product_name, c.channel_code, count(*) AS txns, sum(e.amount) AS amount
FROM fsl.event e
JOIN fsl.arrangement a ON a.arrangement_id = e.arrangement_id
JOIN fsl.product pr ON pr.product_id = a.product_id
LEFT JOIN fsl.channel c ON c.channel_id = e.channel_id
WHERE e.event_type = 'TRANSACTION'
GROUP BY 1, 2
ORDER BY 1, 2;

-- 3) Customers with more than one active arrangement (joint holders count once)
SELECT p.party_id, p.display_name, count(DISTINCT a.arrangement_id) AS active_arrangements
FROM fsl.party p
JOIN fsl.arrangement_party ap ON ap.party_id = p.party_id AND ap.valid_to IS NULL
JOIN fsl.arrangement a ON a.arrangement_id = ap.arrangement_id AND a.status = 'OPEN'
WHERE p.party_type = 'PERSON'
GROUP BY 1, 2
HAVING count(DISTINCT a.arrangement_id) > 1
ORDER BY 2;

-- 4) Campaign response rate
SELECT c.campaign_name,
       count(*) AS targeted,
       count(*) FILTER (WHERE cp.response_code = 'OPENED') AS opened,
       round(100.0 * count(*) FILTER (WHERE cp.response_code = 'OPENED') / count(*), 1) AS response_pct
FROM fsl.campaign c
JOIN fsl.campaign_party cp ON cp.campaign_id = c.campaign_id
GROUP BY 1
ORDER BY 1;

-- 5) Organization ownership roll-up (who owns what through arrangement_party)
SELECT o.registration_no, p.display_name, ap.party_role, a.arrangement_no, ap.share_pct
FROM fsl.arrangement_party ap
JOIN fsl.arrangement a ON a.arrangement_id = ap.arrangement_id
JOIN fsl.party p ON p.party_id = ap.party_id
LEFT JOIN fsl.organization o ON o.party_id = p.party_id
WHERE a.arrangement_no = '40817810000000000006'
ORDER BY ap.party_role, p.display_name;
