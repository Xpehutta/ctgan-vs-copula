# Implement the payments database on a new server

Use this checklist for **one fresh Ubuntu Server 24.04 LTS host** with Bash, SSH, sudo and internet access. This path runs PostgreSQL 18 in Docker Compose and reproduces the 2026 reporting dataset. The server generates fresh credentials and synthetic data.

Run each block in order. **Stop if a command fails or a checkpoint differs.** Use the same SSH session for steps 2–6. Never run `01_schema.sql` separately. It drops the existing `fsl` schema.

## 1. Workstation · Transfer the two files

Place `payments-preprod-linux.tar.gz` and `payments-preprod-linux.tar.gz.sha256` in the same folder. Open a terminal there. Replace `ops@server.example.com` with the SSH login and hostname of your new server.

```bash
scp payments-preprod-linux.tar.gz payments-preprod-linux.tar.gz.sha256 ops@server.example.com:
ssh ops@server.example.com
```

**Check** Your terminal shows the new server's shell prompt.

## 2. Server · Verify and unpack

```bash
cd "$HOME"
hostname
. /etc/os-release
echo "$ID $VERSION_ID"
dpkg --print-architecture
sha256sum -c payments-preprod-linux.tar.gz.sha256
sudo ss -ltn 'sport = :55432'
```

Continue only on `ubuntu 24.04` with `amd64` or `arm64`, checksum `OK` and no listener on port 55432. If `payments-kit` already exists, stop and inspect the existing installation.

```bash
umask 077
mkdir payments-kit &&
tar -xzf payments-preprod-linux.tar.gz --strip-components=1 -C payments-kit
cd "$HOME/payments-kit/fsldm/preprod"
ls manage.sh generate.py load.sql validate.sql acceptance.sql
```

**Check** All five files are listed.

## 3. Server · Install the generator and Docker

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl python3 python3-venv
python3 -m venv .venv
. .venv/bin/activate
python -m pip install numpy==2.4.4
python -c 'import numpy; print(numpy.__version__)'
```

On a fresh Ubuntu host, install Docker using the following block. Skip this block if a working Docker Engine and Compose plugin are already installed. Leave existing container runtimes in place.

```bash
sudo install -d -m 0755 /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod 0644 /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: noble
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo systemctl enable --now docker
```

```bash
export PAYMENTS_DOCKER_SUDO=1
sudo docker version
sudo docker compose version
sudo docker compose config -q
sudo docker compose ps -a
sudo docker volume ls --filter name=fsldm-analytics_pgdata
```

**Check** NumPy reports `2.4.4`, Docker shows a server version, Compose reports its version, and this project has no existing containers or data volume.

## 4. Server · Create PostgreSQL, the model and the data

```bash
sudo docker compose pull db
./manage.sh init --customers 1000 --events 60000 --seed 42
sudo docker compose ps
```

The first command downloads PostgreSQL 18. The second starts `payments_preprod`, generates 15 linked CSV files, creates 16 tables and 8 views in `fsl`, loads the records, validates them and grants the reporting login read access. The load runs in one transaction. Repeating `init` preserves an existing database.

**Check** The load finishes without errors, prints `PREPROD_OK`, and the database shows `healthy` on `127.0.0.1:55432`. If it fails, inspect `sudo docker compose logs --tail=80 db` and the first SQL error.

## 5. Server · Verify data and access

```bash
./manage.sh check
./manage.sh query < acceptance.sql
```

| Check | Expected result for seed 42 |
|---|---|
| Login / read-only | `analytics` / `on` |
| Customers / employers / contracts | 1,000 / 50 / 2,050 |
| Events / financial postings / transfers | 60,000 / 57,600 / 13,200 |
| Months per currency | 12 |
| December closing balance in RUB | 310,133,264.53 |
| December closing balance in USD | 62,856.31 |

**Check** Both commands succeed and the results match the table. Each internal transfer already contributes two financial postings.

## 6. Server · Save and test a backup

```bash
backup=$(./manage.sh backup) && test -s "$backup" && echo "$backup"
```

Keep a protected copy of the printed file off the server. In the same terminal, restore into a separate check database. This leaves the reporting database intact.

```bash
checkdb="payments_check_$(date -u +%Y%m%d%H%M%S)"
sudo docker compose exec -T db createdb -U postgres "$checkdb" &&
sudo docker compose exec -T db pg_restore -U postgres --exit-on-error \
  --no-owner --no-acl -d "$checkdb" < "$backup" &&
sudo docker compose exec -T db psql -X -U postgres -d "$checkdb" \
  -v ON_ERROR_STOP=1 -f validate.sql
```

**Check** The restored database prints `PREPROD_OK`. It remains available for inspection. Save the reporting password from `.local/reader` in a password manager using a private terminal. Keep `.local/admin` restricted to administrators. The backup excludes logins and grants.

## 7. Workstation · Connect your reporting tool

Start the tunnel in a new local terminal. Keep this terminal open while you use the database. Leave the database port closed to the public internet.

```bash
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:65432:127.0.0.1:55432 ops@server.example.com
```

In your reporting tool, create a PostgreSQL connection to **127.0.0.1** on port **65432**. Choose database `payments_preprod`, user `analytics`, the password saved in step 6 and schema `fsl`. Run this query in the SQL editor.

```sql
SELECT month, active_customers, payroll, purchases, closing_balance
FROM fsl.v_monthly_kpi
WHERE currency = 'RUB'
ORDER BY month;
```

**Check** The query returns 12 months. The last row shows a closing balance of 310,133,264.53 RUB. The database is ready for reporting.

## Later · Resume after a server restart

In a new SSH session, run these commands to bring the existing database back online and check it.

```bash
cd "$HOME/payments-kit/fsldm/preprod"
export PAYMENTS_DOCKER_SUDO=1
./manage.sh start
./manage.sh check
```

Preserve the project directory, `.local` credentials and `fsldm-analytics_pgdata` volume. **Do not run `docker compose down -v`** on this installation. It deletes the persistent database volume.
