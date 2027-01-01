COMPOSE ?= docker compose

.PHONY: up test psql down reset logs

up:
	$(COMPOSE) up -d --build

test:
	$(COMPOSE) run --rm smoke

psql:
	$(COMPOSE) exec db psql -U fsldm -d fsldm

down:
	$(COMPOSE) down

reset:
	$(COMPOSE) down -v

logs:
	$(COMPOSE) logs -f db
