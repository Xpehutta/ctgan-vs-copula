# FSL-DM core model on PostgreSQL (Docker)

A working PostgreSQL implementation of the public **FSL-DM** (Financial Services
Logical Data Model) conceptual model — PARTY, LOCATION, EVENT, ARRANGEMENT,
FEATURES, CAMPAIGN, PRODUCT, CHANNEL, ORGANIZATION — packaged as a Docker image
and compose stack.

> **Scope note.** Teradata's real FS-LDM/FSDM is a licensed product with 400+
> subject areas; this is a compact, open core subset built from the public
> conceptual description (party-centric, 3NF, one fact in one place). It is a
> teaching/demo model, not a copy of the licensed one.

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
| `synthetic/generate_synthetic.py` | Synthetic data for the full FSL-DM schema using the benchmark's chosen generator (per-channel lognormal; WEB 55% / APP 30% / POS 15%) |
| `synthetic/load_synthetic.sql` | Truncate + `\copy` loader for the generated CSVs (identity ids assigned in file order) |
| `synthetic/validate_synthetic.sql` | Invariant checks (transaction fields, OWNER share sums, validity periods, campaign dates, …) |
| `synthetic/generation_report.json` | Counts, quality-gate metrics vs independent true-law sample, per-file SHA256 |

## Quick start

## Synthetic data for the full schema

The generator uses the winning mechanism from the 150-run benchmark
(`scripts/benchmark_summary.md`): channel mix WEB 55% / APP 30% / POS 15%,
amount | channel ~ LogNormal(ln(base), 0.9) with base WEB=60, APP=25, POS=400 RUB,
rounded to kopecks and clipped at 0.01; USD arrangements use the same law / 80.
All names/addresses are templated fakes; the output is deterministic for a seed.
PYTHONPATH is not needed — only NumPy and the standard library.

```bash
cd fsldm/synthetic
~/opt/ctgan-venv/bin/python generate_synthetic.py \
    --persons 1200 --orgs 150 --locations 300 --arrangements 2500 --events 60000 \
    --seed 42 --out data

# fresh database: schema first, then load from this directory (`\copy` uses data/)
createdb fsldm_synth
psql -d fsldm_synth -v ON_ERROR_STOP=1 -f ../sql/01_schema.sql
psql -d fsldm_synth -v ON_ERROR_STOP=1 -f load_synthetic.sql
psql -d fsldm_synth -v ON_ERROR_STOP=1 -f validate_synthetic.sql
```

Verified load (seed 42, defaults): 1,350 parties (1,200 persons + 150 organizations),
300 locations, 1,720 party-location roles, 8 products, 16 features, 6 channels,
8 campaigns, 300 campaign responses, 2,500 arrangements, 2,852 arrangement-party
roles, 60,000 events (55,200 transactions; 53,139 RUB transactions). Database size
26 MB. Quality gate vs an independent true-law sample of the same size: KS 0.0093,
TV(channel) 0.0018, drift WEB +0.3% / APP −1.3% / POS −0.85% → PASS. Exact-match
share 76.4% vs 76.4% for two independent samples of this size (cent rounding at
n=53k) — no excess copying. Invariants: 0 invalid transactions, OWNER shares sum
to 100% for every arrangement, no validity-period or campaign-date violations;
`v_party_360` debit total equals the raw debit-event total (6,315,785.16 RUB).

The generated `data/` CSVs are gitignored and reproducible from the seed; the
report with counts, metrics and SHA256 checksums is committed.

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
