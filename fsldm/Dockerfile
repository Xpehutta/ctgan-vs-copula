# FSL-DM core model on PostgreSQL — image with schema, seed data and smoke test
# built in, so `docker compose up --build` produces a ready database.
FROM postgres:18-alpine

LABEL org.opencontainers.image.title="fsldm-postgres" \
      org.opencontainers.image.description="Financial Services Logical Data Model (core subset) in PostgreSQL" \
      org.opencontainers.image.source="https://github.com/Xpehutta/ctgan-vs-copula"

COPY sql/01_schema.sql  /docker-entrypoint-initdb.d/01_schema.sql
COPY sql/02_seed.sql    /docker-entrypoint-initdb.d/02_seed.sql
COPY sql/04_smoke_test.sql /docker-entrypoint-initdb.d/04_smoke_test.sql

# 01_schema.sql creates schema fsl; default DB/user come from docker-compose
# (POSTGRES_DB=fsldm, POSTGRES_USER=fsldm).
