# Linked payment data for reporting

A local PostgreSQL 18 database for testing analytics across customers, employers,
products, accounts, transfers and monthly balances. The default snapshot covers
January through December 2026 in UTC. All data is simulated.

## Install on another server

For a new Ubuntu 24.04 server, follow the [seven-step implementation checklist](IMPLEMENTATION.md) to reproduce the Docker deployment.

For the alternative installation paths, see the [Linux installation guide](LINUX.md). It covers transferring the
kit, installing dependencies, deploying with [Docker](DOCKER.md) or
[native PostgreSQL](POSTGRESQL.md), and checking the resulting balances.
The commands below assume the Docker deployment.

## Connect

| Setting | Value |
|---|---|
| Host and port | `127.0.0.1` and `55432` |
| Database and schema | `payments_preprod` and `fsl` |
| Read-only login | `analytics` |
| Password file | `fsldm/preprod/.local/reader` on the host |
| First dataset for your BI tool | `fsl.v_monthly_kpi` |

For a new installation, start Docker Desktop and install Python 3 and NumPy.
From the repository root, run the following commands. Initialization creates
random local credentials, starts a dedicated Compose project, generates CSVs
and loads the database in a single transaction. Running it again preserves an
existing snapshot.

```bash
cd fsldm/preprod
./manage.sh init
./manage.sh check
./manage.sh query < examples.sql
```

For a first chart, plot month against closing balance, filtered to one currency.

```sql
SELECT month, active_customers, payroll, household, purchases,
       net_flow, closing_balance
FROM fsl.v_monthly_kpi
WHERE currency = 'RUB'
ORDER BY month;
```

## Choosing a view

| View | One row per | Use |
|---|---|---|
| `fsl.v_monthly_kpi` | Month and currency | Retail deposits, cash flows and spending trends |
| `fsl.v_customer_monthly` | Customer, month and currency | Income, expenses, balance changes and segments |
| `fsl.v_monthly_balance` | Funded account and month | Reconcile every account, including quiet months and employers |
| `fsl.v_statement` | Posted debit or credit | Audit the running balance, ordered by `event_ts, event_id` |
| `fsl.v_transfers` | Internal payment | Trace the sender, recipient and two event IDs |

The [example queries](examples.sql) trace a customer through their employer,
payroll transfers, primary account and monthly statement. Use stable IDs or
`customer_no` when joining. Fictional display names can repeat.

**Avoid double counting.** The two legs of a transfer are separate events.
Count transfers with `v_transfers`. The retail views count each account once,
under the majority owner, and exclude employer accounts. Opening and closing
balances are snapshots. Sum them across accounts at the same date, never
across months or currencies. In each currency the closing balance equals
opening balance plus credits minus debits.

## What the default generator creates

The [generator](generate.py) reuses the [FSL-DM dimensions](../synthetic/generate_synthetic.py)
and the channel-specific lognormal purchase model. The number of employers is
one per 20 customers, rounded down with a minimum of one. Each customer has a
primary RUB account and an additional contract. Only funded, open current
accounts and debit cards carry payments. The other contracts support
ownership, guarantor and product queries.

| Event category | Rows | Interpretation |
|---|---:|---|
| Payroll | 24,000 | 12 monthly salaries per customer, two linked postings each |
| Peer transfers | 2,400 | 1,200 transfers within the retail population |
| Household expenses | 12,000 | One aggregated external bill per customer per month |
| Purchases | 18,600 | Individual purchases with channel preferences and seasonal volume |
| Employer receipts | 600 | Monthly external business receipts funding payroll |
| Enquiries | 2,400 | Nonfinancial contacts with no effect on balances |
| **Total** | **60,000** | **57,600 postings and 2,400 contacts** |

Each person has a stable employer, base salary, spending propensity and channel
preference. Pay varies with employer, month and individual hours. Employers
have distinct paydays, midyear raises and December bonuses. Winter costs and
occasional large bills create months of declining balances. Purchase amounts
depend on income and channel. The USD scale of 1/80 is illustrative.

These assumptions support dashboard testing. They have not been calibrated to a
bank's history. The population consists of continuously employed customers,
so monthly RUB activity is high by construction. External purchases and receipts
have one leg inside this bank. Only payroll and P2P transfers have both legs
inside it. This is a fixed reporting snapshot. The generator increases a
starting reserve if needed to keep the simulated balance nonnegative, so avoid
using opening balances as predictors of future activity in forecasting studies.

## Operate and reproduce

From this directory, the following commands use the dedicated
`fsldm-analytics` project. PostgreSQL retains its data in the
`fsldm-analytics_pgdata` Docker volume.

```bash
./manage.sh check
./manage.sh backup
./manage.sh stop
./manage.sh start
./manage.sh query > .local/monthly-kpis.csv <<'SQL'
COPY (SELECT * FROM fsl.v_monthly_kpi ORDER BY currency, month) TO STDOUT WITH CSV HEADER;
SQL
```

The backup command creates a PostgreSQL custom-format dump in `.local/`.
Restore into an empty database with `pg_restore --exit-on-error --no-owner --no-acl -d TARGET FILE.dump`.
The dump omits role passwords and grants. Recreate reporting permissions
separately when moving to another server. Keep `.local/` private and preserve
the credentials alongside the volume. Deleting the volume destroys its copy
of the database. Keep this checkout on the branch containing the Compose files.

To generate a different scenario without touching the live snapshot, choose
a separate directory. The CSV manifest records the seed, NumPy version, counts
and file hashes. The loaded copy is available from `fsl.dataset`.

```bash
python3 generate.py --customers 1000 --events 60000 --seed 13 --out .local/alternative
```

For the first initialization of an empty instance, the same arguments except
`--out` can be passed to `./manage.sh init`. The loader refuses to replace an
existing `fsl` schema. The [validation checks](validate.sql) enforce the
planned counts, owner shares, currency, dates, payroll, transfer legs,
nonnegative running balances and agreement between reports and raw postings.
A successful run ends with `PREPROD_OK`.
