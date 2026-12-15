.PHONY: setup bq-sandbox test lint dagster dbt-seed dbt-test dbt-build forecast transmision alertas gold api summary weekly weekly-dry-run install-weekly uninstall-weekly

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

summary:
	uv run python scripts/weekly_summary.py

weekly:
	.venv/bin/python scripts/run_weekly_refresh.py

weekly-dry-run:
	.venv/bin/python scripts/run_weekly_refresh.py --dry-run

install-weekly:
	./scripts/install_weekly_launchd.sh

uninstall-weekly:
	./scripts/uninstall_weekly_launchd.sh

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
