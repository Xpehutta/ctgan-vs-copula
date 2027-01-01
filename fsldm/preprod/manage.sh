#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
# On Linux, elevate only Docker commands. Keep the generator and files user-owned.
compose() {
    if [ "${PAYMENTS_DOCKER_SUDO:-0}" = 1 ]; then
        sudo docker compose "$@"
    else
        docker compose "$@"
    fi
}
db() {
    compose exec -T db psql -X -U postgres -d payments_preprod -v ON_ERROR_STOP=1 "$@"
}
case "${1:-}" in
    init)
        mkdir -p .local
        chmod 700 .local
        for key in admin reader; do
            if [ ! -s ".local/$key" ]; then
                python3 -c 'import secrets; print(secrets.token_hex(24))' > ".local/$key"
            fi
        done
        # Create the bind source before starting Docker. Never replace an existing dataset.
        mkdir -p .local/data
        compose up -d --wait
        if [ "$(db -Atc "SELECT to_regnamespace('fsl') IS NOT NULL")" = t ]; then
            echo "Existing snapshot preserved. Use ./manage.sh check to validate it."
            exit 0
        fi
        shift
        python3 generate.py "$@" --out .local/data
        db -1 -f load.sql
        ;;
    start) compose up -d --wait ;;
    stop) compose stop ;;
    check) db -f validate.sql ;;
    query)
        # Force TCP authentication as the read-only user, including during local checks.
        compose exec -T db sh -ec 'export PGPASSWORD="$(cat /run/secrets/reader)"
            exec psql -X -h 127.0.0.1 -U analytics -d payments_preprod -v ON_ERROR_STOP=1 -P pager=off'
        ;;
    backup)
        destination=".local/payments-$(date -u +%Y%m%dT%H%M%SZ).dump"
        compose exec -T db pg_dump -U postgres -d payments_preprod -Fc --no-acl > "$destination.tmp"
        mv "$destination.tmp" "$destination"
        echo "$destination"
        ;;
    *) echo "Usage: $0 init [--customers N --events N --seed N] | start | stop | check | query | backup" >&2; exit 2 ;;
esac
