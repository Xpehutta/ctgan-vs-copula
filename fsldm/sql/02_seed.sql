-- ============================================================================
-- FSL-DM demo seed data (fake customers/products/accounts/transactions)
-- Run:  psql -v ON_ERROR_STOP=1 -f sql/02_seed.sql
-- ============================================================================

INSERT INTO fsl.party (party_id, party_type, display_name, birth_date) OVERRIDING SYSTEM VALUE VALUES
    (1, 'PERSON',       'Ivan Petrov',      date '1985-04-12'),
    (2, 'PERSON',       'Anna Petrova',     date '1987-09-03'),
    (3, 'PERSON',       'Sergey Kuznetsov',  date '1978-01-25'),
    (4, 'ORGANIZATION', 'Romashka LLC',      NULL),
    (5, 'ORGANIZATION', 'Vasilek JSC',       NULL);

INSERT INTO fsl.organization (party_id, legal_form, industry_code, registration_no, parent_party_id) VALUES
    (4, 'LLC',   '46.90', 'ОГРН 1027700132195', NULL),
    (5, 'JSC',   '64.19', 'ОГРН 1027700132196', NULL);

INSERT INTO fsl.location (location_id, country_code, region, city, street_address, postal_code) OVERRIDING SYSTEM VALUE VALUES
    (1, 'RU', 'Moscow',          'Moscow',         'Tverskaya 1',       '125009'),
    (2, 'RU', 'Moscow region',   'Khimki',         'Lenina 10',         '141400'),
    (3, 'RU', 'Saint-Petersburg','Saint-Petersburg','Nevsky 20',        '191025');

INSERT INTO fsl.party_location (party_id, location_id, location_type, is_primary, valid_from) VALUES
    (1, 1, 'HOME',           true,  date '2020-01-01'),
    (1, 2, 'WORK',           false, date '2020-01-01'),
    (2, 1, 'HOME',           true,  date '2020-01-01'),
    (3, 3, 'HOME',           true,  date '2019-06-01'),
    (4, 3, 'REGISTERED',     true,  date '2020-01-01'),
    (5, 1, 'REGISTERED',     true,  date '2020-01-01');

INSERT INTO fsl.product (product_id, product_code, product_name, product_type, currency) OVERRIDING SYSTEM VALUE VALUES
    (1, 'CUR_ACC',    'Current account',           'ACCOUNT', 'RUB'),
    (2, 'DEBIT_CARD', 'Debit card',                'CARD',    'RUB'),
    (3, 'CONSUMER_LOAN', 'Consumer loan',          'LOAN',    'RUB'),
    (4, 'TERM_DEPOSIT', 'Term deposit',            'DEPOSIT', 'RUB'),
    (5, 'FX_ACCOUNT', 'Foreign currency account',  'ACCOUNT', 'USD');

INSERT INTO fsl.product_feature (product_id, feature_code, feature_value, valid_from) VALUES
    (1, 'OVERDRAFT',      'true',  date '2020-01-01'),
    (1, 'INTEREST_RATE',  '0.0',   date '2020-01-01'),
    (2, 'OVERDRAFT',      'false', date '2020-01-01'),
    (2, 'INTEREST_RATE',  '0.0',   date '2020-01-01'),
    (3, 'INTEREST_RATE',  '0.175', date '2020-01-01'),
    (4, 'INTEREST_RATE',  '0.14',  date '2020-01-01');

INSERT INTO fsl.channel (channel_id, channel_code, channel_name) OVERRIDING SYSTEM VALUE VALUES
    (1, 'ATM',    'ATM'),
    (2, 'BRANCH', 'Branch'),
    (3, 'WEB',    'Online banking'),
    (4, 'APP',    'Mobile app'),
    (5, 'KIOSK',  'Kiosk');

INSERT INTO fsl.campaign (campaign_id, campaign_code, campaign_name, channel_id, start_date, end_date) OVERRIDING SYSTEM VALUE VALUES
    (1, 'CAMP_2026_01', 'Deposit summer offer', 3, date '2026-06-01', date '2026-08-31'),
    (2, 'CAMP_2026_02', 'Card cashback',        4, date '2026-09-01', date '2026-12-31');

INSERT INTO fsl.campaign_party (campaign_id, party_id, response_code, responded_at) VALUES
    (1, 1, 'OPENED', timestamptz '2026-06-15 10:00:00+03'),
    (1, 2, 'CLICK',  timestamptz '2026-06-20 12:30:00+03'),
    (2, 3, 'OPENED', timestamptz '2026-09-10 09:15:00+03');

INSERT INTO fsl.arrangement (arrangement_id, arrangement_no, product_id, currency, status, opened_on) OVERRIDING SYSTEM VALUE VALUES
    (1, '40817810000000000001', 1, 'RUB', 'OPEN', date '2020-02-01'),
    (2, '40817810000000000002', 1, 'RUB', 'OPEN', date '2021-05-15'),
    (3, '40817810000000000003', 2, 'RUB', 'OPEN', date '2022-03-10'),
    (4, '45507810000000000004', 3, 'RUB', 'OPEN', date '2025-11-20'),
    (5, '42307810000000000005', 4, 'RUB', 'CLOSED', date '2024-01-10'),
    (6, '40817810000000000006', 1, 'RUB', 'OPEN', date '2023-07-01');

UPDATE fsl.arrangement SET closed_on = date '2025-12-31' WHERE arrangement_id = 5;

INSERT INTO fsl.arrangement_party (arrangement_id, party_id, party_role, share_pct, valid_from) VALUES
    (1, 1, 'OWNER',     100.00, date '2020-02-01'),
    (2, 2, 'OWNER',     100.00, date '2021-05-15'),
    (3, 1, 'OWNER',     100.00, date '2022-03-10'),
    (4, 3, 'OWNER',     100.00, date '2025-11-20'),
    (5, 2, 'OWNER',     100.00, date '2024-01-10'),
    (6, 4, 'OWNER',      60.00, date '2023-07-01'),
    (6, 5, 'OWNER',      40.00, date '2023-07-01'),
    (6, 5, 'GUARANTOR',  NULL,  date '2023-07-01');

INSERT INTO fsl.event (event_type, event_ts, arrangement_id, party_id, channel_id, amount, currency, direction, description) VALUES
    ('TRANSACTION', timestamptz '2026-12-01 09:15:00+03', 1, 1, 4,  5200.00, 'RUB', 'D', 'Groceries'),
    ('TRANSACTION', timestamptz '2026-12-01 18:40:00+03', 1, 1, 1, 15000.00, 'RUB', 'C', 'Salary transfer'),
    ('TRANSACTION', timestamptz '2026-12-02 11:05:00+03', 1, 1, 2,  2000.00, 'RUB', 'D', 'Utilities'),
    ('TRANSACTION', timestamptz '2026-12-02 14:20:00+03', 2, 2, 4,  7300.00, 'RUB', 'D', 'Online purchase'),
    ('TRANSACTION', timestamptz '2026-12-03 10:00:00+03', 3, 1, 4,  4850.00, 'RUB', 'D', 'Restaurant'),
    ('TRANSACTION', timestamptz '2026-12-03 16:30:00+03', 6, 4, 3, 95000.00, 'RUB', 'C', 'Invoice payment from Vasilek JSC'),
    ('TRANSACTION', timestamptz '2026-12-04 08:50:00+03', 6, 4, 3, 54000.00, 'RUB', 'D', 'Invoice payment to Romashka LLC'),
    ('TRANSACTION', timestamptz '2026-12-05 19:00:00+03', 4, 3, 4, 25000.00, 'RUB', 'D', 'Loan payment'),
    ('CONTACT',     timestamptz '2026-12-05 13:20:00+03', NULL, 2, 5, NULL, NULL, NULL, 'Kiosk: card application'),
    ('CONTACT',     timestamptz '2026-12-06 09:00:00+03', 1, 1, 3, NULL, NULL, NULL, 'Online: address change');

-- reset identity sequences after explicit keys
SELECT setval(pg_get_serial_sequence('fsl.party','party_id'), (SELECT max(party_id) FROM fsl.party));
SELECT setval(pg_get_serial_sequence('fsl.location','location_id'), (SELECT max(location_id) FROM fsl.location));
SELECT setval(pg_get_serial_sequence('fsl.product','product_id'), (SELECT max(product_id) FROM fsl.product));
SELECT setval(pg_get_serial_sequence('fsl.channel','channel_id'), (SELECT max(channel_id) FROM fsl.channel));
SELECT setval(pg_get_serial_sequence('fsl.campaign','campaign_id'), (SELECT max(campaign_id) FROM fsl.campaign));
SELECT setval(pg_get_serial_sequence('fsl.arrangement','arrangement_id'), (SELECT max(arrangement_id) FROM fsl.arrangement));
