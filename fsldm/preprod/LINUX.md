# Deploy the payments database on Linux

This manual recreates the **2026 synthetic payments database** on a second machine. The package includes the schema, seeded Python generator, SQL loader, reporting views, and checks. It contains no customer records, passwords, database dumps or Docker volumes. The new server generates its own data and credentials.

Choose **one** installation path after completing steps 1–3. The shell commands target a fresh **Ubuntu Server 24.04 LTS** host with Bash, sudo, SSH access, and internet access to install packages. The database stays on the server's loopback interface.

| Path | Use it when | PostgreSQL endpoint on the server |
|---|---|---|
| [A · Docker Compose](DOCKER.md) | You want the same persistent layout as the original installation. Recommended. | `127.0.0.1:55432` |
| [B · Native PostgreSQL](POSTGRESQL.md) | You want PostgreSQL 18 managed by Ubuntu and systemd. | `127.0.0.1:5432` |

> **Protect existing databases.** Use a dedicated test host or cluster. Stop on any unexpected error. Never run `01_schema.sql` alone on an existing database. It drops the `fsl` schema. The installation paths below use a guarded loader that refuses to overwrite an existing `fsl` schema.

## 1. Transfer the kit from your workstation

Open a terminal in the folder containing the two files below. Replace `ops@server.example.com` with your SSH destination. Keep the archive and checksum together.

```bash
scp payments-preprod-linux.tar.gz payments-preprod-linux.tar.gz.sha256 ops@server.example.com:
ssh ops@server.example.com
```

## 2. Verify and unpack on the server

Run the remaining setup commands on the **Linux server**. Check the release and architecture. The package commands below are for Ubuntu 24.04 on amd64 or arm64. Use the distribution's own package instructions on other releases.

```bash
cd "$HOME"
cat /etc/os-release
dpkg --print-architecture
df -h "$HOME"
sha256sum -c payments-preprod-linux.tar.gz.sha256
```

Expect `payments-preprod-linux.tar.gz: OK`. On mismatch, stop and transfer both files again. The next command only extracts into a new directory. If `payments-kit` already exists, preserve it and check what is running before continuing.

```bash
umask 077
mkdir payments-kit && tar -xzf payments-preprod-linux.tar.gz --strip-components=1 -C payments-kit
cd "$HOME/payments-kit/fsldm/preprod"
ls README.md generate.py manage.sh load.sql validate.sql acceptance.sql
```

## 3. Install the generator

Use your ordinary SSH account. This setup needs Python and NumPy only. There is no model training step.

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl python3 python3-venv
cd "$HOME/payments-kit/fsldm/preprod"
python3 -m venv .venv
. .venv/bin/activate
python -m pip install numpy==2.4.4
python -c 'import sys, numpy; print(sys.version.split()[0], numpy.__version__)'
```

The reference Linux run used Python 3.12 and NumPy 2.4.4. After reconnecting, return to this directory and run `. .venv/bin/activate` before using the generator.

**Next, complete [A · Docker Compose](DOCKER.md) or [B · Native PostgreSQL](POSTGRESQL.md).** Then return to step 4.

## 4. Check the result

Both paths use seed `42`, 1,000 individual customers, 50 employers and 60,000 events. The generator produces 15 CSV files plus a manifest with row counts, the seed, NumPy version and file hashes. The loader uses the original CSV order to assign identities and connect child rows to parents. Keep the files together and do not sort them separately.

| Layer | Objects created |
|---|---|
| Core schema | 12 tables for parties, organizations, locations, products, features, campaigns, channels, contracts, roles and events |
| Reporting data | `customer`, `opening`, `transfer`, `dataset` |
| Views | Three core views plus statements, paired transfers, monthly account balances, customer summaries and portfolio totals |

Look for **`PREPROD_OK`**, a successful command exit, and a successful login as **`analytics`** with `read_only = on`. Validation checks counts, eligibility, ownership, dates, currency, payroll, transfer legs and balances. The acceptance query also checks balance continuity and the reporting user's access.

| Reference check | Expected result |
|---|---:|
| Customers / employers / contracts | 1,000 / 50 / 2,050 |
| Events / financial postings / contacts | 60,000 / 57,600 / 2,400 |
| Paired transfers | 13,200 |
| Months per currency | 12 |
| December RUB closing balance | 310,133,264.53 |
| December USD closing balance | 62,856.31 |

The balances are reference values for the supplied seed and generator. For different seeds or library versions compare manifests and validate the accounting identities. Keep currencies separate. A transfer has two postings and one row in `fsl.v_transfers`.

## 5. Connect from your workstation

Run **one** tunnel command on the workstation, using the same SSH destination as step 1. Leave the session running while your reporting client is connected. The local port `65432` avoids a conflict with the original database. [PostgreSQL SSH tunneling instructions](https://www.postgresql.org/docs/18/ssh-tunnels.html)

**A · Docker**

```bash
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:65432:127.0.0.1:55432 ops@server.example.com
```

**B · Native**

```bash
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:65432:127.0.0.1:5432 ops@server.example.com
```

Use these settings in DBeaver, DataGrip or another PostgreSQL client.

| Field | Value |
|---|---|
| Host / port | `127.0.0.1` / `65432` on your workstation |
| Database / schema | `payments_preprod` / `fsl` |
| Login | `analytics` |
| Password | Docker's server-side `.local/reader` or the native reader password you chose |
| First view | `fsl.v_monthly_kpi` |

```sql
SELECT month, active_customers, payroll, purchases, net_flow, closing_balance
FROM fsl.v_monthly_kpi
WHERE currency = 'RUB'
ORDER BY month;
```

Expect 12 rows, one per month. Use [examples.sql](examples.sql) to follow an individual account or employer. The [data dictionary and assumptions](README.md) explain the seeded spending model and how joint balances are attributed.

## 6. Generate a different scenario

Run this on the server from the preprod directory with the virtual environment active. Pick a **new output directory** for each experiment. This produces files only and leaves the running database unchanged.

```bash
python3 generate.py --customers 2000 --events 120000 --seed 13 --out .local/scenario-13
```

For a new database with these settings, change the three values in the first initialization of a separate fresh installation. The existing snapshot is preserved on repeat initialization. Use a verified database backup when you need an exact copy of a modified database, including changes made after generation.

## Troubleshooting

| Symptom | Action |
|---|---|
| Missing NumPy | Return to `~/payments-kit/fsldm/preprod`, activate `.venv` and check `python -m pip show numpy`. |
| Missing `data/*.csv` or manifest | Check `.local/data`. Native `psql` must run from `.local`. Docker reads its mounted `data` directory. |
| Existing schema or role | Confirm the server, port, database and owner. Preserve existing objects. A failed transactional load can be retried if the target is still empty. |
| No `PREPROD_OK` | Read the first SQL error. Verify that all CSVs came from the same run and were loaded in order. |
| Login failure | Test locally on the server before checking the SSH tunnel. Use the new server's credentials. |
| Port already in use | Identify the existing service. If only the workstation port is occupied, change `65432` in the tunnel and client together. |
