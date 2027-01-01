-- ============================================================================
-- FSL-DM core subset for PostgreSQL
-- A compact implementation of the public FSL-DM (Financial Services Logical
-- Data Model) conceptual model: PARTY, LOCATION, EVENT, ARRANGEMENT, FEATURES,
-- CAMPAIGN, PRODUCT, ORGANIZATION, CHANNEL (3NF, surrogate keys, FKs).
--
-- Scope note: this is a core subset inspired by the public conceptual FSL-DM
-- view, NOT Teradata's licensed 400+ subject-area model.
--
-- Run:  psql -v ON_ERROR_STOP=1 -f sql/01_schema.sql
-- ============================================================================

DROP SCHEMA IF EXISTS fsl CASCADE;
CREATE SCHEMA fsl;

-- ---------------------------------------------------------------------------
-- PARTY — a person or an organisation of interest to the bank (FSL-DM PARTY)
-- ---------------------------------------------------------------------------
CREATE TABLE fsl.party (
    party_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    party_type    text NOT NULL CHECK (party_type IN ('PERSON', 'ORGANIZATION')),
    display_name  text NOT NULL,
    birth_date    date,
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    CHECK (party_type <> 'PERSON' OR birth_date IS NULL OR birth_date > date '1900-01-01')
);
COMMENT ON TABLE  fsl.party IS 'Party: person or organisation of interest (FSL-DM PARTY).';
COMMENT ON COLUMN fsl.party.party_type IS 'PERSON | ORGANIZATION';

CREATE OR REPLACE FUNCTION fsl.set_updated_at() RETURNS trigger AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_party_updated
    BEFORE UPDATE ON fsl.party
    FOR EACH ROW EXECUTE FUNCTION fsl.set_updated_at();

-- ---------------------------------------------------------------------------
-- ORGANIZATION — subtype of PARTY (legal form, industry, registration no)
-- ---------------------------------------------------------------------------
CREATE TABLE fsl.organization (
    party_id        bigint PRIMARY KEY REFERENCES fsl.party(party_id) ON DELETE CASCADE,
    legal_form      text,
    industry_code   text,
    registration_no text UNIQUE,
    parent_party_id bigint REFERENCES fsl.organization(party_id)
);
COMMENT ON TABLE fsl.organization IS 'Organization subtype of PARTY (FSL-DM ORGANIZATION).';

-- ---------------------------------------------------------------------------
-- LOCATION — geographic address (FSL-DM LOCATION)
-- ---------------------------------------------------------------------------
CREATE TABLE fsl.location (
    location_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    country_code   char(2) NOT NULL,
    region         text,
    city           text,
    street_address text,
    postal_code    text,
    latitude       numeric(9, 6),
    longitude      numeric(9, 6)
);
COMMENT ON TABLE fsl.location IS 'Geographic location/address (FSL-DM LOCATION).';

-- PARTY <-> LOCATION, many-to-many with role and validity period
CREATE TABLE fsl.party_location (
    party_location_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    party_id          bigint NOT NULL REFERENCES fsl.party(party_id) ON DELETE CASCADE,
    location_id       bigint NOT NULL REFERENCES fsl.location(location_id),
    location_type     text NOT NULL CHECK (location_type IN ('HOME', 'WORK', 'REGISTERED', 'MAILING')),
    is_primary        boolean NOT NULL DEFAULT false,
    valid_from        date NOT NULL DEFAULT current_date,
    valid_to          date,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    UNIQUE (party_id, location_type, valid_from)
);
COMMENT ON TABLE fsl.party_location IS 'Party-to-location role with validity (SCD-like).';

-- ---------------------------------------------------------------------------
-- PRODUCT — product catalogue (FSL-DM PRODUCT)
-- ---------------------------------------------------------------------------
CREATE TABLE fsl.product (
    product_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_code text NOT NULL UNIQUE,
    product_name text NOT NULL,
    product_type text NOT NULL CHECK (product_type IN ('ACCOUNT', 'CARD', 'LOAN', 'DEPOSIT', 'INSURANCE')),
    currency     char(3) NOT NULL DEFAULT 'RUB',
    is_active    boolean NOT NULL DEFAULT true
);
COMMENT ON TABLE fsl.product IS 'Product catalogue entry (FSL-DM PRODUCT).';

-- FEATURES — product features/attributes with validity (FSL-DM FEATURES)
CREATE TABLE fsl.product_feature (
    feature_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id    bigint NOT NULL REFERENCES fsl.product(product_id) ON DELETE CASCADE,
    feature_code  text NOT NULL,
    feature_value text,
    valid_from    date NOT NULL DEFAULT current_date,
    valid_to      date,
    UNIQUE (product_id, feature_code, valid_from),
    CHECK (valid_to IS NULL OR valid_to > valid_from)
);
COMMENT ON TABLE fsl.product_feature IS 'Product features (FSL-DM FEATURES).';

-- ---------------------------------------------------------------------------
-- CHANNEL — channel through which a party or event interacts (ATM, kiosk, ...)
-- ---------------------------------------------------------------------------
CREATE TABLE fsl.channel (
    channel_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    channel_code text NOT NULL UNIQUE,
    channel_name text NOT NULL
);
COMMENT ON TABLE fsl.channel IS 'Interaction channel (FSL-DM CHANNEL).';

-- ---------------------------------------------------------------------------
-- CAMPAIGN — marketing campaign; campaign_member links parties to campaigns
-- ---------------------------------------------------------------------------
CREATE TABLE fsl.campaign (
    campaign_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    campaign_code text NOT NULL UNIQUE,
    campaign_name text NOT NULL,
    channel_id    bigint REFERENCES fsl.channel(channel_id),
    start_date    date NOT NULL,
    end_date      date,
    CHECK (end_date IS NULL OR end_date >= start_date)
);
COMMENT ON TABLE fsl.campaign IS 'Marketing campaign (FSL-DM CAMPAIGN).';

CREATE TABLE fsl.campaign_party (
    campaign_id   bigint NOT NULL REFERENCES fsl.campaign(campaign_id) ON DELETE CASCADE,
    party_id      bigint NOT NULL REFERENCES fsl.party(party_id) ON DELETE CASCADE,
    response_code text,
    responded_at  timestamptz,
    PRIMARY KEY (campaign_id, party_id)
);

-- ---------------------------------------------------------------------------
-- ARRANGEMENT — account / contract (FSL-DM ARRANGEMENT "Accounts, etc.")
-- ---------------------------------------------------------------------------
CREATE TABLE fsl.arrangement (
    arrangement_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    arrangement_no text NOT NULL UNIQUE,
    product_id     bigint NOT NULL REFERENCES fsl.product(product_id),
    currency       char(3) NOT NULL DEFAULT 'RUB',
    status         text NOT NULL CHECK (status IN ('OPEN', 'CLOSED', 'BLOCKED', 'PENDING')),
    opened_on      date NOT NULL DEFAULT current_date,
    closed_on      date,
    CHECK (closed_on IS NULL OR closed_on >= opened_on)
);
COMMENT ON TABLE fsl.arrangement IS 'Account/contract arrangement (FSL-DM ARRANGEMENT).';

-- ARRANGEMENT <-> PARTY roles with validity and ownership share
CREATE TABLE fsl.arrangement_party (
    arrangement_party_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    arrangement_id      bigint NOT NULL REFERENCES fsl.arrangement(arrangement_id) ON DELETE CASCADE,
    party_id            bigint NOT NULL REFERENCES fsl.party(party_id),
    party_role          text NOT NULL CHECK (party_role IN ('OWNER', 'CO_HOLDER', 'BENEFICIARY', 'GUARANTOR')),
    share_pct           numeric(5, 2) CHECK (share_pct IS NULL OR (share_pct >= 0 AND share_pct <= 100)),
    valid_from          date NOT NULL DEFAULT current_date,
    valid_to            date,
    CHECK (valid_to IS NULL OR valid_to > valid_from),
    UNIQUE (arrangement_id, party_id, party_role, valid_from)
);
COMMENT ON TABLE fsl.arrangement_party IS 'Party roles on an arrangement with validity.';

-- ---------------------------------------------------------------------------
-- EVENT — transactions and contacts (FSL-DM EVENT "Contact/TXN, etc.")
-- ---------------------------------------------------------------------------
CREATE TABLE fsl.event (
    event_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_type     text NOT NULL CHECK (event_type IN ('TRANSACTION', 'CONTACT')),
    event_ts       timestamptz NOT NULL DEFAULT now(),
    arrangement_id bigint REFERENCES fsl.arrangement(arrangement_id),
    party_id       bigint REFERENCES fsl.party(party_id),
    channel_id     bigint REFERENCES fsl.channel(channel_id),
    amount         numeric(18, 2) CHECK (amount IS NULL OR amount > 0),
    currency       char(3),
    direction      char(1) CHECK (direction IS NULL OR direction IN ('D', 'C')),
    description    text,
    CHECK (event_type <> 'TRANSACTION' OR (amount IS NOT NULL AND currency IS NOT NULL))
);
COMMENT ON TABLE fsl.event IS 'Transaction or contact event (FSL-DM EVENT).';

-- ---------------------------------------------------------------------------
-- Indexes for the common access paths
-- ---------------------------------------------------------------------------
CREATE INDEX ix_event_arrangement_ts ON fsl.event (arrangement_id, event_ts DESC);
CREATE INDEX ix_event_party_ts       ON fsl.event (party_id, event_ts DESC);
CREATE INDEX ix_event_channel_ts     ON fsl.event (channel_id, event_ts DESC);
CREATE INDEX ix_arrp_party           ON fsl.arrangement_party (party_id);
CREATE INDEX ix_party_location_party ON fsl.party_location (party_id);

-- ---------------------------------------------------------------------------
-- Convenience views
-- ---------------------------------------------------------------------------
CREATE VIEW fsl.v_arrangement_party AS
SELECT a.arrangement_id, a.arrangement_no, p.product_name, a.status,
       a.currency, a.opened_on, a.closed_on,
       ap.party_id, pr.party_type, pr.display_name, ap.party_role, ap.share_pct
FROM fsl.arrangement a
JOIN fsl.product p ON p.product_id = a.product_id
JOIN fsl.arrangement_party ap ON ap.arrangement_id = a.arrangement_id
JOIN fsl.party pr ON pr.party_id = ap.party_id;

-- Roll-up per party. Arrangement roles and events are aggregated in separate
-- CTEs before joining: joining both detail sets to party in one query would
-- multiply event rows by the number of arrangements (fan-out).
-- Roles are counted on the reporting date (current_date); totals are kept per
-- currency, never summed across currencies.
CREATE VIEW fsl.v_party_360 AS
WITH active_roles AS (
    SELECT ap.party_id, ap.arrangement_id
    FROM fsl.arrangement_party ap
    WHERE ap.valid_from <= current_date
      AND (ap.valid_to IS NULL OR ap.valid_to >= current_date)
),
arr AS (
    SELECT party_id, count(DISTINCT arrangement_id) AS arrangement_count
    FROM active_roles
    GROUP BY party_id
),
ev AS (
    SELECT party_id,
           count(*) AS event_count,
           count(*) FILTER (WHERE event_type = 'TRANSACTION') AS transaction_count
    FROM fsl.event
    WHERE party_id IS NOT NULL
    GROUP BY party_id
),
tx AS (
    SELECT party_id, currency,
           coalesce(sum(amount) FILTER (WHERE direction = 'D'), 0) AS debit,
           coalesce(sum(amount) FILTER (WHERE direction = 'C'), 0) AS credit
    FROM fsl.event
    WHERE event_type = 'TRANSACTION' AND party_id IS NOT NULL
    GROUP BY party_id, currency
),
tx_by_ccy AS (
    SELECT party_id,
           jsonb_object_agg(currency, debit)  AS debit_by_currency,
           jsonb_object_agg(currency, credit) AS credit_by_currency
    FROM tx
    GROUP BY party_id
)
SELECT pr.party_id, pr.party_type, pr.display_name,
       coalesce(arr.arrangement_count, 0) AS arrangement_count,
       coalesce(ev.event_count, 0)        AS event_count,
       coalesce(ev.transaction_count, 0)  AS transaction_count,
       coalesce(tx_by_ccy.debit_by_currency, '{}'::jsonb)  AS debit_by_currency,
       coalesce(tx_by_ccy.credit_by_currency, '{}'::jsonb) AS credit_by_currency
FROM fsl.party pr
LEFT JOIN arr       ON arr.party_id = pr.party_id
LEFT JOIN ev        ON ev.party_id = pr.party_id
LEFT JOIN tx_by_ccy ON tx_by_ccy.party_id = pr.party_id;

CREATE VIEW fsl.v_daily_transactions AS
SELECT date_trunc('day', e.event_ts)::date AS event_date,
       c.channel_code,
       e.currency,
       e.direction,
       count(*)      AS transaction_count,
       sum(e.amount) AS transaction_amount
FROM fsl.event e
LEFT JOIN fsl.channel c ON c.channel_id = e.channel_id
WHERE e.event_type = 'TRANSACTION'
GROUP BY 1, 2, 3, 4;
