# FSL-DM core model on PostgreSQL (Docker)

A working PostgreSQL implementation of the public **FSL-DM** (Financial Services
Logical Data Model) conceptual model — PARTY, LOCATION, EVENT, ARRANGEMENT,
FEATURES, CAMPAIGN, PRODUCT, CHANNEL, ORGANIZATION — packaged as a Docker image
and compose stack.

> **Scope note.** Teradata's real FS-LDM/FSDM is a licensed product with 400+
> subject areas; this is a compact, open core subset built from the public
> conceptual description (party-centric, 3NF, one fact in one place). It is a
> teaching/demo model, not a copy of the licensed one.

## Reporting database

For a persistent database with 1,000 retail customers, 50 employers, linked
transfers and 12 months of account balances, use the
[analytics setup](preprod/README.md). It runs separately from the small demo
and the standalone CSV example below.

## Contents

| Path | What it is |
|---|---|
| `Dockerfile` | `postgres:18-alpine` + schema, seed and smoke test baked into `/docker-entrypoint-initdb.d` |
| `docker-compose.yml` | `db` service (healthcheck, named volume, port 5433) + `smoke` one-shot test profile |
| `sql/01_schema.sql` | Schema `fsl`: 12 tables, CHECKs, FKs, trigger, indexes, 3 views |
| `sql/02_seed.sql` | Fake demo data (5 parties, 6 arrangements, 10 events, ...) |
| `sql/03_queries.sql` | Example analytical queries |
| `sql/04_smoke_test.sql` | SQL assertions (counts, share sum, rejected bad row) |
| `er_diagram.png` | ER diagram of the implemented subset |
| `Makefile` | `up`, `psql`, `test`, `down`, `reset` shortcuts |
| `synthetic/generate_synthetic.py` | Full-schema data with fixed per-channel lognormal parameters |
| `synthetic/load_synthetic.sql` | Replaces and validates the data in one transaction (identities assigned in file order) |
| `synthetic/validate_synthetic.sql` | Invariant checks (transaction fields, OWNER share sums, validity periods, campaign dates, …) |
| `synthetic/generation_report.json` | Counts, quality-gate metrics vs independent true-law sample, per-file SHA256 |

## Synthetic data for the full schema

The generator uses the benchmark's known data-generating law. Channel probabilities
are fixed at WEB 55%, APP 30% and POS 15%. Amounts follow
`LogNormal(ln(base), 0.9)` with bases of 60, 25 and 400 RUB respectively.
They are rounded to kopecks and clipped at 0.01. USD amounts are scaled by 1/80.
The benchmark's fitted lognormal estimates its parameters from training data.
This fixture uses no training data. Its quality gate checks RUB transactions
against an independent draw from the same fixed distribution.

The generator requires only NumPy and the Python standard library. Names and
addresses are fictional. Use positive counts for persons, locations, arrangements
and events. Zero organizations are supported. Campaign responses are capped at
eight per person, one per campaign. Small samples with missing channel data
report unavailable metrics as `null` and fail the quality gate.

```bash
cd fsldm/synthetic
~/opt/ctgan-venv/bin/python generate_synthetic.py \
    --persons 1200 --orgs 150 --locations 300 --arrangements 2500 --events 60000 \
    --seed 42 --out data

# fresh database: schema first, then load from this directory (`\copy` uses data/)
createdb fsldm_synth
psql -d fsldm_synth -v ON_ERROR_STOP=1 -f ../sql/01_schema.sql
psql -d fsldm_synth -v ON_ERROR_STOP=1 -f load_synthetic.sql
```

To reload an existing synthetic database, run only the loader after generation.
**The schema script drops the entire `fsl` schema.** The loader replaces all
12 tables and runs `validate_synthetic.sql` before committing. A failed import
or validation rolls back the replacement, including identity sequences.

With seed 42 and the defaults, PostgreSQL 18.7 loaded 1,350 parties, 300 locations,
1,720 party-location roles, 8 products, 16 features, 6 channels, 8 campaigns,
300 responses, 2,500 arrangements, 2,853 arrangement-party roles and 60,000
events. Of 55,200 transactions, 53,146 were in RUB. The RUB sample passed with
KS 0.00952, channel TV 0.00188 and mean drifts of WEB −0.04%, APP +0.55% and
POS −3.18%. Rounded amounts matched the reference in 76.44% of cases, compared
with 76.08% for two independent draws. All ownership shares summed to 100% per
arrangement. The `v_party_360` debit total and raw debit events both yielded
6,357,054.46 RUB.

The generated `data/` CSVs are gitignored and reproducible from the seed; the
report with counts, metrics and SHA256 checksums is committed.

## Quick start with Docker Compose

From the repository root, run the following commands for the small demo dataset.

```bash
cd fsldm
docker compose up -d --build        # builds fsldm-postgres:18 and starts it
# wait until healthy (~5 s); init runs 01_schema -> 02_seed -> 04_smoke_test
docker compose run --rm smoke       # explicit verification, exits 0 on pass
docker compose exec db psql -U fsldm -d fsldm
```

Connection from the host:

```bash
psql "postgresql://fsldm:fsldm@localhost:5433/fsldm" -c '\dt fsl.*'
```

Override defaults with environment variables: `FSLDM_PORT` (default 5433),
`FSLDM_PASSWORD` (default `fsldm`).

```bash
make up       # docker compose up -d --build
make test     # docker compose run --rm smoke
make psql     # interactive psql inside the container
make down     # stop
make reset    # stop and delete the volume (next up re-inits)
```

## Model

```mermaid
erDiagram
    PARTY ||--o| ORGANIZATION : "subtype"
    PARTY ||--o{ PARTY_LOCATION : "lives/works at"
    LOCATION ||--o{ PARTY_LOCATION : "address of"
    PARTY ||--o{ ARRANGEMENT_PARTY : "holds role"
    ARRANGEMENT ||--o{ ARRANGEMENT_PARTY : "has party"
    ARRANGEMENT }o--|| PRODUCT : "instance of"
    PRODUCT ||--o{ PRODUCT_FEATURE : "features"
    PARTY ||--o{ EVENT : "performs"
    ARRANGEMENT ||--o{ EVENT : "booked on"
    CHANNEL ||--o{ EVENT : "via"
    CHANNEL ||--o{ CAMPAIGN : "runs on"
    CAMPAIGN ||--o{ CAMPAIGN_PARTY : "targets"
    PARTY ||--o{ CAMPAIGN_PARTY : "responds"
```

| Table | FSL-DM entity | Key columns |
|---|---|---|
| `fsl.party` | PARTY | `party_id`, `party_type` (PERSON/ORGANIZATION), `display_name`, `birth_date` |
| `fsl.organization` | ORGANIZATION | PK/FK `party_id`, `legal_form`, `industry_code`, `registration_no`, `parent_party_id` |
| `fsl.location` | LOCATION | `location_id`, `country_code`, `region`, `city`, `street_address`, `postal_code` |
| `fsl.party_location` | PARTY–LOCATION role | `party_id`, `location_id`, `location_type`, `is_primary`, validity |
| `fsl.product` | PRODUCT | `product_code`, `product_name`, `product_type`, `currency` |
| `fsl.product_feature` | FEATURES | `product_id`, `feature_code`, `feature_value`, validity |
| `fsl.channel` | CHANNEL | `channel_code`, `channel_name` (ATM/BRANCH/WEB/APP/KIOSK) |
| `fsl.campaign` | CAMPAIGN | `campaign_code`, `channel_id`, `start_date`, `end_date` |
| `fsl.campaign_party` | CAMPAIGN response | (`campaign_id`, `party_id`), `response_code`, `responded_at` |
| `fsl.arrangement` | ARRANGEMENT | `arrangement_no`, `product_id`, `status`, `opened_on`, `closed_on` |
| `fsl.arrangement_party` | ARRANGEMENT–PARTY role | `party_role` (OWNER/CO_HOLDER/BENEFICIARY/GUARANTOR), `share_pct` (0..100), validity |
| `fsl.event` | EVENT (contact/txn) | `event_type` (TRANSACTION/CONTACT), `event_ts`, FKs, `amount`, `direction` (D/C) |

Design rules embodied in the DDL:

- **Party-centric.** Every customer-facing fact hangs off `party`; organisations
  are a subtype of `party` (`organization.party_id` is PK and FK).
- **Role entities with validity.** `party_location`, `arrangement_party` and
  `product_feature` carry `valid_from`/`valid_to` — slow-changing roles, not
  overwritten columns.
- **One fact in one place.** Transactions and contacts are one `event` table;
  balances/status are never copied into `party`.
- **Integrity in the database.** CHECK constraints enforce type domains, positive
  amounts, valid date ranges, share 0–100; UNIQUE on business keys; FKs with
  explicit delete behaviour; `updated_at` maintained by trigger.

## Views

- `fsl.v_arrangement_party` — arrangements with product name and holder roles.
- `fsl.v_party_360` — per-party roll-up built without fan-out: arrangement count on the reporting date, event/transaction counts, and debit/credit totals **per currency** (jsonb maps).
- `fsl.v_daily_transactions` — daily txn count/amount by channel, direction and currency.

## What the smoke test verifies

- 12 base tables and 3 views exist in schema `fsl`.
- Seed row counts: 5 parties, 6 arrangements, 10 events.
- `v_party_360` returns one row per party; Ivan Petrov (2 arrangements, 5 events, 4 transactions) shows debit 12,050.00 / credit 15,000.00 RUB — not the 54,100 doubled total from a fan-out join.
- Sum of per-party debits equals the raw transaction sum (98,350.00 RUB) — no double counting.
- Party with no events shows zero counts and empty currency maps.
- Joint owners of `40817810000000000006` hold exactly 100% (60 + 40), asserted as `numeric` so fractional shares cannot round away.
- A `TRANSACTION` event without `amount` is rejected by a CHECK constraint.
- Assertions use `IS DISTINCT FROM` (and a numeric `v_share`), so a missing currency key or NULL cannot pass silently.

Expected last line:

```
NOTICE:  FSL-DM smoke test PASSED: 12 tables, 3 views, 5 parties, 6 arrangements, 10 events, debit total 98350.00
```

## Without Docker

The same SQL runs on any PostgreSQL 15+:

```bash
createdb fsldm
psql -d fsldm -v ON_ERROR_STOP=1 -f sql/01_schema.sql
psql -d fsldm -v ON_ERROR_STOP=1 -f sql/02_seed.sql
psql -d fsldm -v ON_ERROR_STOP=1 -f sql/04_smoke_test.sql
psql -d fsldm -f sql/03_queries.sql
```

Verified locally on PostgreSQL 18.7 as a non-superuser role `fsldm_test`
(owner of the database): schema, seed and smoke test all pass.
