# A · PostgreSQL 18 with Docker Compose

Complete [Linux steps 1–3](LINUX.md) first. Use this path to reproduce the original layout on a dedicated Ubuntu Server 24.04 host. Docker runs PostgreSQL. Python on the host generates the files. There is no separate PostgreSQL package to install.

## A1. Install Docker Engine and Compose

Skip the package commands if `sudo docker version` and `sudo docker compose version` already work with a recent Compose plugin. On a host with an existing container runtime, review package conflicts with the administrator before making changes. These commands use the [official Docker Ubuntu repository](https://docs.docker.com/engine/install/ubuntu/).

```bash
sudo install -d -m 0755 /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
  -o /etc/apt/keyrings/docker.asc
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
sudo docker version
sudo docker compose version
```

## A2. Check the target and download PostgreSQL

Use the following directory and environment in each SSH session. `PAYMENTS_DOCKER_SUDO=1` makes the management script use sudo only for Docker. The generator and files belong to your SSH account.

```bash
cd "$HOME/payments-kit/fsldm/preprod"
. .venv/bin/activate
export PAYMENTS_DOCKER_SUDO=1
sudo docker compose config -q
sudo docker compose ps -a
sudo docker volume ls --filter name=fsldm-analytics_pgdata
sudo ss -ltn 'sport = :55432'
```

On first installation there should be no project containers, matching volume, or listener on 55432. Stop if any belong to another installation. The dedicated project name is `fsldm-analytics`. Download the PostgreSQL 18 image specified by [compose.yaml](compose.yaml).

```bash
sudo docker compose pull db
```

## A3. Create the database, schema and linked data

```bash
./manage.sh init --customers 1000 --events 60000 --seed 42
sudo docker compose ps
```

The script generates local passwords, starts `payments_preprod` on a named volume and waits for a healthy server. It runs [generate.py](generate.py), then [load.sql](load.sql) inside a single transaction. The loader creates the tables and indexes, imports the linked rows, creates the reporting views, validates balances and grants the reporting login read access. The initial notice about a missing `fsl` schema is expected on an empty database.

**Do not run the demo seed script or the standalone CSV loader.** They serve different datasets. Rerunning `init` preserves an existing schema even when new seed arguments are supplied.

## A4. Validate and query

```bash
./manage.sh check
./manage.sh query < acceptance.sql
./manage.sh query < examples.sql
```

Compare the results with [Linux step 4](LINUX.md#4-check-the-result). The server binds to `127.0.0.1:55432`. The user is `analytics`. Retrieve its password from `.local/reader` in a private terminal and store it in your password manager. Reserve `.local/admin` for administration. Keep both files with the deployment. Replacing a password file alone does not rotate a database password.

For remote reporting, use the [Docker SSH tunnel](LINUX.md#5-connect-from-your-workstation). To export monthly totals directly on the server, run the following command.

```bash
umask 077
./manage.sh query > .local/monthly-kpis.csv <<'SQL'
COPY (SELECT * FROM fsl.v_monthly_kpi ORDER BY currency, month) TO STDOUT WITH CSV HEADER;
SQL
wc -l .local/monthly-kpis.csv
```

The default export has 25 lines including the header.

## A5. Back up and prove the backup works

Run the following commands in the same shell. The timestamped archive is written under `.local/`. Retain a protected off-host copy. This restore drill creates a separate database and leaves the original intact.

```bash
backup=$(./manage.sh backup) && test -s "$backup" && echo "$backup"
checkdb="payments_check_$(date -u +%Y%m%d%H%M%S)"
sudo docker compose exec -T db createdb -U postgres "$checkdb" &&
sudo docker compose exec -T db pg_restore -U postgres --exit-on-error \
  --no-owner --no-acl -d "$checkdb" < "$backup" &&
sudo docker compose exec -T db psql -X -U postgres -d "$checkdb" \
  -v ON_ERROR_STOP=1 -f validate.sql
```

Expect `PREPROD_OK`. The check database remains for inspection. The backup omits role passwords and grants. Recreate permissions separately when restoring onto another cluster. [PostgreSQL restore reference](https://www.postgresql.org/docs/18/app-pgrestore.html)

## A6. Operate the service

Use `./manage.sh stop` for a planned stop and `./manage.sh start` to resume. After restart run `./manage.sh check`. Preserve the deployment directory and the Docker volume. **Do not use `docker compose down -v` on this installation.** It removes the persistent database volume.

If startup fails, inspect `sudo docker compose logs --tail=80 db`. For a Docker socket permission error, check the variable in A2. For a failed load, fix the first error, verify the schema is still absent and repeat A3. If you see `Existing snapshot preserved`, run A4.
