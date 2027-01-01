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

CREATE VIEW fsl.v_party_360 AS
SELECT pr.party_id, pr.party_type, pr.display_name,
       count(DISTINCT a.arrangement_id) AS arrangement_count,
       count(e.event_id)                AS event_count,
       coalesce(sum(e.amount) FILTER (WHERE e.event_type = 'TRANSACTION'), 0) AS transaction_amount
FROM fsl.party pr
LEFT JOIN fsl.arrangement_party ap ON ap.party_id = pr.party_id AND ap.valid_to IS NULL
LEFT JOIN fsl.arrangement a        ON a.arrangement_id = ap.arrangement_id
LEFT JOIN fsl.event e              ON e.party_id = pr.party_id
GROUP BY pr.party_id, pr.party_type, pr.display_name;

CREATE VIEW fsl.v_daily_transactions AS
SELECT date_trunc('day', e.event_ts)::date AS event_date,
       c.channel_code,
       e.direction,
       count(*)          AS transaction_count,
       sum(e.amount)     AS transaction_amount
FROM fsl.event e
LEFT JOIN fsl.channel c ON c.channel_id = e.channel_id
WHERE e.event_type = 'TRANSACTION'
GROUP BY 1, 2, 3;
