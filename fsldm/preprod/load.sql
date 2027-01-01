-- Run with psql -1 -v ON_ERROR_STOP=1 in a fresh, dedicated database.
\set ON_ERROR_STOP on
SET LOCAL timezone = 'UTC';
SELECT pg_advisory_xact_lock(621027);
DO $$
BEGIN
    IF current_database() <> 'payments_preprod' OR to_regnamespace('fsl') IS NOT NULL THEN
        RAISE EXCEPTION 'Requires an empty payments_preprod database with no fsl schema';
    END IF;
END $$;
\ir ../sql/01_schema.sql
\ir ../synthetic/copy_synthetic.sql

CREATE TABLE fsl.customer (
    party_id bigint PRIMARY KEY REFERENCES fsl.party,
    customer_no text UNIQUE NOT NULL,
    employer_id bigint NOT NULL REFERENCES fsl.organization,
    primary_account_id bigint UNIQUE NOT NULL REFERENCES fsl.arrangement,
    preferred_channel_id bigint NOT NULL REFERENCES fsl.channel,
    monthly_salary numeric(18,2) NOT NULL CHECK (monthly_salary > 0)
);
CREATE TABLE fsl.opening (
    arrangement_id bigint PRIMARY KEY REFERENCES fsl.arrangement,
    opening_balance numeric(18,2) NOT NULL CHECK (opening_balance >= 0)
);
CREATE TABLE fsl.transfer (
    debit_event_id bigint PRIMARY KEY REFERENCES fsl.event,
    credit_event_id bigint UNIQUE NOT NULL REFERENCES fsl.event,
    kind text NOT NULL CHECK (kind IN ('P2P', 'PAYROLL')),
    CHECK (debit_event_id <> credit_event_id)
);
\copy fsl.customer FROM 'data/customer.csv' WITH (FORMAT csv, HEADER MATCH)
\copy fsl.opening FROM 'data/opening.csv' WITH (FORMAT csv, HEADER MATCH)
\copy fsl.transfer FROM 'data/transfer.csv' WITH (FORMAT csv, HEADER MATCH)

-- Source dates predate the first account and the reporting window.
ALTER TABLE fsl.party DISABLE TRIGGER trg_party_updated;
UPDATE fsl.party SET created_at='2023-01-01 00:00+00', updated_at='2023-01-01 00:00+00';
ALTER TABLE fsl.party ENABLE TRIGGER trg_party_updated;
UPDATE fsl.party_location work
SET location_id = office.location_id
FROM fsl.customer c JOIN fsl.party_location office
ON office.party_id = c.employer_id AND office.location_type = 'REGISTERED'
WHERE work.party_id = c.party_id AND work.location_type = 'WORK';

CREATE TABLE fsl.dataset (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    manifest jsonb NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now()
);
\set metadata `cat data/manifest.json`
INSERT INTO fsl.dataset(manifest) VALUES (:'metadata'::jsonb);
CREATE INDEX ix_event_ts ON fsl.event(event_ts);
CREATE INDEX ix_customer_employer ON fsl.customer(employer_id);
\ir reporting.sql
-- The native database owner can update statistics for its own tables.
ANALYZE fsl.party, fsl.organization, fsl.location, fsl.party_location,
        fsl.product, fsl.product_feature, fsl.channel, fsl.campaign,
        fsl.campaign_party, fsl.arrangement, fsl.arrangement_party, fsl.event,
        fsl.customer, fsl.opening, fsl.transfer, fsl.dataset;
\ir validate.sql

-- Native installs provision both roles as an administrator before loading.
-- Calling psql as the database owner then requires no role-creation privileges.
\if :{?reader_precreated}
    \echo Using the pre-created analytics role.
\else
    \set reader_password `cat /run/secrets/reader`
    CREATE ROLE analytics LOGIN PASSWORD :'reader_password';
    \unset reader_password
    ALTER ROLE analytics SET search_path = fsl, public;
    ALTER ROLE analytics SET default_transaction_read_only = on;
\endif
GRANT CONNECT ON DATABASE payments_preprod TO analytics;
GRANT USAGE ON SCHEMA fsl TO analytics;
GRANT SELECT ON ALL TABLES IN SCHEMA fsl TO analytics;
