.PHONY: setup bq-sandbox test lint dagster dbt-seed dbt-test dbt-build forecast transmision alertas gold api summary mlflow weekly weekly-dry-run install-weekly uninstall-weekly

VENV ?= .venv
PY = $(VENV)/bin/python
export PATH := $(CURDIR)/$(VENV)/bin:$(PATH)
DBT = $(VENV)/bin/dbt $(1) --project-dir dbt/pic_dbt --profiles-dir dbt/pic_dbt

dbt-seed:
	$(call DBT,seed --full-refresh)

dbt-test:
	$(call DBT,test)

dbt-build:
	$(call DBT,build)

forecast:
	$(PY) scripts/publish_forecast.py

transmision:
	$(PY) scripts/build_transmision.py

alertas:
	$(PY) scripts/build_alertas.py

gold: dbt-build forecast transmision alertas

api:
	$(VENV)/bin/uvicorn pic.api.main:app --reload

summary:
	$(PY) scripts/weekly_summary.py

mlflow:
	$(VENV)/bin/mlflow ui --backend-store-uri sqlite:///mlflow.db --port 5001

weekly:
	$(PY) scripts/run_weekly_refresh.py

weekly-dry-run:
	$(PY) scripts/run_weekly_refresh.py --dry-run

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
	$(PY) -m pytest -q

lint:
	$(VENV)/bin/ruff check src tests scripts

dagster:
	DAGSTER_HOME=$(CURDIR)/.dagster_home $(VENV)/bin/dagster dev
