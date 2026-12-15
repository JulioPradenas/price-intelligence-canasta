.PHONY: setup bq-sandbox test lint dagster dbt-seed dbt-test dbt-build forecast transmision alertas gold api

DBT = uv run dbt $(1) --project-dir dbt/pic_dbt --profiles-dir dbt/pic_dbt

dbt-seed:
	$(call DBT,seed --full-refresh)

dbt-test:
	$(call DBT,test)

dbt-build:
	$(call DBT,build)

forecast:
	uv run python scripts/publish_forecast.py

transmision:
	uv run python scripts/build_transmision.py

alertas:
	uv run python scripts/build_alertas.py

gold: dbt-build forecast transmision alertas

api:
	uv run uvicorn pic.api.main:app --reload

setup:
	uv sync
	mkdir -p .dagster_home data/raw data/warehouse
	test -f .env || cp .env.example .env

bq-sandbox:
	set -a && . ./.env && set +a && ./scripts/setup_bq_sandbox.sh

test:
	uv run pytest -q

lint:
	uv run ruff check src tests

dagster:
	DAGSTER_HOME=$(PWD)/.dagster_home uv run dagster dev
