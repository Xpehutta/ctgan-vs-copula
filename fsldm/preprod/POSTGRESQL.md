# B · Native PostgreSQL 18 on Ubuntu

Complete [Linux steps 1–3](LINUX.md) first. This path installs PostgreSQL as a system service on a dedicated Ubuntu Server 24.04 host. Use a fresh cluster. The database owner and reporting login are separate. Docker is not required.

## B1. Install PostgreSQL

Use the [PostgreSQL Ubuntu package repository](https://www.postgresql.org/download/linux/ubuntu/) to request major version 18 explicitly. The repository helper may prompt for confirmation. If the machine already hosts databases, check the cluster list with its administrator before installing another server.

```bash
sudo apt-get install -y postgresql-common
sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh
sudo apt-get update
sudo apt-get install -y postgresql-18 postgresql-client-18
sudo systemctl enable --now postgresql
pg_lsclusters
psql --version
```

Expect cluster `18 main`, port `5432`, status `online`. If it exists but is down, use `sudo pg_ctlcluster 18 main start`. If no 18 cluster exists on your fresh host and port 5432 is free, run `sudo pg_createcluster 18 main --start` once. Stop if a different cluster uses that port. Confirm the target before creating anything.

```bash
sudo -u postgres psql -X -p 5432 -d postgres -v ON_ERROR_STOP=1 <<'SQL'
SELECT version();
SHOW listen_addresses;
SELECT datname FROM pg_database WHERE datname = 'payments_preprod';
SELECT rolname FROM pg_roles WHERE rolname IN ('payments_owner','analytics');
SQL
```

Check for PostgreSQL 18, a local-only listener such as `localhost`, and zero matching databases or roles. If the names are already in use, do not modify those objects. Use a fresh cluster or confirm that this is a previously initialized installation.

## B2. Create two logins and an empty database

Choose two distinct passwords at the prompts. Keep them in a password manager. Use [createuser's password prompt](https://www.postgresql.org/docs/18/app-createuser.html) to keep them out of shell history.

```bash
sudo -u postgres createuser -p 5432 --login --no-superuser --no-createdb \
  --no-createrole --pwprompt payments_owner
sudo -u postgres createuser -p 5432 --login --no-superuser --no-createdb \
  --no-createrole --pwprompt analytics
sudo -u postgres createdb -p 5432 -O payments_owner payments_preprod
sudo -u postgres psql -X -p 5432 -d postgres -v ON_ERROR_STOP=1 <<'SQL'
ALTER ROLE analytics IN DATABASE payments_preprod SET search_path = fsl, public;
ALTER ROLE analytics IN DATABASE payments_preprod SET default_transaction_read_only = on;
SQL
```

The `payments_owner` login owns the database and creates its tables. The `analytics` login receives SELECT access at the end of the load. The loader does not need the PostgreSQL administrator's password.

## B3. Generate the linked CSVs

Run as your ordinary SSH user. Use the same directory and variables after reconnecting.

```bash
cd "$HOME/payments-kit/fsldm/preprod"
. .venv/bin/activate
export PGHOST=127.0.0.1 PGPORT=5432 PGDATABASE=payments_preprod
umask 077
mkdir -p .local
python3 generate.py --customers 1000 --events 60000 --seed 42 --out .local/data
python3 -m json.tool .local/data/manifest.json
```

The manifest should show `customer = 1000`, `transfer = 13200` and `event = 60000`. The two sides of each transfer already count toward 60,000 events.

## B4. Create the model and load the data

Run this entire block from `fsldm/preprod`. Enter the **payments_owner** password. The subshell changes into `.local` so the client can read `data/*.csv`. SQL includes resolve relative to the SQL file. The closing parenthesis returns you to the preprod directory.

```bash
(
  cd .local &&
  psql -X -U payments_owner -v reader_precreated=1 -v ON_ERROR_STOP=1 \
    --single-transaction -f ../load.sql
)
```

[load.sql](load.sql) checks that the database is named `payments_preprod` and the schema is absent. It creates [the core schema](../sql/01_schema.sql), loads the parent and child tables in identity order, adds the reporting tables and [views](reporting.sql), runs [validation](validate.sql) and grants read access. `reader_precreated=1` uses B2's reporting login instead of Docker's secret file.

Expect `PREPROD_OK` followed by successful grants. If the command fails, the transaction rolls back. The empty database and two logins created in B2 remain. Correct the first error and rerun B4 after checking the schema is absent. [PostgreSQL single-transaction behavior](https://www.postgresql.org/docs/18/app-psql.html)

## B5. Verify the reporting login

Use the password for the user named by each command. Check the default seed totals against [Linux step 4](LINUX.md#4-check-the-result).

```bash
psql -X -U payments_owner -v ON_ERROR_STOP=1 -f validate.sql
psql -X -U analytics -v ON_ERROR_STOP=1 -f acceptance.sql
psql -X -U analytics -v ON_ERROR_STOP=1 -f examples.sql
```

For remote reporting, follow the [native SSH tunnel instructions](LINUX.md#5-connect-from-your-workstation). To export monthly totals, run the following on the server.

```bash
psql -X -U analytics -v ON_ERROR_STOP=1 --csv \
  -c 'SELECT * FROM fsl.v_monthly_kpi ORDER BY currency, month' \
  > .local/monthly-kpis.csv
```

## B6. Back up and verify recovery

Create the backup as the database owner. The recovery drill targets a separate empty database. It leaves the original snapshot unchanged.

```bash
umask 077
backup=".local/payments-$(date -u +%Y%m%dT%H%M%SZ).dump"
pg_dump -U payments_owner -Fc --no-acl -f "$backup" payments_preprod &&
test -s "$backup" && echo "$backup"
```

Keep a protected copy off the server. In the same terminal run the following. The administrator uses the local socket to create the check database. The owner restores through TCP.

```bash
checkdb="payments_check_$(date -u +%Y%m%d%H%M%S)"
sudo -u postgres createdb -h /var/run/postgresql -p 5432 -O payments_owner "$checkdb" &&
pg_restore -U payments_owner --exit-on-error --no-owner --no-acl \
  -d "$checkdb" "$backup" &&
psql -X -U payments_owner -d "$checkdb" -v ON_ERROR_STOP=1 -f validate.sql
```

Expect `PREPROD_OK`. The check database remains for inspection. The archive excludes roles and access grants. When moving a dump to a fresh cluster, provision the roles separately and grant the reader access to the restored schema. Do not initialize a new generated snapshot in the same target before restoring. [PostgreSQL restore reference](https://www.postgresql.org/docs/18/app-pgrestore.html)

If authentication fails, verify the exported host, port and database, then check the role name. Keep password authentication enabled. A reference to `/run/secrets/reader` indicates that the B4 flag was omitted or the server has an older loader.
